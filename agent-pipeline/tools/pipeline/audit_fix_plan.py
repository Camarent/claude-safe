"""The architect step that turns a failed check or audit into fix tasks: the fix plan of a stage."""

import os

from .audit_format import prior_report
from .audit_intake import fix_nits_clause, open_rows
from .briefs import leads_for
from .briefs_text import BASH_NOTE, tail
from .configuration import (
    BLOCKED,
    CLEAN,
    DONE,
    ESCALATE,
    FIX_PLAN_CHEAP_TRIES,
    FIXES,
    MODEL_OPUS,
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
from .fix_cover import DROPPED_KEYS, cover_clause, drops_of
from .fix_round import failed_checks
from .fix_scope import entries_clause
from .open_findings import earlier_clause
from .phase_context import brief_digest
from .plan_rows import ROW_FORM
from .steps_phase import step
from .util import read_text

STRONG_WHY = "route: the start check refused {n} plans -> opus; "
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


def earlier_ask(a, evs: list[dict], audit: str, suffix: str) -> tuple[str, list[dict]]:
    """-> (the brief text on the findings audit AUDIT + SUFFIX must settle, those findings): what the audit before a fix round left open, for a first pass what
    an earlier run of it left open (the Opus rerun after an ESCALATE, a retry)."""
    report = f".work/{a.stage}/audits/{prior_report(audit, suffix) if suffix else audit + '.md'}"
    if not suffix:
        asked = open_rows(a, evs, audit, (CLEAN, FIXES, ESCALATE))
        return earlier_clause(asked, {}, report), asked
    rnd = int(suffix[1:]) - 1  # the fix round before this re-audit: 1 for `-2`
    asked = open_rows(a, evs, audit + _of_round(rnd))
    return earlier_clause(asked, drops_of(evs, f"fix-plan-{rnd}", asked), report), asked


def fix_step(a, tasks, sid, reports, what, key, why, asked: list[dict] | None = None) -> dict:
    """Architect step that turns a failed check into fix tasks: appended to TASKS.md with a `Depends:` line per task file,
    then run by the normal dispatch (dev -> reviewer -> merger).
    ASKED: the findings of the audits this plan answers by id (open_findings rows), which WHAT lists; None for a plan that answers no audit.
    A round whose plan the start check refused FIX_PLAN_CHEAP_TRIES times runs on Opus.
    An audit of an older head has run again before its plan (stale_rerun), so only the other plans are told what to do with an old report."""
    stage = a.stage
    stage_dir = os.path.join(a.dir, WORK_DIR, stage)
    failed = failed_checks(getattr(a, "orch_events", None) or [], sid)
    strong = failed >= FIX_PLAN_CHEAP_TRIES
    req = read_text(os.path.join(stage_dir, REQUEST_FILE))
    digest = f" Digest of the request and the plan context (1 KB): {brief_digest(req, read_text(os.path.join(stage_dir, PLAN_CONTEXT_FILE)))}" if req else ""
    fix = step(
        sid,
        "architect",
        MODEL_OPUS if strong else None,
        f"Stage {stage}: {what} Reports: {', '.join(reports)}. Split what is wrong into fix tasks exactly as you plan a stage: append the entries "
        f"to the `## Tasks` section of .work/{stage}/{TASKS_FILE} as rows of the form `{ROW_FORM}` (task numbers after the last existing one, "
        f"the driver chooses models, every task starts on Haiku), write the task-N.md files, and give each fix task file a "
        f"`Depends:` line naming the task ids it needs (`Depends: none` when it is independent). Do not touch existing rows. "
        f"Skip a nit that this brief does not name by its id. "
        f"Every fix task file gets the header line `Audit-fix: yes` (the arch audit then never counts it as the stage's e2e task). "
        f"If the report shows the tool or environment failed (browser did not start, server unreachable, toolchain missing) "
        f"and not a defect in the change, plan nothing and reply BLOCKED."
        + entries_clause(a.dir, stage)
        + digest
        + (STALE_REPORT_NOTE.format(retry=f"{tool_cmd('orch.py')} retry {name_of_stage(stage)} --step {STALE_RETRY_STEP}") if asked is None else "")
        + FIX_CITE_NOTE
        + BASH_NOTE
        + leads_for(a, key, "\n\n".join(read_text(os.path.join(a.dir, r)) for r in reports))
        + tail(a, "{rid}", allowed(DONE, BLOCKED), "a 3-line summary naming the new tasks", STATUS_KEYS_TEXT + (DROPPED_KEYS if asked else "")),
        {DONE},
        None,
        (STRONG_WHY.format(n=failed) if strong else "") + why,
    )
    return fix if asked is None else {**fix, EVENT_ASKED_KEY: asked}
