"""plan.py testrun: run each task's `Test:` line once in a throwaway worktree of the repo HEAD before dispatch, and reject a line that cannot validate its task (no test matches, bad command, a setup failure on a module or file the task does not create). Each line runs with the project's test_env, after the project's `worktree_setup` (and `worktree_requirements`) ran once in the worktree; a failing setup is a problem. A failing test is accepted: the change it checks is the missing work. Tasks of Type webtest or report are skipped; the checkout and `.work` stay untouched."""

import glob
import os
import re
import shlex
import sys
import tempfile
import time

from . import gitx, task_text, worktree_setup
from .configuration import (
    ASSERTION_LINE_RE,
    COMPARE_HEAD_RE,
    COMPARE_LOOKBACK,
    DIFF_LINE_RE,
    JOB_CHECK_CMD_KEY,
    MARKER_NODE_SEP,
    MISSING_ENV_RES,
    PLAN_TESTRUN_TMP_PREFIX,
    REPORT_SPLIT_RE,
    SETUP_FAILURE,
    TEST_ENV_KEY,
    TEST_TIMEOUT_EXIT,
    TESTRUN_MISSING_RUNNER_EXIT,
    TESTRUN_SYNC_SETTING,
    WORK_DIR,
)
from .configuration.project import final_gates_of, gates_of, merge_gates_of, project, test_env
from .lang_failures import failures
from .lang_units import target_exists
from .plan_done_exist import names_predicted
from .plan_dryrun import TIMED_OUT_RE, run_timed
from .plan_files import paths_in, read_entries, task_type
from .plan_rules_gates import transitive_deps
from .util import read_text, strip_qrun_prefix

TEST_FIELD = "Test"
SETUP_STEP = "testrun"  # the name the worktree setup of the throwaway worktree is logged under
SKIP_TYPES = ("webtest", "report")  # no dev worktree to test: the web-tester or the report reader checks them
NO_MATCH_EXIT = 3  # the runner's "skipped or empty" exit: nothing ran
BAD_COMMAND_EXITS = (126,)  # shell: found but not executable (a missing runner, exit TESTRUN_MISSING_RUNNER_EXIT, is a setup note)
PY_EXT = ".py"  # a module file: a dotted module name maps to `<path>.py`
INIT_FILE = "__init__.py"  # a package: a dotted module name maps to `<path>/__init__.py`
PATH_SEP = "/"
MODULE_SEP = "."


def sync_cmd_of(repo) -> str | None:
    """-> the project's `testrun_sync_cmd` setting of REPO: the command run once when a Test line's runner is missing, None = no sync."""
    return project(repo).get(TESTRUN_SYNC_SETTING)


def _test_file_tokens(cmd) -> list[str]:
    """-> the test-file words of CMD: the words after the qrun `--` (the runner words before it are not names),
    each a `.py` name or a bare glob ending in `*` (a path glob is a directory, not a file)."""
    words = shlex.split(cmd)
    if "--" in words:
        words = words[words.index("--") + 1 :]
    return [w for w in words if w.endswith(PY_EXT) or ("/" not in w and w.endswith("*"))]


def creates_tests(cmd, predicted, wt) -> bool:
    """True when every test-file token of CMD (a `.py` word or a bare glob, quotes allowed) names a path in PREDICTED and matches no file in the HEAD worktree WT: the task creates the test it names."""
    toks = _test_file_tokens(cmd)
    if not toks or wt is None:
        return False
    for tok in toks:
        if not names_predicted(tok, predicted):
            return False
        if glob.glob(os.path.join(wt, tok)):
            return False
    return True


def _listed(rel, predicted) -> bool:
    """True when a predicted path is REL itself, ends with `/REL`, or is a directory that holds REL (REL's parent directory is the predicted directory or ends with `/` + it)."""
    parent = rel.rsplit(PATH_SEP, 1)[0] if PATH_SEP in rel else ""
    for p in predicted:
        pd = p.rstrip(PATH_SEP)
        if pd == rel or pd.endswith(PATH_SEP + rel):
            return True
        if parent and (pd == parent or pd.endswith(PATH_SEP + parent)):
            return True
    return False


def _module_paths(module) -> tuple[str, str]:
    """-> the two paths a dotted MODULE can live at: `<path>.py` and `<path>/__init__.py` (a package)."""
    base = module.replace(MODULE_SEP, PATH_SEP)
    return base + PY_EXT, base + PATH_SEP + INIT_FILE


def _new_package(module, predicted, wt) -> bool:
    """True when a predicted path lies under the directory of the dotted MODULE and that directory is not in the HEAD worktree WT (None: not checked): the task creates the package, so Python names the package and not the module in it."""
    base = module.replace(MODULE_SEP, PATH_SEP) + PATH_SEP
    for p in predicted:
        i = (PATH_SEP + p).find(PATH_SEP + base)
        if i >= 0 and (wt is None or not os.path.isdir(os.path.join(wt, p[: i + len(base)]))):
            return True
    return False


def _rel_in_worktree(path, wt) -> str | None:
    """-> PATH as a path relative to the worktree WT (both resolved), PATH itself when it is relative already, None when it is absolute and not inside WT."""
    if not os.path.isabs(path):
        return path
    if wt is None:
        return None
    root, target = os.path.realpath(wt), os.path.realpath(path)
    if os.path.commonpath([root, target]) != root:
        return None
    return os.path.relpath(target, root)


def _named_on_line(cmd, path, rel) -> bool:
    """True when the Test line CMD names the missing PATH or its worktree-relative form REL as a token: an input the test reads, not an output the code under test writes."""
    names = {os.path.normpath(t) for t in shlex.split(cmd)}
    return any(os.path.normpath(p) in names for p in (path, rel) if p is not None)


def predicted_with_deps(ents, tid, own) -> list[str]:
    """-> the Predicted paths of task TID and of every task it depends on, directly or through others (OWN maps a task id to its own paths): a module a dependency creates is not a setup failure of TID."""
    return [p for t in [tid, *sorted(transitive_deps(ents, tid))] for p in own.get(t, [])]


def setup_problem(tid, cmd, output, predicted, wt=None) -> str:
    """-> problem string or '' for a failed Test line CMD whose OUTPUT names a module or file that no predicted path creates: the line died on its setup (a wrong runner root, a missing test_env), not on an assertion. A dotted module counts as its `.py` path or its package `__init__.py`; a predicted directory holds the modules under it, and a predicted path inside a package absent from WT creates that package. A missing file counts only inside the worktree WT and only when CMD names it: a file the test does not name is an output the code under test writes, and a path outside WT is the test's own data."""
    if m := SETUP_FAILURE.module.search(output):
        created = any(_listed(c, predicted) for c in _module_paths(m[1])) or _new_package(m[1], predicted, wt)
        if not created:
            return f"{tid}: Test failed on setup, no module `{m[1]}` and the task does not create it: check the runner root and the project test_env"
    if m := SETUP_FAILURE.file.search(output):
        rel = _rel_in_worktree(m[1], wt)
        if rel is not None and _named_on_line(cmd, m[1], rel) and not _listed(rel, predicted):
            return f"{tid}: Test failed on setup, no file `{rel}` and the task does not create it: check the runner root and the project test_env"
    return ""


def _compared(text, at) -> bool:
    """-> True when the character AT of TEXT is in a value that a failed comparison prints: on an ASSERTION_LINE_RE line, or below a COMPARE_HEAD_RE line, on
    a diff line or before the next blank line."""
    above = text[: text.rfind("\n", 0, at) + 1]
    line = text[len(above) :].split("\n", 1)[0]
    if ASSERTION_LINE_RE.search(line):
        return True
    in_diff = DIFF_LINE_RE.match(line)
    for before in reversed(above.splitlines()[-COMPARE_LOOKBACK:]):
        if COMPARE_HEAD_RE.search(before):
            return True
        if REPORT_SPLIT_RE.match(before) or not (in_diff or before.strip()):
            return False
    return False


def missing_env_problem(tid, cmd, output, done) -> str:
    """-> problem string or '' for a failed Test line CMD whose OUTPUT shows that its environment is missing (MISSING_ENV_RES): each dev would fail
    on it too. A variable that DONE names is the task's own work."""
    missing = next((m[1] for pattern in MISSING_ENV_RES for m in pattern.finditer(output) if not _compared(output, m.start(1))), None)
    if missing is None or _names_id(missing, done):
        return ""
    return f"{tid}: Test `{cmd}` lacks its test environment ({missing}): set `{TEST_ENV_KEY}` in pipeline.json before the stage starts"


def gate_cmds_of(cfg) -> frozenset[str]:
    """-> the commands of the configured gates (`gates`, `gates_merge`, `gates_final`) and of `job_check_cmd`, without the qrun wrapper:
    a Test line that is one of them is a gate, not a test."""
    cmds = [g["cmd"] for g in (*gates_of(cfg), *merge_gates_of(cfg), *final_gates_of(cfg))]
    cmds.append(cfg.get(JOB_CHECK_CMD_KEY) or "")
    return frozenset(strip_qrun_prefix(c.strip()) for c in cmds if c and c.strip())


def _names_id(test_id, text) -> bool:
    """-> True when TEST_ID occurs in TEXT as a whole id: not as the prefix of a longer name (`test_a` in `test_abc`) nor inside a longer path."""
    return re.search(r"(?<![\w./])" + re.escape(test_id) + r"(?!\w)", text) is not None


def red_base_problem(tid, cmd, output, done, wt, gate_cmds=frozenset()) -> str:
    """-> problem string or '' for a failed Test line CMD run on the base WT (HEAD). Refused: CMD is one of GATE_CMDS (a gate
    that is red on the base is not a test of the task), or the output names a failed test whose file, package or target exists in WT and that the
    task's DONE text does not name (a test red on the base before the task starts). Any other failing line is accepted, and so is a file that does not
    build: the task
    writes the missing code."""
    if strip_qrun_prefix(cmd.strip()) in gate_cmds:
        return f"{tid}: Test `{cmd}` is a configured gate and exits non-zero on the base: fix the base first, or give the task its own test line"
    failed = [
        f for f in failures(output.replace(f"{wt}/", "")) if wt and (not f.unloaded or f"FAILED {f.id}" in output) and target_exists(wt, f.target, f.unit)
    ]
    red = [
        f.id for f in failed if not any(_names_id(name, done) for name in {f.id, f.id if MARKER_NODE_SEP in f.id else f.id.removeprefix(f.at).strip() or f.id})
    ]
    if red:
        return (
            f"{tid}: Test `{cmd}` fails on the base in {', '.join(red)}: the test file exists at HEAD; "
            "fix the base first, or name the test id in a Done line of the task"
        )
    return ""


def judge(tid, cmd, code, output, predicted=(), wt=None, done="", gate_cmds=frozenset()) -> str:
    """-> problem string or '' for one Test line run once in a fresh worktree. PREDICTED are the Predicted paths of the task and of its dependencies, WT the HEAD worktree: a no-match exit on a test file the task creates is accepted. A failed run whose output names a missing module the task does not create, or a missing file the Test line names, is a setup problem. A failed run that is a red base (red_base_problem: a configured gate, or a test id of an existing file that DONE does not name) is a problem. A Test line killed at the step time limit (TEST_TIMEOUT_EXIT) is a problem: it must be narrowed. A missing runner (TESTRUN_MISSING_RUNNER_EXIT) is no problem here: testrun_stage reports it as a setup note."""
    if code == TESTRUN_MISSING_RUNNER_EXIT:
        return ""
    if code == TEST_TIMEOUT_EXIT:
        limit = f" ({m[1]} s)" if (m := TIMED_OUT_RE.search(output)) else ""
        return f"{tid}: Test `{cmd}` exceeds the step time limit{limit}: narrow it to the task's own test file(s)"
    if code == NO_MATCH_EXIT or "no test files match" in output:
        return "" if creates_tests(cmd, predicted, wt) else f"{tid}: Test `{cmd}` matched no test (exit {code}): fix the path or the test name"
    if _cannot_run(cmd, code, output):
        return f"{tid}: Test `{cmd}` cannot run (exit {code}): {output.strip()[-200:]}"
    if not code:
        return ""
    # the missing environment first: the red ids it causes would read as a red base
    return (
        missing_env_problem(tid, cmd, output, done) or red_base_problem(tid, cmd, output, done, wt, gate_cmds) or setup_problem(tid, cmd, output, predicted, wt)
    )


def _cannot_run(cmd, code, output) -> bool:
    """-> True when the failed Test line CMD never started: its program is not executable (BAD_COMMAND_EXITS), not found in the
    shell, or its path is missing in OUTPUT."""
    first = cmd.split()[0] if cmd.split() else ""
    return code in BAD_COMMAND_EXITS or "command not found" in output or ("No such file" in output and bool(first) and first in output)


def _jobs_of(ents, texts) -> list[tuple[str, str]]:
    """-> (task id, Test line) for every Test line of ENTS whose task type is not skipped (SKIP_TYPES)."""
    jobs = []
    for e in ents:
        text = texts[e["id"]]
        if task_type(text) not in SKIP_TYPES:
            jobs += [(e["id"], cmd) for cmd in task_text.field(text, TEST_FIELD) if cmd]
    return jobs


def _run_line(runner, wt, cmd, env, sync_cmd, synced) -> tuple[int, str, bool]:
    """-> (exit code, output, synced) of one Test line CMD run by RUNNER in WT. A missing runner runs SYNC_CMD once per stage (SYNCED says it ran already) and the line again."""
    code, out = runner(wt, cmd, env)
    if code == TESTRUN_MISSING_RUNNER_EXIT and sync_cmd and not synced:
        runner(wt, sync_cmd, env)
        code, out = runner(wt, cmd, env)
        synced = True
    return code, out, synced


def testrun_stage(d, repo, runner=run_timed, sync_cmd=None, ref="HEAD") -> tuple[int, list[str]]:
    """-> (count of Test lines run, problems) over the tasks of stage D; each line runs once by RUNNER(wt, cmd) in a throwaway detached worktree of REPO at REF (default HEAD; removed afterwards). A line that exits TESTRUN_MISSING_RUNNER_EXIT gets one `setup:` note on stderr, not a problem: when SYNC_CMD is set it runs once in the worktree first and the line runs again."""
    ents = read_entries(d)
    texts = {e["id"]: read_text(os.path.join(d, e["id"] + ".md")) for e in ents}
    jobs = _jobs_of(ents, texts)
    if not jobs:
        return 0, []
    own = {tid: paths_in(text) for tid, text in texts.items()}
    predicted = {tid: predicted_with_deps(ents, tid, own) for tid, _ in jobs}
    done = {tid: "\n".join(task_text.done_block(text)) for tid, text in texts.items()}
    cfg = project(repo)
    gates = gate_cmds_of(cfg)
    stage = os.path.relpath(d, os.path.join(repo, WORK_DIR))
    probs = []
    with tempfile.TemporaryDirectory(prefix=PLAN_TESTRUN_TMP_PREFIX) as tmp:
        wt = os.path.join(tmp, "wt")
        added = gitx.run(repo, "worktree", "add", "--detach", wt, ref)
        if added.returncode:
            return 0, [f"testrun: git worktree add failed: {added.stderr.strip()}"]
        try:
            try:  # the lines run in the environment a job worktree gets; KEEP: the finally below removes the worktree
                worktree_setup.run_setup(repo, stage, SETUP_STEP, wt, cfg, keep=True)
            except RuntimeError as e:
                return 0, [f"testrun: {e}"]
            t0 = time.monotonic()
            synced = False
            env = test_env(cfg, wt)  # the env a phase done check gets, made absolute against the worktree the lines run in
            for i, (tid, cmd) in enumerate(jobs, 1):
                code, out, synced = _run_line(runner, wt, cmd, env, sync_cmd, synced)  # the sync runs once per stage
                if code == TESTRUN_MISSING_RUNNER_EXIT:
                    print(f"setup: {tid} Test `{cmd}` exit {code}: its runner is missing in a fresh checkout (not a plan error)", file=sys.stderr, flush=True)
                elif msg := judge(tid, cmd, code, out, predicted[tid], wt, done[tid], gates):
                    probs.append(msg)
                print(f"testrun: {i}/{len(jobs)} {tid} {time.monotonic() - t0:.1f} s", file=sys.stderr, flush=True)
        finally:
            gitx.run(repo, "worktree", "remove", "--force", wt)
            gitx.run(repo, "worktree", "prune")
    return len(jobs), probs
