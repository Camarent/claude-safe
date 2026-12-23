#!/usr/bin/env python3
"""testrun: script step after a dev reports DONE. Runs the task's `Test:` lines in the task's job worktree.

    python3 -I /root/.claude/tools/testrun.py --stage S --task task-N [--dir D]

Prints `VERDICT: DONE` (all green, or no Test line), `VERDICT: FAIL` plus the last lines of the failing command's output (the dev reworks it), or `VERDICT: BLOCKED` when the Test lines cannot run at all (no job worktree, runner error, exit 126/127, missing command or module: the lead decides).
Commands run without a shell, one per `Test:` line, in the first job worktree root (else in --dir); a line that needs a shell is brieflint's problem."""

import argparse
import contextlib
import os
import re
import shlex
import signal
import subprocess
import sys
import time
from pathlib import Path

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]  # -I drops the script dir
import wt
from localmodel.prereview import job_diff
from pipeline import (
    dev_gate_audit,
    empty_tests,
    gate_artifacts,
    gate_paths,
    gate_record,
    gate_secrets,
    gate_slots,
    gate_source_guards,
    gitx,
    linkguard,
    maincheck,
    worktree,
)
from pipeline.configuration import (
    ADD_REPO_CMD,
    AFFECTED_NOT_TEST_PATHS,
    AFFECTED_RUN_MAX,
    AFFECTED_SKIP_DIRS,
    AFFECTED_SKIP_FILE,
    AFFECTED_TEST_CMD_KEY,
    AFFECTED_TEST_DIRS,
    AFFECTED_TEST_NAME_RE,
    BLOCKED,
    CHAIN_AND,
    CHAIN_SPLIT_RE,
    CITE_DIFF_MAX_CHARS,
    DONE,
    EMPTY_TEST_DEFAULT,
    EMPTY_TEST_FILE_KEY,
    EMPTY_TEST_FILE_RE,
    EMPTY_TEST_KEY,
    EMPTY_TEST_MARKER_DEFAULT,
    EMPTY_TEST_MARKER_KEY,
    FAIL,
    GATE_ARTIFACT_LINE,
    GATE_HEAVY_KEY,
    GATE_HEAVY_SLOTS_DEFAULT,
    GATE_HEAVY_SLOTS_KEY,
    GATE_SLOTS_DEFAULT,
    GATE_SLOTS_KEY,
    GATE_TIMEOUT_S,
    GIT_TIMEOUT_S,
    MARKER_NODE_SEP,
    REPO_PATH_SEP,
    SHELL_COMMAND_FLAG_RE,
    SHELL_RUNNER_WORDS,
    TEST_ENV_KEY,
    TEST_EXT_CLASS,
    WORK_DIR,
    project,
    repo_dir,
    tool_cmd,
    work_branch,
)
from pipeline.configuration.pr_gates import CACHED_GREEN_NOTE
from pipeline.plan_check import LEAD_MARK, is_lead_verified
from pipeline.plan_files import task_affected_tests, task_type_of
from pipeline.plan_testcmd import bare_part
from pipeline.util import read_text

TIMEOUT_S = GATE_TIMEOUT_S
TAIL_LINES = 40
BLOCKED_EXIT = (126, 127)  # not executable / command not found
SCAN_NOTE_PREFIXES = ("secret scan error:", "gitleaks exit ")  # gate_secrets.scan_diff reports its own failures as lines of these forms: notes, never findings
NO_DIFF_NOTE = "job-diff checks skipped: the job diff is unavailable"  # the skip note of every job-diff check when the diff cannot be read
NO_TEST_NOTE = "test run skipped: the task has no Test line"  # the note of a task with no Test line: nothing ran
# a `Heavy: yes` line in the task brief: its gate runs take a heavy slot first (_slots_of)
HEAVY_YES_RE = re.compile(r"^[ \t]*Heavy[ \t]*:[ \t]*yes\b", re.I | re.M)
NOT_GREEN_SKIP_NOTES = (NO_TEST_NOTE, NO_DIFF_NOTE)  # skip notes that mean no green check: a task with no Test line, an unreadable job diff


def _test_cmds(text, lead):
    """The commands of the `Test:` lines of a task brief, backticks stripped: the lead-verified ones when `lead` is True, else the ones the dev runs."""
    return [c for c in (m[1].strip().strip("`").strip() for m in re.finditer(r"(?m)^Test:\s*(.+)$", text) if is_lead_verified(m[0]) == lead) if c]


def test_lines(text):
    """The commands the dev runs: the `Test:` lines not marked lead-verified."""
    return _test_cmds(text, lead=False)


def lead_lines(text):
    """The commands of the lead-verified `Test:` lines, marker and its `#` comment removed: the driver runs them after the dev reports DONE."""
    return [re.sub(rf"(\s+#)?\s+{LEAD_MARK}\s*$", "", c).strip() for c in _test_cmds(text, lead=True)]


def and_parts(cmd):
    """-> the commands of CMD cut at each `&&` outside quotes, in order; blank ones dropped. A Test line runs with no shell, so the caller runs them one by one and stops at the first red one."""
    cuts = [m for m in re.finditer(CHAIN_SPLIT_RE, cmd) if m[0] == CHAIN_AND]
    parts = (cmd[a:b].strip() for a, b in zip([0, *(m.end() for m in cuts)], [*(m.start() for m in cuts), len(cmd)], strict=True))
    return [p for p in parts if p]


def workdir(d, stage, task):
    """Root of the task's job worktree; the repo folder (D when `repo` is unset) only when worktrees are off. None when they are on and the task has no worktree (never test the main checkout, except for a `Type: webtest` task)."""
    info = wt.live_job(d, stage, task)
    if info:
        return info["root"]
    cfg = project(d)
    if cfg.get("worktrees") and not _webtest(d, stage, task):
        return None
    return repo_dir(d, cfg)


def _webtest(d, stage, task):
    """True for a `Type: webtest` task: the web-tester made no change, so its Test lines (a check of the report file) run on the stage branch checkout."""
    return task_type_of(d, stage, task) == "webtest"


def _imported_by_changes(cwd, top):
    """True when a changed or new .py file under cwd has `import top` / `from top`. Git status lists the changes; no git -> False."""
    try:
        st = gitx.run(cwd, "status", "--porcelain", "-z", "-uall", timeout=GIT_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return False
    pat = re.compile(rf"^\s*(import|from)\s+{re.escape(top)}\b", re.M)
    for ln in st.stdout.split("\0"):  # -z: raw names, NUL-separated (a rename lists its old name as its own entry, harmless here)
        path = os.path.join(cwd, ln[3:])
        if path.endswith(".py") and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    if pat.search(f.read()):
                        return True
            except OSError:
                continue
    return False


def outside_writes(d, stage, task):
    """-> "" or the FAIL note for a dev that wrote to the main checkout (maincheck.check: named, never deleted) or through a link to a nested repo its task does not list (linkguard.check: tracked changes are reverted, a patch is kept)."""
    if not wt.live_job(d, stage, task):
        return ""
    notes = [maincheck.check(d, stage, task), linkguard.check(d, stage, task, ADD_REPO_CMD.format(tool=tool_cmd("wt.py"), stage=stage, task=task, dir=d))]
    return "\n".join(n for n in notes if n)


def outside_verdict(note):
    """-> (BLOCKED, note) when NOTE is main-checkout dirt (maincheck: the lead clears it, the dev is not at fault), else (FAIL, note) for a dev's own write (linkguard). Callers pass the outside_writes note."""
    return (BLOCKED if maincheck.dirt(note) else FAIL), note


def _tree(cwd):
    """Tree hash of cwd for the gate-run record, or None: a record error never blocks the run."""
    try:
        return gate_record.tree_hash(cwd)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return None


def _passed(cwd, c, tree, env=None):
    """The green record of Test line c on this tree under the test_env setting ENV (skip it), or None: a record error runs the line as before."""
    try:
        return gate_record.find_passed(cwd, shlex.split(c), tree, env=env)
    except (OSError, ValueError, TypeError, subprocess.SubprocessError):
        return None


def _bare_note(c, kind):
    """-> the FAIL note for a Test line C of KIND that holds a shell operator testrun cannot run: testrun runs no shell, so the line is never run."""
    return f"FAIL {kind} `{c}` holds a shell operator testrun cannot run (no shell): wrap the shell part as cs-qrun -- bash -c '...'"


def _bare_refusals(cmds):
    """-> FAIL note lines for the dev's Test line commands CMDS that hold a shell operator (`bare_part`); those lines never run."""
    return [_bare_note(c, "Test line") for c in cmds if bare_part(c)]


def _run_lead(cwd, cmds, runner):
    """Run the lead-verified Test lines in cwd, every time (no green-tree skip). -> FAIL note lines for the red ones and for the lines with a bare shell operator (never run); the dev verdict is not changed."""
    notes = []
    for line in cmds:
        if bare_part(line):
            notes.append(_bare_note(line, "lead-verified"))
            continue
        for c in and_parts(line):
            try:
                p = runner(shlex.split(c), cwd=cwd, capture_output=True, text=True, errors="replace", timeout=TIMEOUT_S)
            except (OSError, ValueError, subprocess.TimeoutExpired) as e:
                notes.append(f"FAIL lead-verified `{c}` could not run: {e}")
                break
            if p.returncode != 0:
                full = (p.stdout + p.stderr).strip()
                out = "\n".join(full.splitlines()[-TAIL_LINES:])
                notes.append(f"FAIL lead-verified `{c}` exited {p.returncode}:\n{out}")
                break
    return notes


def job_base(cwd, d, stage):
    """The job base of the task diff in cwd: the merge-base of HEAD and the stage work branch, else HEAD~1."""
    return (gitx.try_out(cwd, "merge-base", "HEAD", work_branch(project(d), stage)) or "").strip() or "HEAD~1"


def gate_findings(cwd, d, stage):
    """Secret scan and path-dependent asserts of the task diff in cwd, against the job base -> finding lines and scanner note lines."""
    base = job_base(cwd, d, stage)
    return gate_secrets.scan_diff(cwd, base, project(d)) + gate_paths.path_dependent_tests(cwd, base)


def _guard_red(cwd, d, stage, runner, slots):
    """-> (verdict, note) of the source guard run when it is red, else None. Nothing runs unless `source_guard_tests` lists a file that exists and the diff changes a test file."""
    cmd = gate_source_guards.guard_cmd(project(d), cwd, job_base(cwd, d, stage))
    return _run_line(cwd, cmd, runner, slots) if cmd else None


def _split(line):
    """-> the argv of a Test line part LINE; [] when its quoting does not parse (such a line names no test file)."""
    try:
        return shlex.split(line)
    except ValueError:
        return []


def _argv_selectors(argv):
    """-> the test-file arguments of ARGV: tokens whose path (before a pytest `::` node id) has a test file name (AFFECTED_TEST_NAME_RE on the basename)."""
    return [t for t in argv if re.fullmatch(AFFECTED_TEST_NAME_RE, os.path.basename(t.split(MARKER_NODE_SEP)[0]))]


def _shell_argv(argv):
    """-> True when ARGV runs a shell string: a SHELL_RUNNER_WORDS word (by basename) with a SHELL_COMMAND_FLAG_RE word (-c, -lc, -xc) somewhere after it, before the first test-file argument. Options may sit between the two (`bash -e -c`). Such a string is opaque, so no test file can be handed to it as an argument."""
    for i, word in enumerate(argv):
        if os.path.basename(word) not in SHELL_RUNNER_WORDS:
            continue
        for later in argv[i + 1 :]:
            if _argv_selectors([later]):
                break
            if re.fullmatch(SHELL_COMMAND_FLAG_RE, later):
                return True
    return False


def _test_class(name):
    """-> the runner class of the test file NAME (a pytest node id is cut off): its extension's class in TEST_EXT_CLASS, else the bare extension."""
    ext = os.path.splitext(name.split(MARKER_NODE_SEP)[0])[1].lstrip(".")
    return TEST_EXT_CLASS.get(ext, ext)


def _runner_prefixes(parts):
    """-> [(argv before the test-file argument, True when that argument is a repo path, class of that test file)] for each Test line part PARTS that names a test file after a runner word, in Test line order. A shell-string part (_shell_argv) is never a runner."""
    out = []
    for part in parts:
        argv = _split(part)
        if _shell_argv(argv):
            continue
        sel = _argv_selectors(argv)
        if sel and argv.index(sel[0]):
            out.append((argv[: argv.index(sel[0])], REPO_PATH_SEP in sel[0], _test_class(sel[0])))
    return out


def _changed_test_files(cwd, base):
    """-> (runnable, skipped): the test files the job diff against BASE changes or adds and that exist in CWD, as sorted repo paths. A file under an AFFECTED_SKIP_DIRS folder is skipped (the runner cannot discover it). Deleted files and helpers (basename not AFFECTED_TEST_NAME_RE, conftest) are in neither."""
    tracked = gitx.try_out(cwd, "diff", "--name-only", "--diff-filter=d", base, timeout=GIT_TIMEOUT_S) or ""
    new = gitx.try_out(cwd, "ls-files", "--others", "--exclude-standard", timeout=GIT_TIMEOUT_S) or ""
    names = {n for n in (*tracked.splitlines(), *new.splitlines()) if n and os.path.isfile(os.path.join(cwd, n))}
    runnable: list[str] = []
    skipped: list[str] = []
    for name in sorted(names):
        if name in AFFECTED_NOT_TEST_PATHS or not re.fullmatch(AFFECTED_TEST_NAME_RE, os.path.basename(name)):
            continue
        in_skipped_dir = any(p in AFFECTED_SKIP_DIRS for p in name.split(REPO_PATH_SEP)[:-1])
        (skipped if in_skipped_dir else runnable).append(name)
    return runnable, skipped


def _changed_tests(cwd, d, stage, parts, runner, slots):
    """-> (red verdict or None, notes). Runs the changed or new test files of the job diff that no Test line PARTS selects: each file with the Test line runner whose named test file has the same runner class (_test_class), the rest with the project's affected_test_cmd. A file no runner covers is a note only ('left to the phase gate'), never a new failure."""
    runnable, skipped = _changed_test_files(cwd, job_base(cwd, d, stage))
    selected = {os.path.basename(s.split(MARKER_NODE_SEP)[0]) for part in parts for s in _argv_selectors(_split(part))}
    todo = [n for n in runnable if os.path.basename(n) not in selected]
    notes = [f"{len(skipped)} changed test file(s) not run, the runner cannot discover them: {' '.join(skipped)}"] if skipped else []
    if not todo:
        return None, notes
    runners: dict[str, tuple[list[str], bool]] = {}  # class -> (prefix, by_path) of the first Test line runner of that class
    for prefix, by_path, cls in _runner_prefixes(parts):
        runners.setdefault(cls, (prefix, by_path))
    groups, rest = _split_by_runner(todo, runners)
    reds, run_notes = _run_by_class(cwd, groups, runners, runner, slots)
    notes.extend(run_notes)
    if rest:
        red, note = _run_rest(cwd, d, rest, runner, slots)
        if red:
            reds.append(red)
        notes.append(note)
    return (reds[0] if reds else None), notes


def _split_by_runner(todo, runners):
    """-> (groups, rest): TODO files grouped by their runner class when RUNNERS (class -> prefix) holds that class, the rest in REST."""
    groups: dict[str, list[str]] = {}
    rest: list[str] = []
    for n in todo:
        cls = _test_class(n)
        if cls in runners:
            groups.setdefault(cls, []).append(n)
        else:
            rest.append(n)
    return groups, rest


def _run_by_class(cwd, groups, runners, runner, slots):
    """-> (red verdicts, notes): one run per runner class of GROUPS, with the Test line runner prefix of that class from RUNNERS."""
    reds: list[tuple[str, str]] = []
    notes: list[str] = []
    for cls, files in groups.items():
        prefix, by_path = runners[cls]
        names = [n if by_path else os.path.basename(n) for n in files]
        red = _run_line(cwd, shlex.join([*prefix, *names]), runner, slots)
        if red:
            reds.append(red)
        notes.append(f"{len(names)} changed test file(s) run with the Test line runner: {' '.join(names)}")
    return reds, notes


def _run_rest(cwd, d, rest, runner, slots):
    """-> (red verdict or None, note) for the REST files no Test line runner covers: the project's affected_test_cmd runs them, or they are left to the phase gate."""
    template = project(d).get(AFFECTED_TEST_CMD_KEY)
    if not template or _shell_argv(_split(template)):
        return None, f"{len(rest)} changed test file(s) not run, left to the phase gate: {' '.join(rest)}"
    red = _run_line(cwd, template.replace("{files}", " ".join(shlex.quote(n) for n in rest)), runner, slots)
    return red, f"{len(rest)} changed test file(s) run with the affected_test_cmd: {' '.join(rest)}"


def _gate(cwd, d, stage, scan):
    """-> (finding lines, note lines) of the secret and path gates. A scanner that cannot run is a note: it never blocks the run."""
    try:
        lines = scan(cwd, d, stage)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return [], [f"gate scan could not run: {e}"]
    notes = [x for x in lines if x.startswith(SCAN_NOTE_PREFIXES)]
    return [x for x in lines if not x.startswith(SCAN_NOTE_PREFIXES)], notes


def _in_tree(cwd, top):
    """True when the job tree under cwd holds a package folder or a module file named TOP. AFFECTED_SKIP_DIRS (.git, .wt, ...) are not searched."""
    for _root, dirs, files in os.walk(cwd):
        dirs[:] = [x for x in dirs if x not in AFFECTED_SKIP_DIRS]
        if top in dirs or f"{top}.py" in files:
            return True
    return False


def _red_verdict(cwd, c, p):
    """-> (BLOCKED or FAIL, note) of a Test line C that exited non-zero in process P: a missing third-party module or command is BLOCKED; a repo module missing from the import (in the job tree, or imported by the change), or a red test, is FAIL."""
    full = (p.stdout + p.stderr).strip()
    out = "\n".join(full.splitlines()[-TAIL_LINES:])
    missing = re.search(r"No module named '?([\w.]+)", full)
    top = missing.group(1).split(".")[0] if missing else ""
    if missing and not (_in_tree(cwd, top) or _imported_by_changes(cwd, top)):
        return BLOCKED, f"`{c}` cannot run (module {missing.group(1)} not installed):\n{out}"
    if missing:  # a repo module or the dev's own bad import: a red test
        return FAIL, f"`{c}` exited {p.returncode}: repo-local or changed-code import {missing.group(1)} fails:\n{out}"
    if p.returncode in BLOCKED_EXIT or "command not found" in full:
        return BLOCKED, f"`{c}` cannot run (exit {p.returncode}; missing command):\n{out}"
    return FAIL, f"`{c}` exited {p.returncode}:\n{out}"


def _affected_file(cwd, item):
    """-> the repo path of one `Affected tests:` entry in CWD, or "" when it is no test file to run: prose after the path is dropped, `conftest.py` and a path that is not a file are skipped, a bare name is looked up under the tree."""
    words = item.replace("`", " ").split()
    name = words[0] if words else ""
    if not name.endswith(".py") or os.path.basename(name) == AFFECTED_SKIP_FILE:
        return ""
    if os.path.isfile(os.path.join(cwd, name)):
        return name
    if "/" in name:
        return ""
    for root, dirs, files in os.walk(cwd):
        dirs[:] = [x for x in dirs if x not in AFFECTED_SKIP_DIRS]
        if name in files:
            return os.path.relpath(os.path.join(root, name), cwd)
    return ""


def _not_run_note(n):
    """-> the note for N `Affected tests:` entries that are no runnable test file."""
    return f"{n} Affected entry(ies) not run: no such test file in the job tree, or conftest.py"


def _affected_cmd(text, d, cwd="."):
    """-> (command, note): the project's `affected_test_cmd` with {files} set to the first AFFECTED_RUN_MAX runnable files of the task's `Affected tests:` line (see _affected_file), and a note when entries are left out: over the cap, or not a test file. No runnable file at all gives no command and the not-run note."""
    template = project(d).get(AFFECTED_TEST_CMD_KEY)
    items = [f.strip() for f in task_affected_tests(text).split(",") if f.strip()]
    if not template or not items:
        return "", ""
    if _shell_argv(_split(template)):
        return "", _not_run_note(len(items))
    files = [f for f in (_affected_file(cwd, i) for i in items) if f]
    if not files:
        return "", _not_run_note(len(items))
    run, rest = files[:AFFECTED_RUN_MAX], len(files) - AFFECTED_RUN_MAX
    notes = [f"{rest} Affected test file(s) over the cap of {AFFECTED_RUN_MAX} not run here; the final test runs them"] if rest > 0 else []
    if len(files) < len(items):
        notes.append(_not_run_note(len(items) - len(files)))
    return template.replace("{files}", " ".join(shlex.quote(f) for f in run)), "; ".join(notes)


def slots_of(text, cfg) -> tuple[int, int | None]:
    """-> (normal slots, heavy slots or None). A task is heavy when its brief has a `Heavy: yes` line or the `gate_heavy` key is true; a heavy run takes one of the `gate_heavy_slots` heavy slots first, None when not heavy."""
    heavy = bool(HEAVY_YES_RE.search(text)) or bool(cfg.get(GATE_HEAVY_KEY))
    return cfg.get(GATE_SLOTS_KEY, GATE_SLOTS_DEFAULT), (cfg.get(GATE_HEAVY_SLOTS_KEY, GATE_HEAVY_SLOTS_DEFAULT) if heavy else None)


def _run_line(cwd, c, runner, slots):
    """-> (BLOCKED or FAIL, note) when the Test line C could not run or exited non-zero, else None. The command runs inside one of the `slots` gate slots (`slots` = (normal, heavy) from _slots_of, gate_slots.held), so parallel drivers share the cap."""
    n, heavy_n = slots
    try:
        with gate_slots.held(n, heavy_n=heavy_n):
            p = runner(shlex.split(c), cwd=cwd, capture_output=True, text=True, errors="replace", timeout=TIMEOUT_S)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return BLOCKED, f"`{c}` could not run: {e}"
    return _red_verdict(cwd, c, p) if p.returncode != 0 else None


def _import_reader(cwd, path, file_re):
    """-> ImportReader for the test file PATH in the repo CWD: a dotted module resolves to its `.py` or package `__init__.py` under CWD (leading dots: relative to PATH's folder; no dots: each ancestor folder of PATH up to the repo root, nearest first). Reads the text only, never imports, and only of a test source: the resolved file must sit under a tests folder or match FILE_RE (the `empty_test_file_re` setting). Missing, outside CWD, not a test source or unreadable -> None."""
    root = os.path.realpath(cwd)
    test_dir = os.path.dirname(os.path.join(root, path))

    def bases(level):
        if level:
            base = test_dir
            for _ in range(level - 1):
                base = os.path.dirname(base)
            return [base]
        folders = []
        base = test_dir
        while base != root and base.startswith(root + os.sep):
            folders.append(base)
            base = os.path.dirname(base)
        return [*folders, root]

    def read(module, _name):
        level = len(module) - len(module.lstrip("."))
        rel = module[level:].replace(".", os.sep)
        if not rel:
            return None
        for base in bases(level):
            for cand in (f"{rel}.py", os.path.join(rel, "__init__.py")):
                full = os.path.realpath(os.path.join(base, cand))
                rel_repo = os.path.relpath(full, root).replace(os.sep, "/")
                if full.startswith(root + os.sep) and os.path.isfile(full) and (AFFECTED_TEST_DIRS & set(rel_repo.split("/")[:-1]) or file_re.search(rel_repo)):
                    try:
                        return read_text(full)
                    except (OSError, UnicodeDecodeError):
                        return None
        return None

    return read


def _empty_test_findings(cwd, d, diff):
    """-> (FAIL note naming each test function the job diff's test files hold with no assertion, skip note). The test files are the changed files matching `empty_test_file_re` that exist in cwd. Off when the `empty_test_gate` key of pipeline.json is false; no job diff -> no finding, the skip note NO_DIFF_NOTE."""
    cfg = project(d)
    if not cfg.get(EMPTY_TEST_KEY, EMPTY_TEST_DEFAULT):
        return "", ""
    if diff is None:
        return "", NO_DIFF_NOTE
    if not diff:
        return "", ""
    file_re, marker = re.compile(cfg.get(EMPTY_TEST_FILE_KEY, EMPTY_TEST_FILE_RE)), cfg.get(EMPTY_TEST_MARKER_KEY, EMPTY_TEST_MARKER_DEFAULT)
    msgs = []
    for path in gitx.added_lines(diff):
        full = os.path.join(cwd, path)
        if not file_re.search(path) or not os.path.isfile(full):
            continue
        for name, line in empty_tests.find(read_text(full), path, marker, _import_reader(cwd, path, file_re)):
            msgs.append(f"FAIL empty test: {path}:{line} {name} has no assert, raises check or mock assertion")
    return "\n".join(msgs), ""


def _extra_checks(cwd, d, stage, text, lines, runner, slots):
    """-> (red verdict or None, notes): the Affected tests line, the guard tests and the changed test files of the job diff. The first red one returns at once with no notes."""
    affected, affected_note = _affected_cmd(text, d, cwd)
    if affected:
        red = _run_line(cwd, affected, runner, slots)
        if red:
            return red, []
    red = _guard_red(cwd, d, stage, runner, slots)
    if red:
        return red, []
    changed_red, changed_notes = _changed_tests(cwd, d, stage, [p for line in lines for p in and_parts(line)], runner, slots)
    if changed_red:
        return changed_red, []
    return None, [*([affected_note] if affected_note else []), *changed_notes]


def _kill_group(pgid):
    """SIGKILL every process of group PGID; a group already gone is not an error."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(pgid, signal.SIGKILL)


def _run_group(argv, **kw):
    """subprocess.run stand-in (keywords cwd, capture_output, text, errors, timeout): the command leads its own process group. A timeout or any interruption kills the group, reaps and re-raises; a normal exit kills the group too, so a stray child dies."""
    pipe = subprocess.PIPE if kw.pop("capture_output", False) else None
    timeout = kw.pop("timeout", None)
    with subprocess.Popen(argv, stdout=pipe, stderr=pipe, start_new_session=True, **kw) as proc:
        try:
            out, err = proc.communicate(timeout=timeout)
        finally:
            _kill_group(proc.pid)
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def _red_with_artifacts(red, cwd, d, stage, task, started, cfg):
    """-> RED (verdict, note) plus the last line GATE_ARTIFACT_LINE (the absolute artifact folder) when the red run kept files from the job worktree CWD; a run that kept nothing adds nothing. A copy error never changes the verdict."""
    verdict, note = red
    folder = gate_artifacts.collect(cwd, d, stage, task, started, cfg)
    return verdict, (note + "\n" + GATE_ARTIFACT_LINE.format(folder) if folder else note)


def run(stage, task, d, runner=_run_group, scan=gate_findings, diff_fn=job_diff, report=""):
    """-> (verdict word, note). `runner`, `scan` and `diff_fn` are injectable for tests; `report` is the dev report file. A Test line already green on the identical tree is skipped, noted with its run id. A finding of the secret or path gate is FAIL before any Test line runs. Green Test lines then run the empty-test check (`_diff_findings`)."""
    try:
        text = Path(d, WORK_DIR, stage, f"{task}.md").read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return BLOCKED, f"task brief unreadable, Test lines not run: {e}"
    cmds, leads = test_lines(text), lead_lines(text)
    cfg = project(d)
    slots = slots_of(text, cfg)
    outside = outside_writes(d, stage, task)
    if outside:
        return outside_verdict(outside)
    if not cmds and not leads:
        return DONE, NO_TEST_NOTE
    bare = _bare_refusals(cmds)
    if bare:
        return FAIL, "\n".join(bare)
    cwd = workdir(d, stage, task)
    if cwd is None:
        return BLOCKED, "no job worktree for this task: the Test lines would run on the main checkout, so they were not run"
    findings, gate_notes = _gate(cwd, d, stage, scan)
    if findings:
        return FAIL, "\n".join(["secret or path gate: findings in the task diff", *findings])
    tree = _tree(cwd)  # taken once, before any line runs: each line is keyed on the tree the dev left
    started = time.time()  # the gate artifacts are the files the Test lines write in the job worktree from here on
    red, skipped = _run_cmds(cwd, cmds, tree, runner, slots, cfg.get(TEST_ENV_KEY) or {})
    if red:
        return _red_with_artifacts(red, cwd, d, stage, task, started, cfg)
    red, extra_notes = _extra_checks(cwd, d, stage, text, [*cmds, *leads], runner, slots)
    if red:
        return _red_with_artifacts(red, cwd, d, stage, task, started, cfg)
    lead_notes = _run_lead(cwd, leads, runner)  # a red lead-verified line is a note, never a BLOCKED or FAIL of the dev
    fail, skips = _diff_findings(cwd, d, stage, task, diff_fn)
    if fail:
        return FAIL, fail
    dev_warns = dev_gate_audit.warn_task(d, stage, task)  # warnings only: the DONE verdict stands
    return DONE, "\n".join(
        [
            f"{len(cmds)} Test line(s) green in {cwd}",
            *gate_notes,
            *skipped,
            *extra_notes,
            *lead_notes,
            *skips,
            *dev_warns,
        ]
    )


def _run_cmds(cwd, cmds, tree, runner, slots, env):
    """-> (red verdict or None, skip notes). Each Test line part runs unless it already passed on the same `tree` under the test_env setting ENV; the first red part returns at once."""
    skipped = []
    for c in (part for line in cmds for part in and_parts(line)):
        hit = _passed(cwd, c, tree, env) if tree else None
        if hit:
            skipped.append(CACHED_GREEN_NOTE.format(c=c, how=gate_record.skip_note(cwd, hit)))
            continue
        red = _run_line(cwd, c, runner, slots)
        if red:
            return red, skipped
    return None, skipped


def run_merged_lines(cwd, cmds, runner, slots, env):
    """-> (red verdict or None, skip notes): the Test lines CMDS of several merged tasks, run once on the merged tree CWD. Same slots, test_env ENV and identical-tree skip as a task's own run; RUNNER None runs them for real."""
    return _run_cmds(cwd, cmds, _tree(cwd), runner or _run_group, slots, env)


def _diff_findings(cwd, d, stage, task, diff_fn):
    """-> (FAIL note, skip notes). The job diff is fetched once here and read by the empty-test check. The skip notes are deduplicated."""
    diff = diff_fn(stage, task, d, CITE_DIFF_MAX_CHARS)
    empty, empty_note = _empty_test_findings(cwd, d, diff)
    if empty:
        return empty, []
    return "", [empty_note] if empty_note else []


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True)
    ap.add_argument("--task", required=True)
    ap.add_argument("--dir", default=".")
    ap.add_argument("--report", default="", help="the dev report file: its path:line cites go through the cite check")
    ap.add_argument("--repair-env", action="store_true", help="rerun the worktree_setup commands in the job worktree instead of the Test lines")
    a = ap.parse_args(argv)
    if a.repair_env:  # an environment repair: the step that asked for it runs its test again next
        try:
            worktree.repair_env(os.path.abspath(a.dir), a.stage, a.task)
        except RuntimeError as ex:
            print(f"repair failed: {ex}")
            return 0  # the rerun of the red step shows the state; a second env red goes to the lead
        print("repair done: worktree_setup reran")
        return 0
    v, note = run(a.stage, a.task, os.path.abspath(a.dir), report=a.report)
    print(f"VERDICT: {v}\n{note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
