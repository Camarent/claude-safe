"""Helpers of `orch.py retry` and `orch.py skip`: addendum, skip guards, unmerged prerequisite warning. Imported by cli_orch."""

import datetime
import os
import re
import sys

from . import worktree_base, worktree_marks, worktree_merge
from .briefs import last_report_file
from .configuration import (
    ADDENDUM_HEADING,
    ADDENDUM_TIME_FORMAT,
    AGENT_RETRY_KEY,
    DEV,
    DONE,
    ENV_AGENT_SESSION,
    ESCALATE,
    EV_REPORT,
    MANUAL_RETRY_KEY,
    RETRY_FROM_FLAG,
    WORK_DIR,
    tool_cmd,
)
from .configuration.status_marks import MARK_PLAN_GAP
from .report_marks import marks
from .slow_suite import REASON
from .steps_history import history, role_reports, sonnet_dev_dispatched
from .util import read_jsonl, read_text


def retry_marks(environ) -> dict:
    """-> the marks of a `retry` event written by a person or an agent session (ENV_AGENT_SESSION in ENVIRON): an agent's own retry carries
    AGENT_RETRY_KEY, so it never resets the fixer run cap (fixer_hook.retry_times)."""
    return {MANUAL_RETRY_KEY: True, **({AGENT_RETRY_KEY: True} if environ.get(ENV_AGENT_SESSION) else {})}


def _write_addendum(a):
    """retry --addendum: append one dated block to the step's task file (same path briefs.prompt_for names). A step without one (script steps) is refused."""
    path = os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage, f"{a.step}.md")
    if not os.path.isfile(path):
        sys.exit(f"orch: retry --addendum refused: {a.step} has no task file {path} (script steps take --note only)")
    when = datetime.datetime.now(datetime.UTC).strftime(ADDENDUM_TIME_FORMAT)
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"\n{ADDENDUM_HEADING.format(when=when)}\n\n{a.addendum.strip()}\n")


def skip_guard(a):
    """skip: a skipped task never reaches the work branch: refuse while its job holds work the work branch lacks."""

    why = worktree_merge.skip_blocker(a.dir, a.stage, a.step)
    if why:
        sys.exit(
            f"orch: skip {a.step} refused: its job branch has work the stage branch lacks ({why}). "
            f"Run `{tool_cmd('wt.py')} merge --stage {a.stage} --task {a.step} --dir {a.dir}` first to keep it, or `{tool_cmd('wt.py')} remove --force --stage {a.stage} --task {a.step} --dir {a.dir}` to discard it, then skip again."
        )


def from_review_guard(a, log) -> None:
    """retry --from review reruns the reviewer on a finished dev result. Refuse it, before any write, when the last dev report is an ESCALATE that no
    dev try is left for (a Sonnet dev ran, or it is the second one): the driver would keep that report and raise the same ask again."""
    if not getattr(a, "from_step", ""):
        return
    mine = history(read_jsonl(log), a.step)
    last = next((e for e in reversed(mine) if e["ev"] == EV_REPORT and e.get("role") == DEV), None)
    if last is None or last["verdict"] != ESCALATE or not (sonnet_dev_dispatched(mine) or role_reports(mine, DEV, ESCALATE) > 1):
        return
    cmd = f"{tool_cmd('orch.py')} retry --stage {a.stage} --step {a.step} --dir {a.dir}"
    sys.exit(
        f"orch: retry {RETRY_FROM_FLAG} {a.from_step} refused: the last dev report of {a.step} is {ESCALATE} ({last.get('file', '')}), so there is no finished "
        f"dev result to review and the same ask would come back. When the job commit holds the finished work, run `{cmd} --verify` (green checks record it as "
        f"{DONE}, then the reviewer runs); otherwise fix the cause and run `{cmd}` for a new dev run"
    )


def _timed_out_unverified(log, step) -> bool:
    """skip: True when the step's newest report file says REASON (its acceptance run hit the time limit)."""
    f = last_report_file(read_jsonl(log), step)
    return bool(f) and REASON in read_text(f)


def skip_timeout_guard(a, log) -> bool:
    """skip: a timed-out step is skipped only with a note saying who verified it and how. -> True when the step timed out."""
    timed_out = _timed_out_unverified(log, a.step)
    if timed_out and not a.note:
        sys.exit(f'orch: skip {a.step} refused: it timed out, not verified; pass --note "who verified it, how"')
    return timed_out


def plan_gap_report(a, log) -> str:
    """-> the file of the step's newest dev report when that report's marks hold a PLAN GAP, else ''. The marks come from the report event."""
    evs = read_jsonl(log) if os.path.isfile(log) else []
    devs = [e for e in evs if e.get("role") == "dev"]
    report = last_report_file(devs, a.step)
    event = next((e for e in reversed(devs) if e.get("file") == report), None)
    return report if report and event and marks(event)[MARK_PLAN_GAP] else ""


def apply_task_edit(a):
    """retry --field/--value: edit the step's task file through cs-plan's edit-task (cli_plan.cmd_edit_task), before any check or reset. A mismatched pair, an unknown field or an unknown task exits non-zero and changes nothing."""
    if not getattr(a, "field", None):
        if getattr(a, "value", None):
            sys.exit("orch: retry --value refused: a --value needs its --field (the field it sets); nothing changed")
        return
    from . import cli_plan  # lazy: the plan modules are not needed by every retry
    from .plan_files import PlanError

    m = re.fullmatch(r"task-(\d+)", a.step)
    if not m:
        sys.exit(f"orch: retry --field refused: {a.step} is no task file (only task-N steps take --field/--value)")
    try:
        cli_plan.edit_task_fields(a.stage, a.dir, int(m.group(1)), a.field, a.value)
    except PlanError as e:
        sys.exit(f"orch: retry --field refused: {e}")


def apply_addendum(a):
    """retry --addendum: write the block to the task file, then fold the addendum into the note the dev reads first."""
    _write_addendum(a)
    a.note = "\n".join(x for x in (a.note, a.addendum) if x)


def unmerged_prereqs(a, evs):
    """retry: the other tasks the step's task file or note names (`task-N`) that are DONE (a dev DONE report) with a job branch the stage branch does not hold yet. A retry starts from the stage branch, so it would lack them. Advisory: any error gives []. -> [task ids]."""
    text = _step_text(a)
    if text is None:
        return []
    named = sorted({f"task-{n}" for n in re.findall(r"\btask-(\d+)\b", text)} - {a.step}, key=lambda t: int(t[5:]))
    done = {e.get("task") for e in evs if e["ev"] == EV_REPORT and e.get("role") == "dev" and e.get("verdict") == DONE}
    try:
        return [t for t in named if t in done and worktree_base.live_job(a.dir, a.stage, t) and not worktree_marks.is_merged(a.dir, a.stage, t)]
    except (RuntimeError, OSError):
        return []


def _step_text(a):
    """-> the task file of the step plus its note, or None when the task file is missing or unreadable."""
    path = os.path.join(a.dir, WORK_DIR, a.stage, f"{a.step}.md")
    if not os.path.isfile(path):
        return None
    try:
        return read_text(path) + "\n" + (getattr(a, "note", "") or "")
    except (OSError, ValueError):
        return None


def prereq_warning(a, ids):
    """The text of the retry warning for done-but-unmerged prerequisite tasks IDS."""
    return (
        f"{a.step} names {', '.join(ids)}, whose finished work is not merged into the stage branch yet: the retry would start from a base without it. "
        f"The driver merges a done task of an earlier wave before the next wave starts; merge now with `{tool_cmd('wt.py')} merge --stage {a.stage} --task <task> --dir {a.dir}` "
        f"or add the prerequisite to the task's `Depends:` line so it is held until merged."
    )
