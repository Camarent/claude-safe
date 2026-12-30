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
from localmodel.prereview import job_diff
from pipeline import (
    dev_gate_audit,
    gate_artifacts,
    gate_paths,
    gate_record,
    gate_secrets,
    gate_slots,
    gate_source_guards,
    gate_workers,
    gitx,
    lang_failures,
    linkguard,
    maincheck,
    slow_suite,
    worktree_base,
    worktree_setup,
)
from pipeline.changed_select import (
    affected_file,
    argv_selectors,
    changed_test_files,
    is_selected,
    line_runners,
    not_run_note,
    red_verdict,
    runs_of,
    shell_argv,
    split,
    split_by_runner,
)
from pipeline.configuration import (
    ADD_REPO_CMD,
    AFFECTED_RUN_MAX,
    AFFECTED_TEST_CMD_KEY,
    BLOCKED,
    CHAIN_AND,
    CHAIN_SPLIT_RE,
    CITE_DIFF_MAX_CHARS,
    DONE,
    FAIL,
    GATE_ARTIFACT_LINE,
    GATE_HEAVY_KEY,
    GATE_HEAVY_SLOTS_DEFAULT,
    GATE_HEAVY_SLOTS_KEY,
    GATE_SLOTS_DEFAULT,
    GATE_SLOTS_KEY,
    GATE_TEST_WORKERS_MIN,
    GATE_TIMEOUT_S,
    NO_TEST_NOTE,
    TEST_ENV_KEY,
    TEST_LINE_SLOW_NOTE,
    TEST_LINE_WARN_SHARE,
    WORK_DIR,
    project,
    repo_dir,
    tool_cmd,
    work_branch,
)
from pipeline.configuration import (
    JOB_CHECK_TAIL_LINES as TAIL_LINES,
)
from pipeline.configuration.pr_gates import CACHED_GREEN_NOTE
from pipeline.empty_tests import empty_test_findings
from pipeline.lang_tests import fill
from pipeline.plan_check_task import LEAD_MARK, is_lead_verified
from pipeline.plan_files import task_affected_tests, task_type_of
from pipeline.plan_testcmd import bare_part
from pipeline.util import command_timeout

TIMEOUT_S = GATE_TIMEOUT_S
CLOCK = time.monotonic
SCAN_NOTE_PREFIXES = ("secret scan error:", "gitleaks exit ")  # gate_secrets.scan_diff reports its own failures as lines of these forms: notes, never findings
# a `Heavy: yes` line in the task brief: its gate runs take a heavy slot first (_slots_of)
HEAVY_YES_RE = re.compile(r"^[ \t]*Heavy[ \t]*:[ \t]*yes\b", re.I | re.M)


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
    info = worktree_base.live_job(d, stage, task)
    if info:
        return info["root"]
    cfg = project(d)
    if cfg.get("worktrees") and not _webtest(d, stage, task):
        return None
    return repo_dir(d, cfg)


def _webtest(d, stage, task):
    """True for a `Type: webtest` task: the web-tester made no change, so its Test lines (a check of the report file) run on the stage branch checkout."""
    return task_type_of(d, stage, task) == "webtest"


def outside_writes(d, stage, task):
    """-> "" or the FAIL note for a dev that wrote to the main checkout (maincheck.check: named, never deleted) or through a link to a nested repo its task does not list (linkguard.check: tracked changes are reverted, a patch is kept)."""
    if not worktree_base.live_job(d, stage, task):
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
                p = runner(shlex.split(c), cwd=cwd, capture_output=True, text=True, errors="replace", timeout=command_timeout(TIMEOUT_S))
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
    cmds = gate_source_guards.guard_cmds(project(d), cwd, job_base(cwd, d, stage))
    return next((red for cmd in cmds if (red := _run_line(cwd, cmd, runner, slots))), None)


def _changed_tests(cwd, d, stage, parts, runner, slots):
    """-> (red verdict or None, notes). Runs the changed or new test files of the job diff that no Test line PARTS selects: each file with the Test line
    runner whose named test file has the same runner class (test_class), the rest with the project's affected_test_cmd. A name filter of the Test line is
    dropped: it would leave the tests of another file out. A file no runner covers is a note only ('left to the phase gate'), never a new failure."""
    runnable, skipped, unknown = changed_test_files(cwd, job_base(cwd, d, stage))
    selectors = [s for part in parts for s in argv_selectors(split(part))]
    notes = [f"{len(skipped)} changed test file(s) not run, the runner cannot discover them: {' '.join(skipped)}"] if skipped else []
    if unknown:
        notes.append(f"NOT CHECKED: {len(unknown)} changed file(s) in a test folder that no known test file name fits: {' '.join(unknown)}")
    runners = line_runners(parts, cwd)
    groups, rest = split_by_runner([n for n in runnable if not is_selected(n, selectors)], runners)
    reds, run_notes, left = _run_by_class(cwd, groups, runners, runner, slots)
    notes.extend(run_notes)
    if left or rest:
        rest_reds, rest_notes = _run_rest(cwd, d, [*rest, *left], runner, slots)
        reds.extend(rest_reds)
        notes.extend(rest_notes)
    return (reds[0] if reds else None), notes


def _run_by_class(cwd, groups, runners, runner, slots):
    """-> (red verdicts, notes, files not run): the runs per runner class of GROUPS, with the Test line runner of that class from RUNNERS."""
    reds: list[tuple[str, str]] = []
    notes: list[str] = []
    left: list[str] = []
    for cls, files in groups.items():
        runs, unnamed = runs_of(runners[cls], files, cwd)
        left.extend(unnamed)
        reds.extend(red for argv in runs if (red := _run_line(cwd, shlex.join(argv), runner, slots, notes)))
        ran = [n if runners[cls].by_path else os.path.basename(n) for n in files if n not in unnamed]
        if ran:
            notes.append(f"{len(ran)} changed test file(s) run with the Test line runner: {' '.join(ran)}")
    return reds, notes, left


def _run_rest(cwd, d, rest, runner, slots):
    """-> (red verdicts, notes) for the REST files no Test line runner covers: the project's affected_test_cmd runs them, or they are left to the phase gate."""
    template = project(d).get(AFFECTED_TEST_CMD_KEY)
    cmds, left = ([], rest) if not template or shell_argv(split(template)) else fill(template, rest, cwd)
    notes: list[str] = []
    reds = [red for c in cmds if (red := _run_line(cwd, c, runner, slots, notes))]
    ran = [n for n in rest if n not in left]
    if ran:
        notes.append(f"{len(ran)} changed test file(s) run with the affected_test_cmd: {' '.join(ran)}")
    if left:
        notes.append(f"{len(left)} changed test file(s) not run, left to the phase gate: {' '.join(left)}")
    return reds, notes


def _gate(cwd, d, stage, scan):
    """-> (finding lines, note lines) of the secret and path gates. A scanner that cannot run is a note: it never blocks the run."""
    try:
        lines = scan(cwd, d, stage)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return [], [f"gate scan could not run: {e}"]
    notes = [x for x in lines if x.startswith(SCAN_NOTE_PREFIXES)]
    return [x for x in lines if not x.startswith(SCAN_NOTE_PREFIXES)], notes


def _affected_cmds(text, d, cwd="."):
    """-> (commands, note): the project's `affected_test_cmd` for the first AFFECTED_RUN_MAX runnable files of the task's `Affected tests:` line (see
    affected_file; lang_tests.fill), and a note when entries are left out: over the cap, or not a test file the command can run. No runnable file at all
    gives no command and the not-run note."""
    template = project(d).get(AFFECTED_TEST_CMD_KEY)
    items = [f.strip() for f in task_affected_tests(text).split(",") if f.strip()]
    if not template or not items:
        return [], ""
    if shell_argv(split(template)):
        return [], not_run_note(len(items))
    files = [f for f in (affected_file(cwd, i) for i in items) if f]
    cmds, left = fill(template, files[:AFFECTED_RUN_MAX], cwd)
    rest, unfit = len(files) - AFFECTED_RUN_MAX, len(items) - len(files) + len(left)
    notes = [f"{rest} Affected test file(s) over the cap of {AFFECTED_RUN_MAX} not run here; the final test runs them"] if rest > 0 else []
    return cmds, "; ".join([*notes, *([not_run_note(unfit)] if unfit else [])])


def slots_of(text, cfg) -> gate_slots.Slots:
    """-> the slots the gate runs of one step take, with one new wait budget for all of them: call it once per step. A task is heavy when its brief has a `Heavy: yes` line or the `gate_heavy` key is true; a heavy run takes one of the `gate_heavy_slots` heavy slots first, None when not heavy."""
    heavy = bool(HEAVY_YES_RE.search(text)) or bool(cfg.get(GATE_HEAVY_KEY))
    slots = cfg.get(GATE_SLOTS_KEY)  # None: not set by the project, so the default is cut to the CPUs; a project count is kept
    normal = gate_slots.fit_cpus(GATE_SLOTS_DEFAULT, os.cpu_count()) if slots is None else slots
    return gate_slots.Slots(normal, cfg.get(GATE_HEAVY_SLOTS_KEY, GATE_HEAVY_SLOTS_DEFAULT) if heavy else None)


def _run_line(cwd, c, runner, slots, notes=None):
    """-> (BLOCKED or FAIL, note) when the Test line C could not run or exited non-zero, else None. A green one that took nearly GATE_TIMEOUT_S adds a warning to the list NOTES. The command runs inside one of the `slots` gate slots (from slots_of), waiting on their shared budget, so parallel drivers share the cap."""
    workers = gate_workers.raised(os.environ, GATE_TEST_WORKERS_MIN)  # the slot caps the parallel runs, so a tiny step share is lifted
    extra = {"env": {**os.environ, **workers}} if workers else {}
    try:
        with gate_slots.held(slots.normal, heavy_n=slots.heavy, budget=slots.wait):
            started = CLOCK()  # in the slot: the wait for one is not the line's own time
            p = runner(shlex.split(c), cwd=cwd, capture_output=True, text=True, errors="replace", timeout=command_timeout(TIMEOUT_S), **extra)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        return BLOCKED, f"`{c}` could not run: {e}"
    seconds = CLOCK() - started
    if p.returncode == 0 and notes is not None and seconds >= TEST_LINE_WARN_SHARE * GATE_TIMEOUT_S:
        notes.append(TEST_LINE_SLOW_NOTE.format(c=c, seconds=seconds, limit=GATE_TIMEOUT_S))
    if p.returncode != 0:
        return red_verdict(cwd, c, p)
    output = (p.stdout or "") + (p.stderr or "")
    nothing = lang_failures.picked_nothing(shlex.split(c), output)
    if notes is not None and not nothing and lang_failures.ran_no_test(output):
        notes.append(f"NOT CHECKED: `{c}` exited 0, but it held no test")
    return (FAIL, f"`{c}` exited 0, but {nothing}") if nothing else None


def _extra_checks(cwd, d, stage, text, lines, runner, slots):
    """-> (red verdict or None, notes): the Affected tests line, the guard tests and the changed test files of the job diff. The first red one returns at once with no notes."""
    affected, affected_note = _affected_cmds(text, d, cwd)
    for cmd in affected:
        red = _run_line(cwd, cmd, runner, slots)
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
    env, started = kw.pop("env", None) or slow_suite.child_env(), time.monotonic()  # this runner writes the slow-pass row itself
    with subprocess.Popen(argv, stdout=pipe, stderr=pipe, start_new_session=True, env=env, **kw) as proc:
        try:
            out, err = proc.communicate(timeout=timeout)
        finally:
            _kill_group(proc.pid)
    if proc.returncode == 0:
        slow_suite.note_step_pass(kw.get("cwd") or os.getcwd(), time.monotonic() - started)
    return subprocess.CompletedProcess(argv, proc.returncode, out, err)


def _red_with_artifacts(red, cwd, d, stage, task, started, cfg):
    """-> RED (verdict, note) plus the last line GATE_ARTIFACT_LINE (the absolute artifact folder) when the red run kept files from the job worktree CWD; a run that kept nothing adds nothing. A copy error never changes the verdict."""
    verdict, note = red
    folder = gate_artifacts.collect(cwd, d, stage, task, started, cfg)
    return verdict, (note + "\n" + GATE_ARTIFACT_LINE.format(folder) if folder else note)


def run(stage, task, d, runner=_run_group, scan=gate_findings, diff_fn=job_diff):
    """-> (verdict word, note). `runner`, `scan` and `diff_fn` are injectable for tests. A Test line already green on the identical tree is skipped, noted with its run id. A finding of the secret or path gate is FAIL before any Test line runs. Green Test lines then run the empty-test check (`_diff_findings`)."""
    try:
        text = Path(d, WORK_DIR, stage, f"{task}.md").read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return BLOCKED, f"task brief unreadable, Test lines not run: {e}"
    refused = _refusal(d, stage, task, text)
    if refused:
        return refused
    cwd = workdir(d, stage, task)
    if cwd is None:
        return BLOCKED, "no job worktree for this task: the Test lines would run on the main checkout, so they were not run"
    return _run_lines(cwd, d, stage, task, text, runner, scan, diff_fn)


def _refusal(d, stage, task, text):
    """-> (verdict, note) that ends the task before any Test line runs, or None when the Test lines may run:
    outside writes, a no-commit mark, no Test line at all, or a bare command."""
    cmds, leads = test_lines(text), lead_lines(text)
    outside = outside_writes(d, stage, task)
    if outside:
        return outside_verdict(outside)
    try:
        no_commit = maincheck.no_commit(d, stage, task, text)
    except RuntimeError as e:
        return BLOCKED, str(e)
    if no_commit:
        return FAIL, no_commit
    if not cmds and not leads:
        return DONE, NO_TEST_NOTE
    bare = _bare_refusals(cmds)
    if bare:
        return FAIL, "\n".join(bare)
    return None


def _run_lines(cwd, d, stage, task, text, runner, scan, diff_fn):
    """-> (verdict, note) for the Test lines of TASK run in the job worktree CWD: the secret and path gate first,
    then the Test lines, the extra checks and the lead lines, then the empty-test check."""
    cmds, leads = test_lines(text), lead_lines(text)
    cfg = project(d)
    slots = slots_of(text, cfg)
    findings, gate_notes = _gate(cwd, d, stage, scan)
    if findings:
        return FAIL, "\n".join(["secret or path gate: findings in the task diff", *findings])
    tree = _tree(cwd)  # taken once, before any line runs: each line is keyed on the tree the dev left
    started = time.time()  # the gate artifacts are the files the Test lines write in the job worktree from here on
    red, skipped = _run_cmds(cwd, cmds, tree, runner, slots, cfg.get(TEST_ENV_KEY) or {})
    extra_notes = []
    if not red:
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
    """-> (red verdict or None, skip and slow-line notes). Each Test line part runs unless it already passed on the same `tree` under the test_env setting ENV; the first red part returns at once."""
    skipped = []
    for c in (part for line in cmds for part in and_parts(line)):
        hit = _passed(cwd, c, tree, env) if tree else None
        if hit:
            skipped.append(CACHED_GREEN_NOTE.format(c=c, how=gate_record.skip_note(cwd, hit)))
            continue
        red = _run_line(cwd, c, runner, slots, skipped)
        if red:
            return red, skipped
    return None, skipped


def run_merged_lines(cwd, cmds, runner, slots, env):
    """-> (red verdict or None, skip notes): the Test lines CMDS of several merged tasks, run once on the merged tree CWD. Same slots, test_env ENV and identical-tree skip as a task's own run; RUNNER None runs them for real."""
    return _run_cmds(cwd, cmds, _tree(cwd), runner or _run_group, slots, env)


def _diff_findings(cwd, d, stage, task, diff_fn):
    """-> (FAIL note, skip notes). The job diff is fetched once here and read by the empty-test check. The skip notes are deduplicated."""
    diff = diff_fn(stage, task, d, CITE_DIFF_MAX_CHARS)
    empty, empty_note = empty_test_findings(cwd, d, diff)
    if empty:
        return empty, []
    return "", [empty_note] if empty_note else []


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True)
    ap.add_argument("--task", required=True)
    ap.add_argument("--dir", default=".")
    ap.add_argument("--repair-env", action="store_true", help="rerun the worktree_setup commands in the job worktree instead of the Test lines")
    a = ap.parse_args(argv)
    if a.repair_env:  # an environment repair: the step that asked for it runs its test again next
        try:
            worktree_setup.repair_env(os.path.abspath(a.dir), a.stage, a.task)
        except RuntimeError as ex:
            print(f"repair failed: {ex}")
            return 0  # the rerun of the red step shows the state; a second env red goes to the lead
        print("repair done: worktree_setup reran")
        return 0
    v, note = run(a.stage, a.task, os.path.abspath(a.dir))
    print(f"VERDICT: {v}\n{note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
