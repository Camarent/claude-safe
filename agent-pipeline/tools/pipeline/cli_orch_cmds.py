"""Retry green-checks of `orch.py retry`: before any reset, decide whether a BLOCKED or --verify step is already green (its Test lines and gates in its worktree), then prepare the retry. Moved out of cli_orch.py unchanged; cli_orch imports the names it uses back. This module never imports cli_orch."""

import os
import re
import subprocess
import sys

from . import gitx, retry_note, verify_retry, worktree_base, worktree_marks, worktree_merge
from .cli_orch_retry import apply_addendum, apply_task_edit, from_review_guard, plan_gap_report, unmerged_prereqs
from .cli_retry import WHY_MAX, next_retry_id, refresh_job, refuse_dirty
from .configuration import (
    BATCH_KEY_PREFIX,
    BLOCKED,
    EV_REPORT,
    FIX_GATE_KEY_STEP_PREFIX,
    MANUAL_RETRY_KEY,
    MERGE_KEY_STEP_PREFIX,
    NOT_GREEN_SKIP_NOTES,
    RETRY_NOTE_DIR,
    RETRY_NOTE_MAX,
    RETRY_QUEUED_LINE,
    RETRY_QUEUED_SEP,
    WORK_DIR,
    project,
    test_env,
)
from .configuration.exam_batches import EXAM_LOOKS_KEY
from .plan_files import may_end_without_commit
from .steps_verify import blocked_for_checks
from .util import append_event, jprint, paths, read_jsonl, read_text, work_path, write_text


def _first_line(text: str) -> str:
    """-> the first non-blank line of TEXT, stripped; '' when TEXT is blank."""
    return next((line.strip() for line in text.splitlines() if line.strip()), "")


def _test_lines_red(sink: dict[str, str], v: str, note: str, cwd: str | None, step: str) -> bool:
    """-> True when the Test lines are not green; the red why (and log, for a refused or red Test line) go in SINK."""
    # a cached pass of the same tree (CACHED_GREEN_NOTE) still counts green; only the NOT_GREEN_SKIP_NOTES do not
    # only a DONE note is a skip: a red Test line output may quote a skip note, and its why must name the failed command
    skip = next((n for n in NOT_GREEN_SKIP_NOTES if n in note), "") if v == "DONE" else ""  # the skip note itself: it may follow the green Test lines
    if v == "DONE" and cwd and not skip:
        return False
    sink["why"] = skip or _first_line(note) or f"no job worktree for {step}"
    if v != "DONE" and cwd:  # a refused or red Test line: its note holds the command and its output
        sink["log"] = note
    return True


def _gates_red(sink: dict[str, str], results: list) -> bool:
    """-> True when a gate of RESULTS exited non-zero; the first red gate goes in SINK as why, every red one as log."""
    red_gates = [r for r in results if r[1]]
    if not red_gates:
        return False
    sink["why"] = f"gate `{red_gates[0][0]}` exited {red_gates[0][1]}"
    sink["log"] = "\n\n".join(f"$ {c}\nexit {rc}\n{text}" for c, rc, _, text in red_gates)
    return True


def _checks_green(a, red: dict[str, str] | None = None):
    """-> (note, gate command count) when the task's Test lines and gates are green, else None. RED (optional) gets "why" and "log"."""
    import testrun  # lazy: imports wt, which imports this package
    from audit import final_check

    sink = {} if red is None else red
    v, note = testrun.run(a.stage, a.step, os.path.abspath(a.dir))
    cwd = testrun.workdir(a.dir, a.stage, a.step)
    if _test_lines_red(sink, v, note, cwd, a.step):
        return None
    cfg = project(a.dir)
    cmds = final_check.commands(cfg)
    results = final_check.run_all(cmds, cwd, {**os.environ, **test_env(cfg, a.dir)}, groups=final_check.gate_groups(cfg), workspace=a.dir) if cmds else []
    if _gates_red(sink, results):
        return None
    return note, len(cmds)


def _job_has_commits(a):
    """True when the task's job branch holds commits its base branch lacks (a blocked dev with nothing committed has nothing to call done)."""
    info = worktree_base.live_job(a.dir, a.stage, a.step)
    if not info:
        return False
    r = gitx.try_out(info["root"], "rev-list", "--count", f"{info['base']}..{info['branch']}")
    return bool(r) and str(r).strip().isdigit() and int(str(r).strip()) > 0


def _has_result(a) -> bool:
    """True when the task's job holds a result to check: commits, or none where the task may end without one and its job worktree is there."""
    return _job_has_commits(a) or (may_end_without_commit(a.dir, a.stage, a.step) and worktree_base.live_job(a.dir, a.stage, a.step) is not None)


def _blocked_dev_is_green(a, log):
    """retry of a task whose last dev report is BLOCKED: run its Test lines and the gates in its worktree. -> True when both are green and `done` is recorded (no model call)."""
    evs = read_jsonl(log)
    reps = [e for e in evs if e.get("task") == a.step and e["ev"] == EV_REPORT and e.get("role") == "dev"]
    if not reps or reps[-1]["verdict"] != BLOCKED or not os.path.isfile(os.path.join(a.dir, WORK_DIR, a.stage, f"{a.step}.md")):
        return False
    if not blocked_for_checks(reps[-1]) or not _has_result(a):
        return False
    ok = _checks_green(a)
    if not ok:
        return False
    note, n = ok
    rid = next_retry_id(evs)
    f = work_path(paths(a)[0], f"report-{rid}.md", create=True)
    write_text(f, f"VERDICT: DONE\nretry check, no model call: {note}; {n} gate command(s) green.\n")
    append_event(
        log, {"ev": "report", "id": rid, "task": a.step, "role": "dev", "verdict": "DONE", "reason": "retry check green", "why": note[:WHY_MAX], "file": f}
    )
    jprint({"recorded": "done", "step": a.step, "log": log, "why": "Test lines and gates green: no model call"})
    return True


def reset_fix_chain(log, a) -> list[str]:
    """retry of merge-b{k}: its fix-gate devs and re-merges start fresh too, so the next red merge is not judged by the old g1/g2 reports. Retry of an examiner
    session: each entry it held is examined again. -> the ids reset ([] for any other step)."""
    if looks := next((list(e[EXAM_LOOKS_KEY]) for e in reversed(read_jsonl(log)) if e.get("task") == a.step and e.get(EXAM_LOOKS_KEY)), []):
        for look in looks:
            append_event(log, {"ev": "retry", "task": look, "note": a.note, MANUAL_RETRY_KEY: True})
        return looks
    m = re.fullmatch(rf"{MERGE_KEY_STEP_PREFIX}({BATCH_KEY_PREFIX}\d+)", a.step)
    if not m:
        return []
    key = m.group(1)
    ladder = [
        f"{FIX_GATE_KEY_STEP_PREFIX}{key}",
        f"{FIX_GATE_KEY_STEP_PREFIX}{key}-2",
        f"{MERGE_KEY_STEP_PREFIX}{key}-g1",
        f"{MERGE_KEY_STEP_PREFIX}{key}-g2",
    ]
    for sid in ladder:
        append_event(log, {"ev": "retry", "task": sid, "note": f"retry of {a.step}", MANUAL_RETRY_KEY: True})
    return ladder


def announce_queued(a, fix_chain: list[str]) -> None:
    """retry: one stderr line naming the dispatches the reset queues: the retried step, unless its job branch is already merged into the stage with no commit left to replay (the refresh then marks it merged and no dev runs), then the fix-chain steps. Advisory: an error counts as not merged, so the step is named. Prints nothing when none queues."""
    try:
        merged = worktree_marks.is_merged(a.dir, a.stage, a.step) and not worktree_merge.empty_job(a.dir, a.stage, a.step, by_commits=True)
    except (RuntimeError, OSError, subprocess.SubprocessError):
        merged = False
    queued = ([] if merged else [a.step]) + fix_chain
    if queued:
        print(RETRY_QUEUED_LINE.format(step=a.step, ids=RETRY_QUEUED_SEP.join(queued)), file=sys.stderr)


def _note_file_text(a) -> str:
    """retry --note-file: -> the text of the file under the stage notes folder; sets a.note to a short line that names the file (the dev reads the file). Exits when the file is missing or lies outside the folder."""
    if a.note:
        sys.exit("orch: retry refused: give either --note or --note-file, not both")
    folder = RETRY_NOTE_DIR.format(stage=a.stage)
    notes = os.path.realpath(os.path.join(a.dir, folder))
    f = os.path.realpath(os.path.join(a.dir, a.note_file))
    if os.path.commonpath([notes, f]) != notes or not os.path.isfile(f):
        sys.exit(f"orch: retry --note-file refused: {a.note_file} is not a file under {folder}")
    a.note = f"read the retry note in {os.path.relpath(f, a.dir)}"
    return read_text(f)


def _lint_retry_note(a, log) -> None:
    """retry --note / --note-file: refuse a note that names no path[:line] (a note file counts with its text); print a warning for a retry that repeats a PLAN GAP the task file did not close. Runs before any write."""
    body = a.note  # the text the path lint reads: the note, or the file text (never the pointer line)
    if getattr(a, "note_file", ""):
        body = _note_file_text(a)  # sets a.note to the pointer line
    elif len(a.note) > RETRY_NOTE_MAX:
        sys.exit(f"note too long: {len(a.note)} chars, the limit is {RETRY_NOTE_MAX}; {retry_note.note_rules(RETRY_NOTE_DIR.format(stage=a.stage))}")
    path = os.path.join(a.dir, WORK_DIR, a.stage, f"{a.step}.md")
    has_task = os.path.isfile(path)
    task_text = read_text(path) if has_task else ""
    refusal = retry_note.refusal(body, task_text, path if has_task else "")
    if refusal:
        sys.exit(refusal)
    msgs = retry_note.lint(body, task_text, path if has_task else "", plan_gap_report(a, log))
    for m in msgs:
        print(m, file=sys.stderr)


def _checks_for_verify(a, red: dict[str, str] | None = None):
    """retry --verify: the checks run only on a job that holds a result (_has_result); none -> nothing to verify, and RED (when given) says so."""
    if not _has_result(a):
        if red is not None:
            red["why"] = "no job commit on the task's job branch"
        return None
    return _checks_green(a, red)


def _verify_or_green(a, log):
    """retry: --verify checks the existing job commit and returns True (no dev, no reset, no refresh). Otherwise True when a BLOCKED task is green already."""
    if getattr(a, "verify", False):
        verify_retry.verify_step(a, log, _checks_for_verify)
        return True
    return not getattr(a, "from_step", "") and _blocked_dev_is_green(a, log)


def retry_prepare(a, log) -> tuple[bool, list]:
    """retry checks before any write -> (done: step was verified or green, no event needed; unmerged prereq warnings)."""
    refuse_dirty(a)  # first: a refused retry writes nothing, not even the task-file edit or addendum
    from_review_guard(a, log)
    if getattr(a, "note", "") or getattr(a, "note_file", ""):  # a refused note changes nothing: lint before any write
        _lint_retry_note(a, log)
    apply_task_edit(a)  # --field/--value: the task-file line edit, before any check or reset
    if getattr(a, "addendum", ""):  # before any other write: a refused script step changes nothing
        apply_addendum(a)
    if _verify_or_green(a, log):
        return True, []
    warn = unmerged_prereqs(a, read_jsonl(log))  # before the retry writes anything
    refresh_job(a, log)
    return False, warn
