"""plan.py testrun: run each task's `Test:` line once in a throwaway worktree of the repo HEAD before dispatch, and reject a line that cannot validate its task (no test matches, bad command, a setup failure on a module or file the task does not create). Each line runs with the project's test_env, after the project's `worktree_setup` ran once in the worktree; a failing setup is a problem. A failing test is accepted: the change it checks is the missing work. Tasks of Type webtest or report are skipped; the checkout and `.work` stay untouched."""

import contextlib
import glob
import os
import re
import shlex
import shutil
import sys
import tempfile
import time
from collections.abc import Iterator

from . import gitx, scratch, task_text, worktree_setup
from .changed_select import has_test_name
from .configuration import (
    ASSERTION_LINE_RE,
    BUILD_SETTING,
    COMPARE_HEAD_RE,
    COMPARE_LOOKBACK,
    DIFF_LINE_RE,
    MISSING_ENV_RES,
    PLAN_TESTRUN_TMP_PREFIX,
    REPORT_SPLIT_RE,
    SETUP_FAILURE,
    TEST_TIMEOUT_EXIT,
    TESTRUN_MISSING_RUNNER_EXIT,
    WORK_DIR,
)
from .configuration.project import project, test_env
from .file_commands import nothing_ran
from .plan_done_exist import names_predicted
from .plan_dryrun import TIMED_OUT_RE, run_timed
from .plan_files import paths_in, read_entries, task_type
from .plan_rules_gates import transitive_deps
from .project_commands import check_commands
from .util import read_text, strip_qrun_prefix

TEST_FIELD = "Test"
CHECKOUT_DIR = "wt"  # the throwaway worktree in its temp dir
SETUP_STEP = "testrun"  # the name the worktree setup of the throwaway worktree is logged under
SKIP_TYPES = ("webtest", "report")  # no dev worktree to test: the web-tester or the report reader checks them
NO_MATCH_EXIT = 3  # the runner's "skipped or empty" exit: nothing ran
BAD_COMMAND_EXITS = (126,)  # shell: found but not executable (a missing runner, exit TESTRUN_MISSING_RUNNER_EXIT, is a setup note)
PY_EXT = ".py"  # a module file: a dotted module name maps to `<path>.py`
INIT_FILE = "__init__.py"  # a package: a dotted module name maps to `<path>/__init__.py`
PATH_SEP = "/"
MODULE_SEP = "."
FILE_WORD_RE = re.compile(r"/|\.\w+$")  # a word of a command that names a file or a folder


def build_cmds_of(repo) -> list[str]:
    """-> the `build` commands of the project in REPO: they run once when a Test line's runner is missing, [] = none."""
    return project(repo).get(BUILD_SETTING) or []


def _selectors(cmd) -> list[tuple[str, bool]]:
    """-> the words of CMD that may name tests, each with True when it follows an option and so may be its value: no options, no program, and not the words
    before the `--` of the qrun wrapper nor the module of `python3 -m runner`."""
    words = shlex.split(strip_qrun_prefix(cmd))
    start = 3 if words[1:2] == ["-m"] else 1
    return [(w, words[i - 1].startswith("-") and words[i - 1] != "--") for i, w in enumerate(words) if i >= start and not w.startswith(("-", "@"))]


def _holds_predicted(folder, predicted) -> bool:
    """True when FOLDER, a word of a Test line (`./pkg`, `web/`, `./...`), is a folder with one of the PREDICTED paths in it."""
    at = os.path.normpath(folder.removesuffix("..."))
    return bool(predicted) if at == "." else any(f"/{at}/" in f"/{p}" for p in predicted)


def _test_file_words(cmd, predicted) -> list[str]:
    """-> the words of CMD that name a test file: each that names a path in PREDICTED; of the others a path without a closing `*`, or a bare glob, that is no
    folder with a predicted path in it and not the value of an option."""
    own, others = [], []
    for w, valued in _selectors(cmd):
        if names_predicted(w, predicted):
            own.append(w)
        elif not valued and (PATH_SEP in w) != w.endswith("*") and not _holds_predicted(w, predicted):
            others.append(w)
    return own + others


def creates_tests(cmd, predicted, wt) -> bool:
    """True when CMD names a path in PREDICTED that no file of the HEAD worktree WT matches, and no other test file: the task creates the test."""
    if wt is None:
        return False
    toks = _test_file_words(cmd, predicted)
    here = [tok for tok in toks if glob.glob(os.path.join(wt, tok))]
    if any(tok.endswith((PY_EXT, "*")) for tok in here):
        return False
    new = [tok for tok in toks if tok not in here]  # any other file that is there may be the runner script or its settings
    return bool(new) and all(names_predicted(tok, predicted) for tok in new)


def may_select_new(cmd, predicted) -> bool:
    """True when CMD can name a test that the task adds to a file it changes: a word of CMD names a path in PREDICTED or a folder that holds one, and an
    option of CMD has a value that is no path (`-k new_case`, `-t "new case"`, `-run=TestNew`). No test may match such a line before the task is done."""
    words = _selectors(cmd)
    valued = any(w.startswith("-") and "=" in w for w in shlex.split(cmd)) or any(after and not FILE_WORD_RE.search(w) for w, after in words)
    return valued and any(names_predicted(w, predicted) or _holds_predicted(w, predicted) for w, _ in words)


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
    return f"{tid}: Test `{cmd}` lacks its test environment ({missing}): set `env` in pipeline.json before the stage starts"


def gate_cmds_of(cfg) -> frozenset[str]:
    """-> the commands of the project's checks, without the qrun wrapper: a Test line that is one of them is a gate, not a test."""
    return frozenset(check_commands(cfg))


def _names_id(test_id, text) -> bool:
    """-> True when TEST_ID occurs in TEXT as a whole id: not as the prefix of a longer name (`test_a` in `test_abc`) nor inside a longer path."""
    return re.search(r"(?<![\w./])" + re.escape(test_id) + r"(?!\w)", text) is not None


def red_gate_problem(tid, cmd, gate_cmds=frozenset()) -> str:
    """-> problem string or '' for a Test line CMD that failed on the base: refused when CMD is one of GATE_CMDS, because a gate that is red on the
    base is not a test of the task. Any other failing line is accepted."""
    if strip_qrun_prefix(cmd.strip()) in gate_cmds:
        return f"{tid}: Test `{cmd}` is a configured gate and exits non-zero on the base: fix the base first, or give the task its own test line"
    return ""


def _no_match(tid, cmd, code) -> str:
    return f"{tid}: Test `{cmd}` matched no test (exit {code}): fix the path or the test name"


def empty_exit(cmd, code, predicted) -> bool:
    """-> True when the exit CODE of the Test line CMD means that no test ran (file_commands.nothing_ran over the test files it names, else over the test
    files in PREDICTED)."""
    named = [w for w in _test_file_words(cmd, predicted) if os.path.splitext(w)[1]]
    return nothing_ran(code, named or [p for p in predicted if has_test_name(p)])


def judge_empty(tid, cmd, code, predicted, wt) -> str:
    """-> problem string or '' for a Test line whose exit CODE means that no test ran (empty_exit): accepted only for a test the
    task writes, in a new file, in one it changes, or in a folder the line names."""
    in_folder = any(_holds_predicted(w, predicted) for w, valued in _selectors(cmd) if not valued)
    return "" if creates_tests(cmd, predicted, wt) or may_select_new(cmd, predicted) or in_folder else _no_match(tid, cmd, code)


def judge(tid, cmd, code, output, predicted=(), wt=None, done="", gate_cmds=frozenset()) -> str:
    """-> problem string or '' for one Test line run once in a fresh worktree. PREDICTED are the Predicted paths of the task and of its dependencies, WT the HEAD worktree: a no-match exit on a test file the task creates is accepted. A failed run whose output names a missing module the task does not create, or a missing file the Test line names, is a setup problem. A failed run of a configured gate (red_gate_problem) is a problem. A Test line killed at the step time limit (TEST_TIMEOUT_EXIT) is a problem: it must be narrowed. A missing runner (TESTRUN_MISSING_RUNNER_EXIT) is no problem here: testrun_stage reports it as a setup note."""
    if code == TESTRUN_MISSING_RUNNER_EXIT:
        return ""
    if code == TEST_TIMEOUT_EXIT:
        limit = f" ({m[1]} s)" if (m := TIMED_OUT_RE.search(output)) else ""
        return f"{tid}: Test `{cmd}` exceeds the step time limit{limit}: narrow it to the task's own test file(s)"
    if code == NO_MATCH_EXIT or "no test files match" in output:
        return "" if creates_tests(cmd, predicted, wt) else _no_match(tid, cmd, code)
    if _cannot_run(cmd, code, output):
        return f"{tid}: Test `{cmd}` cannot run (exit {code}): {output.strip()[-200:]}"
    if not code:
        return ""
    return missing_env_problem(tid, cmd, output, done) or red_gate_problem(tid, cmd, gate_cmds) or setup_problem(tid, cmd, output, predicted, wt)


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


def _run_line(runner, wt, cmd, env, build, built) -> tuple[int, str, bool]:
    """-> (exit code, output, built) of one Test line CMD run by RUNNER in WT. A missing runner runs the BUILD commands once per stage (BUILT says they ran
    already) and the line again."""
    code, out = runner(wt, cmd, env)
    if code == TESTRUN_MISSING_RUNNER_EXIT and build and not built:
        for line in build:
            runner(wt, line, env)
        code, out = runner(wt, cmd, env)
        built = True
    return code, out, built


class CheckoutError(RuntimeError):
    """The throwaway checkout of a Test run could not be made or set up."""


def _sweep_checkouts(source) -> None:
    """Remove the throwaway checkouts of processes that were killed in the middle, and their worktree entries in the git repo SOURCE. One of another repo loses
    its folder here; its entry goes when that repo makes its next checkout."""
    for left in scratch.dead_owner_dirs(tempfile.gettempdir(), PLAN_TESTRUN_TMP_PREFIX):
        gitx.try_run(source, "worktree", "remove", "--force", "--force", os.path.join(left, CHECKOUT_DIR))  # twice: also one that git still has locked
        shutil.rmtree(left, ignore_errors=True)
    gitx.try_run(source, "worktree", "prune")


@contextlib.contextmanager
def checkout(d, repo, ref="HEAD", source=None, within=None) -> Iterator[str]:
    """A throwaway detached worktree of REPO at REF with the environment a job worktree of stage D gets; removed afterwards, one that a kill left behind
    at the next call. CheckoutError when it cannot be made. SOURCE: the git repo, when the workspace REPO holds it in a subfolder. WITHIN: the seconds the
    project's setup commands may take in all."""
    source = source or repo
    stage = os.path.relpath(d, os.path.join(repo, WORK_DIR))
    _sweep_checkouts(source)
    with tempfile.TemporaryDirectory(prefix=f"{PLAN_TESTRUN_TMP_PREFIX}{os.getpid()}-") as tmp:
        wt, cfg = os.path.join(tmp, CHECKOUT_DIR), project(repo)
        added = gitx.run(source, "worktree", "add", "--detach", wt, ref)
        if added.returncode:
            raise CheckoutError(f"git worktree add failed: {added.stderr.strip()}")
        try:
            try:  # KEEP: the finally below removes the worktree
                worktree_setup.seed_tree(source, wt, cfg)
                worktree_setup.run_setup(repo, stage, SETUP_STEP, wt, cfg, keep=True, within=within)
                worktree_setup.link_shared(source, wt)
            except RuntimeError as e:
                raise CheckoutError(str(e)) from e
            yield wt
        finally:
            gitx.run(source, "worktree", "remove", "--force", wt)
            gitx.run(source, "worktree", "prune")


def run_lines(d, repo, wt, runner=run_timed, build=(), only=None) -> tuple[int, list[str]]:
    """-> (count of Test lines run, problems) over the tasks of stage D, or over task ONLY: each line once in the checkout WT of REPO (see testrun_stage)."""
    ents = read_entries(d)
    texts = {e["id"]: read_text(os.path.join(d, e["id"] + ".md")) for e in ents}
    jobs = _jobs_of([e for e in ents if only in (None, e["id"])], texts)
    own = {tid: paths_in(text) for tid, text in texts.items()}
    cfg = project(repo)
    gates = gate_cmds_of(cfg)
    probs: list[str] = []
    t0 = time.monotonic()
    built = False
    env = test_env(cfg, wt)  # the env a phase done check gets, made absolute against the worktree the lines run in
    for i, (tid, cmd) in enumerate(jobs, 1):
        predicted = predicted_with_deps(ents, tid, own)
        code, out, built = _run_line(runner, wt, cmd, env, build, built)
        if code == TESTRUN_MISSING_RUNNER_EXIT:
            print(f"setup: {tid} Test `{cmd}` exit {code}: its runner is missing in a fresh checkout (not a plan error)", file=sys.stderr, flush=True)
        elif empty_exit(cmd, code, predicted):
            probs += filter(None, [judge_empty(tid, cmd, code, predicted, wt)])
        elif msg := judge(tid, cmd, code, out, predicted, wt, "\n".join(task_text.done_block(texts[tid])), gates):
            probs.append(msg)
        print(f"testrun: {i}/{len(jobs)} {tid} {time.monotonic() - t0:.1f} s", file=sys.stderr, flush=True)
    return len(jobs), probs


def testrun_stage(d, repo, runner=run_timed, build=(), ref="HEAD") -> tuple[int, list[str]]:
    """-> (count of Test lines run, problems) over the tasks of stage D; each line runs once by RUNNER(wt, cmd) in a throwaway detached worktree of REPO at REF (default HEAD; removed afterwards). A line that exits TESTRUN_MISSING_RUNNER_EXIT gets one `setup:` note on stderr, not a problem: the BUILD commands, when there are any, run once in the worktree first and the line runs again."""
    ents = read_entries(d)
    if not _jobs_of(ents, {e["id"]: read_text(os.path.join(d, e["id"] + ".md")) for e in ents}):
        return 0, []
    try:
        with checkout(d, repo, ref) as wt:
            return run_lines(d, repo, wt, runner, build)
    except CheckoutError as e:
        return 0, [f"testrun: {e}"]
