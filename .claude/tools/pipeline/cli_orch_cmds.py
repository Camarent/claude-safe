"""Retry green-checks of `orch.py retry`: before any reset, decide whether a BLOCKED or --verify step is already green (its Test lines and gates in its worktree), then prepare the retry. Moved out of cli_orch.py unchanged; cli_orch imports the names it uses back. This module never imports cli_orch."""

import os
import re
import sys

from . import gitx, retry_note, verify_retry, worktree
from .cli_orch_retry import _apply_addendum, _plan_gap_report, _unmerged_prereqs
from .cli_retry import WHY_MAX, _next_retry_id, _refresh_job
from .configuration import BLOCKED, EV_REPORT, RETRY_NOTE_MAX, WORK_DIR, project, test_env
from .steps_verify import blocked_for_checks
from .util import append_event, jprint, paths, read_jsonl, read_text, work_path, write_text


def _checks_green(a):
    """-> (note, gate command count) when the task's Test lines and the gates are green in its worktree, else None."""
    import testrun  # lazy: imports wt, which imports this package
    from audit import final_check

    v, note = testrun.run(a.stage, a.step, os.path.abspath(a.dir))
    cwd = testrun.workdir(a.dir, a.stage, a.step)
    if v != "DONE" or "skipped" in note or not cwd:
        return None
    cfg = project(a.dir)
    cmds = final_check.commands(cfg, cwd)
    results = final_check.run_all(cmds, cwd, {**os.environ, **test_env(cfg, a.dir)}, groups=final_check.gate_groups(cfg, cwd)) if cmds else []
    return None if any(r[1] for r in results) else (note, len(cmds))


def _job_has_commits(a):
    """True when the task's job branch holds commits its base branch lacks (a blocked dev with nothing committed has nothing to call done)."""
    info = worktree.live_job(a.dir, a.stage, a.step)
    if not info:
        return False
    r = gitx.try_out(info["root"], "rev-list", "--count", f"{info['base']}..{info['branch']}")
    return bool(r) and str(r).strip().isdigit() and int(str(r).strip()) > 0


def _blocked_dev_is_green(a, log):
    """retry of a task whose last dev report is BLOCKED: run its Test lines and the gates in its worktree. -> True when both are green and `done` is recorded (no model call)."""
    evs = read_jsonl(log)
    reps = [e for e in evs if e.get("task") == a.step and e["ev"] == EV_REPORT and e.get("role") == "dev"]
    if not reps or reps[-1]["verdict"] != BLOCKED or not os.path.isfile(os.path.join(a.dir, WORK_DIR, a.stage, f"{a.step}.md")):
        return False
    if not blocked_for_checks(reps[-1]) or not _job_has_commits(a):
        return False
    ok = _checks_green(a)
    if not ok:
        return False
    note, n = ok
    rid = _next_retry_id(evs)
    f = work_path(paths(a)[0], f"report-{rid}.md", create=True)
    write_text(f, f"VERDICT: DONE\nretry check, no model call: {note}; {n} gate command(s) green.\n")
    append_event(
        log, {"ev": "report", "id": rid, "task": a.step, "role": "dev", "verdict": "DONE", "reason": "retry check green", "why": note[:WHY_MAX], "file": f}
    )
    jprint({"recorded": "done", "step": a.step, "log": log, "why": "Test lines and gates green: no model call"})
    return True


def _reset_fix_chain(log, a):
    """retry of merge-w{N}: its fix-gate devs and re-merges start fresh too, so the next red merge is not judged by the old g1/g2 reports."""
    m = re.fullmatch(r"merge-w(\d+)(-late\d*|-p\d+)?", a.step)  # also a late or partial merge: the same ladder under its suffix
    if not m:
        return
    n, tag = m.group(1), m.group(2) or ""
    ladder = [f"fix-gate-w{n}{tag}", f"fix-gate-w{n}{tag}-2", f"merge-w{n}{tag}-g1", f"merge-w{n}{tag}-g2"]
    if tag:  # a late or partial batch is finished once ANY step of its ladder is DONE, so the merger fix and the re-merge must restart too
        ladder += [f"merge-fix-w{n}{tag}", f"merge-w{n}{tag}-2"]
    for sid in ladder:
        append_event(log, {"ev": "retry", "task": sid, "note": f"retry of {a.step}"})


def _lint_retry_note(a, log) -> None:
    """retry --note: refuse a note that names no path[:line] or a path outside the task's Predicted paths or forbidden by its Done/Test lines; print a warning for a retry that repeats a PLAN GAP the task file did not close. Runs before any write."""
    if len(a.note) > RETRY_NOTE_MAX:
        sys.exit(f"note too long: {len(a.note)} chars, the limit is {RETRY_NOTE_MAX}; put the long value in a file and name the file in the note")
    path = os.path.join(a.dir, WORK_DIR, a.stage, f"{a.step}.md")
    has_task = os.path.isfile(path)
    task_text = read_text(path) if has_task else ""
    refusal = retry_note.refusal(a.note, task_text, path if has_task else "")
    if refusal:
        sys.exit(refusal)
    msgs = retry_note.lint(a.note, task_text, path if has_task else "", _plan_gap_report(a, log))
    for m in msgs:
        print(m, file=sys.stderr)


def _checks_for_verify(a):
    """retry --verify: the checks run only on a job that holds commits; no commits -> nothing to verify."""
    return _checks_green(a) if _job_has_commits(a) else None


def _verify_or_green(a, log):
    """retry: --verify checks the existing job commit and returns True (no dev, no reset, no refresh). Otherwise True when a BLOCKED task is green already."""
    if getattr(a, "verify", False):
        verify_retry.verify_step(a, log, _checks_for_verify)
        return True
    return not getattr(a, "from_step", "") and _blocked_dev_is_green(a, log)


def _retry_prepare(a, log) -> tuple[bool, list]:
    """retry checks before any write -> (done: step was verified or green, no event needed; unmerged prereq warnings)."""
    if getattr(a, "note", ""):  # a refused note changes nothing: lint before any write
        _lint_retry_note(a, log)
    if getattr(a, "addendum", ""):  # before any other write: a refused script step changes nothing
        _apply_addendum(a)
    if _verify_or_green(a, log):
        return True, []
    warn = _unmerged_prereqs(a, read_jsonl(log))  # before the retry writes anything
    _refresh_job(a, log)
    return False, warn
