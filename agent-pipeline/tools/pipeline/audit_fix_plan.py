"""The architect step that turns a failed check or audit into fix tasks: the fix plan of a stage."""

import os

from .audit_intake import fix_nits_clause, open_rows
from .briefs import leads_for, read_head
from .briefs_text import BASH_NOTE, tail
from .configuration import (
    BLOCKED,
    DONE,
    PLAN_CONTEXT_FILE,
    REQUEST_FILE,
    STALE_REPORT_NOTE,
    STALE_RETRY_STEP,
    TASKS_FILE,
    WORK_DIR,
    allowed,
    tool_cmd,
)
from .configuration.event_causes import EVENT_ASKED_KEY
from .configuration.status_marks import STATUS_KEYS_TEXT
from .entry import name_of_stage
from .fix_class import class_clause, entries_clause
from .fix_cover import DROPPED_KEYS, cover_clause, drops_of
from .open_findings import WHOLE_REPORT, earlier_clause
from .phase_context import brief_digest
from .steps_phase import step
from .util import read_text

FIX_CITE_NOTE = (
    " Tasks and docs that move code cite it by symbol, never by file:line: a line cite goes stale when the code moves (a stale line cite failed pr-ready)."
)


def _of_round(rnd: int) -> str:
    """-> the suffix of the audit steps whose reports asked for fix round RND: none for the first, `-2` for the second."""
    return "" if rnd == 1 else f"-{rnd}"


def audits_ask(a, evs: list[dict], audits: list[str], rnd: int) -> tuple[str, list[dict]]:
    """-> (why the fix plan of round RND runs and what it must answer, the open findings of AUDITS it is asked for)."""
    reports = ", ".join(f".work/{a.stage}/audits/{k}{_of_round(rnd)}.md" for k in audits)
    asked = [row for k in audits for row in open_rows(a, evs, k + _of_round(rnd))]
    notes = fix_nits_clause(a.dir, a.stage, audits) if rnd == 1 else ""
    return f"the audits found blocker / should-fix items in {reports}." + cover_clause(asked) + notes, asked


def reaudit_ask(a, evs: list[dict], audit: str, rnd: int) -> tuple[str, list[dict]]:
    """-> (the brief text on the findings the re-audit after fix round RND answers by id, those findings). A report without a list has none to answer."""
    asked = [row for row in open_rows(a, evs, audit + _of_round(rnd)) if row["id"] != WHOLE_REPORT]
    return earlier_clause(asked, drops_of(evs, f"fix-plan-{rnd}", asked)), asked


def fix_step(a, tasks, sid, reports, what, key, why, asked: list[dict] | None = None) -> dict:
    """Architect step that turns a failed check into fix tasks: appended to TASKS.md with a `Depends:` line per task file,
    then run by the normal dispatch (dev -> reviewer -> merger).
    ASKED: the findings of the audits this plan answers by id (open_findings rows), which WHAT lists; None for a plan that answers no audit."""
    stage = a.stage
    stage_dir = os.path.join(a.dir, WORK_DIR, stage)
    req = read_text(os.path.join(stage_dir, REQUEST_FILE))
    digest = f" Digest of the request and the plan context (1 KB): {brief_digest(req, read_text(os.path.join(stage_dir, PLAN_CONTEXT_FILE)))}" if req else ""
    fix = step(
        sid,
        "architect",
        None,
        f"Stage {stage}: {what} Reports: {', '.join(reports)}. Split what is wrong into fix tasks exactly as you plan a stage: append the entries "
        f"to the `## Tasks` section of .work/{stage}/{TASKS_FILE} in the format it already uses (task numbers after the last existing one, "
        f"the driver chooses models, every task starts on Haiku), write the task-N.md files, and give each fix task file a "
        f"`Depends:` line naming the task ids it needs (`Depends: none` when it is independent). Do not touch existing rows. "
        f"Skip a nit that this brief does not name by its id. "
        f"Every fix task file gets the header line `Audit-fix: yes` (the arch audit then never counts it as the stage's e2e task). "
        f"If the report shows the tool or environment failed (browser did not start, server unreachable, toolchain missing) "
        f"and not a defect in the change, plan nothing and reply BLOCKED."
        + class_clause(a.dir)
        + entries_clause(a.dir, stage)
        + digest
        + STALE_REPORT_NOTE.format(retry=f"{tool_cmd('orch.py')} retry {name_of_stage(stage)} --step {STALE_RETRY_STEP}")
        + FIX_CITE_NOTE
        + BASH_NOTE
        + leads_for(a, key, " ".join(read_head(a, os.path.basename(r), 500) for r in reports))
        + tail(a, "{rid}", allowed(DONE, BLOCKED), "a 3-line summary naming the new tasks", STATUS_KEYS_TEXT + (DROPPED_KEYS if asked else "")),
        {DONE},
        None,
        why,
    )
    return fix if asked is None else {**fix, EVENT_ASKED_KEY: asked}
