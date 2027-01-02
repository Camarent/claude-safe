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
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__))]  # -I drops the script dir
from pipeline import (
    dev_gate_audit,
    file_commands,
    gate_artifacts,
    gate_hide,
    gate_paths,
    gate_record,
    gate_secrets,
    gate_slots,
    gate_workers,
    gitx,
    linkguard,
    maincheck,
    red_allowance,
    red_origin,
    slow_suite,
    worktree_base,
    worktree_merge,
    worktree_setup,
)
from pipeline.changed_select import (
    FILTERED,
    affected_entry,
    changed_test_files,
    not_run_note,
    red_verdict,
    split_named,
)
from pipeline.configuration import (
    ADD_REPO_CMD,
    AFFECTED_RUN_MAX,
    AFFECTED_TEST_CMD_KEY,
    BLOCKED,
    CHAIN_AND,
    CHAIN_SPLIT_RE,
    CHANGED_TESTS_MAX_KEY,
    CITE_DIFF_MAX_CHARS,
    DONE,
    FAIL,
    GATE_ARTIFACT_LINE,
    GATE_NOT_START_MARK,
    GATE_NOT_START_RC,
    GATE_TEST_WORKERS_MIN,
    GATE_TIMEOUT_S,
    NO_TEST_NOTE,
    SKIPPED,
    TEST_ENV_KEY,
    TEST_LINE_SLOW_NOTE,
    TEST_LINE_WARN_SHARE,
    UNRUN_FILE_NAME,
    WORK_DIR,
    project,
    repo_dir,
    tool_cmd,
    work_branch,
)
from pipeline.configuration import (
    CHECK_TAIL_LINES as TAIL_LINES,
)
from pipeline.configuration.exam_fixes import PROOF_LINE_MARK, PROOF_NOT_RUN_EXIT, PROOF_NOT_RUN_NOTE
from pipeline.configuration.pr_gates import CACHED_GREEN_NOTE
from pipeline.configuration.red_brief import RED_RECORD_FLAG
from pipeline.empty_tests import empty_test_findings
from pipeline.gate_slots import slots_of
from pipeline.plan_check_task import LEAD_MARK, is_lead_verified
from pipeline.plan_files import task_affected_tests, task_type_of
from pipeline.plan_testcmd import bare_part
from pipeline.tool_entry import exit_code
from pipeline.util import command_timeout, read_text

TIMEOUT_S = GATE_TIMEOUT_S
CLOCK = time.monotonic
SCAN_NOTE_PREFIXES = ("secret scan error:", "gitleaks exit ")  # gate_secrets.scan_diff reports its own failures as lines of these forms: notes, never findings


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
    return gate_secrets.scan_diff(cwd, base, strict=gitx.session_worked(cwd)) + gate_paths.path_dependent_tests(cwd, base)


class _FileRun(NamedTuple):
    """What the named-file runs of one step share: the runner, its gate slots, the tree hash before any run (None: no skip) and their skip notes."""

    runner: Callable
    slots: gate_slots.Slots
    tree: str | None
    notes: list[str]


def _run_files(cwd, cfg, files, run, limit=None):
    """-> (red verdict or None, {file not run: reason}). Runs the test files FILES, at most LIMIT of them, with the project's `affected_test_cmd`
    (file_commands.grouped); the first red command ends the run. A command already green on the identical tree is skipped, with a line in RUN.notes. One
    that ran nothing (file_commands.nothing_ran, a runner that is not installed) is not red: its files are listed."""
    value = cfg.get(AFFECTED_TEST_CMD_KEY)
    groups, left = file_commands.grouped(value, files, limit)
    for cmd, names in groups:
        line = file_commands.filled(cmd, names)
        hit = _passed(cwd, line, run.tree, cfg.get(TEST_ENV_KEY) or {}) if run.tree else None
        if hit:
            run.notes.append(CACHED_GREEN_NOTE.format(c=line, how=gate_record.skip_note(cwd, hit)))
        red = None if hit else _run_line(cwd, line, run.runner, run.slots, files=names)
        if red and red[0] == SKIPPED:
            left.update(dict.fromkeys(names, red[1]))
        elif red:
            return (red[0], file_commands.red_note(value, red[1])), left
        elif file_commands.FILES_SLOT not in cmd:
            left.update(dict.fromkeys(names, file_commands.NOT_NAMED))
    return None, left


def _gate(cwd, d, stage, scan):
    """-> (finding lines, note lines) of the secret and path gates. A scanner that cannot run is a note: it never blocks the run."""
    try:
        lines = scan(cwd, d, stage)
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        return [], [f"gate scan could not run: {e}"]
    notes = [x for x in lines if x.startswith(SCAN_NOTE_PREFIXES)]
    return [x for x in lines if not x.startswith(SCAN_NOTE_PREFIXES)], notes


def _scanned(cwd, d, stage, scan):
    """-> ((verdict, note) that ends the task or None, note lines) of _gate."""
    findings, notes = _gate(cwd, d, stage, scan)
    return gate_secrets.refusal(findings, notes, bool(notes) and gitx.session_worked(cwd)), notes


def _affected_files(text, cwd="."):
    """-> (files to run, {path: reason} of the entries that exist but do not run, note) of the task's `Affected tests:` line (see affected_entry); the
    note counts the entries that name nothing in the tree."""
    entries = [affected_entry(cwd, i) for i in task_affected_tests(text).split(",") if i.strip()]
    gone = sum(not path for path, _why in entries)
    files = list(dict.fromkeys(path for path, why in entries if path and not why))
    return files, {path: why for path, why in entries if why}, not_run_note(gone) if gone else ""


def _run_line(cwd, c, runner, slots, notes=None, files=None):
    """-> (BLOCKED or FAIL, note) when the Test line C could not run or exited non-zero, else None. A green one that took nearly GATE_TIMEOUT_S adds a warning to the list NOTES. FILES is set for a run of named files, not of a Test line: an exit that says nothing ran (file_commands.nothing_ran), or a runner that is not installed, gives (SKIPPED, reason). The command runs inside one of the `slots` gate slots (from slots_of), waiting on their shared budget, so parallel drivers share the cap."""
    workers = gate_workers.raised(os.environ, GATE_TEST_WORKERS_MIN)  # the slot caps the parallel runs, so a tiny step share is lifted
    extra = {"env": {**os.environ, **workers}} if workers else {}
    try:
        with gate_slots.held(slots.normal, heavy_n=slots.heavy, budget=slots.wait):
            started = CLOCK()  # in the slot: the wait for one is not the line's own time
            p = runner(shlex.split(c), cwd=cwd, capture_output=True, text=True, errors="replace", timeout=command_timeout(TIMEOUT_S), **extra)
    except (OSError, ValueError, subprocess.TimeoutExpired) as e:
        if files is not None and file_commands.missing_runner(c, e):
            return SKIPPED, file_commands.NO_RUNNER
        return BLOCKED, f"`{c}` could not run: {e}"
    if p.returncode == PROOF_NOT_RUN_EXIT and PROOF_LINE_MARK in c:
        if notes is not None:
            notes.append(PROOF_NOT_RUN_NOTE.format(c=c, out=p.stdout.strip()))
        return None
    if file_commands.nothing_ran(p.returncode, files or ()):
        return SKIPPED, file_commands.NOTHING_RAN
    seconds = CLOCK() - started
    if p.returncode == 0 and notes is not None and seconds >= TEST_LINE_WARN_SHARE * GATE_TIMEOUT_S:
        notes.append(TEST_LINE_SLOW_NOTE.format(c=c, seconds=seconds, limit=GATE_TIMEOUT_S))
    return red_verdict(cwd, c, p) if p.returncode != 0 else None


def brief_text(d, stage, task) -> str:
    """-> the task brief text ("" when there is none: no Heavy line, so the gate run is not heavy)."""
    return read_text(os.path.join(d, WORK_DIR, stage, f"{task}.md"))


def _extra_checks(cwd, d, stage, task, text, run):
    """-> (red verdict or None, notes): the files of the Affected tests line, then the changed or new test files of the job diff that no Test line runs in full (at most `changed_tests_max`); no file goes twice. The first red one returns at once with no notes. One note names every file that did not run; it also goes to the UNRUN_FILE_NAME file of the task, where the reviewer brief finds it on every way to the review."""
    cfg, base = project(d), job_base(cwd, d, stage)
    affected, not_run, note = _affected_files(text, cwd)
    changed, skipped = changed_test_files(cwd, base)
    parts = [p for line in [*test_lines(text), *lead_lines(text)] for p in and_parts(line)]
    changed, filtered = split_named(changed, parts)
    not_run.update(skipped)
    done: set[str] = set()
    for files, limit in ((affected, AFFECTED_RUN_MAX), (changed, cfg[CHANGED_TESTS_MAX_KEY])):
        todo = [f for f in files if f not in done]
        red, left = _run_files(cwd, cfg, todo, run, limit)
        if red:
            return red, []
        done.update(todo)
        not_run = {f: why for f, why in not_run.items() if f not in todo} | left
    line = file_commands.not_run_line({f: FILTERED.format(why=why) if f in filtered else why for f, why in not_run.items()})
    Path(d, WORK_DIR, stage, UNRUN_FILE_NAME.format(task=task)).write_text(line, encoding="utf-8")
    return None, [*run.notes, *(n for n in (note, line) if n)]


def _kill_group(pgid):
    """SIGKILL every process of group PGID; a group already gone is not an error."""
    with contextlib.suppress(ProcessLookupError):
        os.killpg(pgid, signal.SIGKILL)


def _run_group(argv, **kw):
    """subprocess.run stand-in (keywords cwd, capture_output, text, errors, timeout): the command sees no sign-in folder, its output is masked (gate_hide), and it leads its own process group. A timeout or any interruption kills the group, reaps and re-raises; a normal exit kills the group too, so a stray child dies."""
    pipe = subprocess.PIPE if kw.pop("capture_output", False) else None
    timeout = kw.pop("timeout", None)
    env, started = kw.pop("env", None) or slow_suite.child_env(), time.monotonic()  # this runner writes the slow-pass row itself
    with subprocess.Popen(gate_hide.words(argv, kw.get("cwd"), env), stdout=pipe, stderr=pipe, start_new_session=True, env=env, **kw) as proc:
        proc.args = argv  # the error of a timeout names the Test line
        try:
            out, err = proc.communicate(timeout=timeout)
        finally:
            _kill_group(proc.pid)
    if proc.returncode == 0:
        slow_suite.note_step_pass(kw.get("cwd") or os.getcwd(), time.monotonic() - started)
    return subprocess.CompletedProcess(argv, proc.returncode, gate_hide.masked(out), gate_hide.masked(err))


def _red_with_artifacts(red, cwd, d, stage, task, started, cfg):
    """-> RED (verdict, note) plus the last line GATE_ARTIFACT_LINE (the absolute artifact folder) when the red run kept files from the job worktree CWD; a run that kept nothing adds nothing. A copy error never changes the verdict."""
    verdict, note = red
    folder = gate_artifacts.collect(cwd, d, stage, task, started, cfg)
    return verdict, (note + "\n" + GATE_ARTIFACT_LINE.format(folder) if folder else note)


def run(stage, task, d, runner=_run_group, scan=gate_findings, diff_fn=worktree_merge.job_diff):
    """-> (verdict word, note). `runner`, `scan` and `diff_fn` are injectable for tests. A Test line already green on the identical tree is skipped, noted with its run id. A finding of the secret or path gate is FAIL before any Test line runs. Green Test lines then run the empty-test check (`_diff_findings`)."""
    try:
        text = Path(d, WORK_DIR, stage, f"{task}.md").read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return BLOCKED, f"task brief unreadable, Test lines not run: {e}"
    refused = _refusal(d, stage, task, text)
    if refused:
        return refused
    cwd = workdir(d, stage, task)
    if not test_lines(text) and not lead_lines(text):  # nothing to verify the task with; its changed tests still run or are listed
        if cwd and gitx.session_worked(cwd) and (refused := _scanned(cwd, d, stage, scan)[0]):
            return refused
        red, notes = _extra_checks(cwd, d, stage, task, text, _FileRun(runner, slots_of(text, project(d)), _tree(cwd), [])) if cwd else (None, [])
        return red or (DONE, "\n".join([NO_TEST_NOTE, *notes]))
    if cwd is None:
        return BLOCKED, "no job worktree for this task: the Test lines would run on the main checkout, so they were not run"
    return _run_lines(cwd, d, stage, task, text, runner, scan, diff_fn)


def _refusal(d, stage, task, text):
    """-> (verdict, note) that ends the task before any Test line runs, or None when the Test lines may run:
    outside writes, a no-commit mark, a file outside the allowance of a rework brief, or a bare command."""
    outside = outside_writes(d, stage, task)
    if outside:
        return outside_verdict(outside)
    try:
        no_commit = maincheck.no_commit(d, stage, task, text)
    except RuntimeError as e:
        return BLOCKED, str(e)
    if why := no_commit or red_allowance.unproved(d, stage, task):
        return FAIL, why
    bare = _bare_refusals(test_lines(text))
    if bare:
        return FAIL, "\n".join(bare)
    return None


def _run_lines(cwd, d, stage, task, text, runner, scan, diff_fn):
    """-> (verdict, note) for the Test lines of TASK run in the job worktree CWD: the secret and path gate first,
    then the Test lines, the extra checks and the lead lines, then the empty-test check."""
    cmds, leads = test_lines(text), lead_lines(text)
    cfg = project(d)
    slots = slots_of(text, cfg)
    refused, gate_notes = _scanned(cwd, d, stage, scan)
    if refused:
        return refused
    tree = _tree(cwd)  # taken once, before any line runs: each line is keyed on the tree the dev left
    started = time.time()  # the gate artifacts are the files the Test lines write in the job worktree from here on
    red, skipped = _run_cmds(cwd, cmds, tree, runner, slots, cfg.get(TEST_ENV_KEY) or {})
    extra_notes = []
    if not red:
        red, extra_notes = _extra_checks(cwd, d, stage, task, text, _FileRun(runner, slots, tree, []))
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


def run_every_merged_line(cwd, cmds, slots, env, runner=None):
    """-> ([(command, exit code, seconds, output)], skip notes) of the Test lines CMDS of all merged tasks, run in CWD as run_merged_lines does, but past a
    red one, so one report names them all; after a red part the rest of its own line does not run. A part two lines share runs once. The code is 0, 1 for
    a red part, or GATE_NOT_START_RC for one that could not run."""
    tree, results, notes = _tree(cwd), {}, []
    for part_list in map(and_parts, cmds):
        for c in part_list:
            if c not in results:
                started = CLOCK()
                red, skipped = _run_cmds(cwd, [c], tree, runner or _run_group, slots, env)
                notes += skipped
                rc, text = {None: 0, BLOCKED: GATE_NOT_START_RC}.get(red and red[0], 1), red[1] if red else ""
                results[c] = (c, rc, round(CLOCK() - started), f"{GATE_NOT_START_MARK}: {text}" if rc == GATE_NOT_START_RC else text)
            if results[c][1]:
                break
    return list(results.values()), notes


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
    ap.add_argument(RED_RECORD_FLAG, dest="origin", default="", help="file for the record of where a red began")
    a = ap.parse_args(argv)
    if a.repair_env:  # an environment repair: the step that asked for it runs its test again next
        try:
            worktree_setup.repair_env(os.path.abspath(a.dir), a.stage, a.task)
        except RuntimeError as ex:
            print(f"repair failed: {ex}")
            return 0  # the rerun of the red step shows the state; a second env red goes to the lead
        print("repair done: worktree_setup reran")
        return 0
    d = os.path.abspath(a.dir)
    v, note = run(a.stage, a.task, d)
    note = red_origin.with_origin(v, note, (d, a.stage, a.task), slots_of(brief_text(d, a.stage, a.task), project(d)), a.origin)
    print("\n".join(filter(None, (f"VERDICT: {v}\n{note}", gate_hide.note(a.dir)))))
    return 0


if __name__ == "__main__":
    sys.exit(exit_code("testrun", main, verdict=True))
