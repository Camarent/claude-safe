"""The architect step that turns a failed check or audit into fix tasks: the fix plan of a stage."""

import os
import shlex
from collections.abc import Iterable

from .audit_format import prior_report, stage_work_branch
from .audit_intake import open_rows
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
    repo_path,
    tool_cmd,
)
from .configuration.entry_flow import FILE_FINDINGS_STEP
from .configuration.event_causes import EVENT_ASKED_KEY, EVENT_FINDINGS_ONLY_KEY
from .configuration.status_marks import STATUS_KEYS_TEXT
from .configuration.verdicts import NOT_CHECKED
from .entry import name_of_stage
from .feature_entries import entry_of_step
from .fix_cover import DROPPED_KEYS, cover_clause, drops_of
from .fix_round import failed_checks
from .fix_scope import entries_clause
from .open_findings import earlier_clause
from .phase_context import brief_digest
from .plan_rows import ROW_FORM
from .red_checks import check_rows, checks_clause
from .steps_phase import step
from .util import read_text

STRONG_WHY = "route: the start check refused {n} plans -> opus; "
FIX_CITE_NOTE = (
    " Tasks and docs that move code cite it by symbol, never by file:line: a line cite goes stale when the code moves (a stale line cite failed pr-ready)."
)


def _of_round(rnd: int) -> str:
    """-> the suffix of the audit steps whose reports asked for fix round RND: none for the first, `-2` for the second."""
    return "" if rnd == 1 else f"-{rnd}"


def audits_ask(a, evs: list[dict], audits: list[str], rnd: int, ci_rows: Iterable[dict] = ()) -> tuple[str, list[dict]]:
    """-> (why the fix plan of round RND runs and what it must answer, the open findings of AUDITS it is asked for, with the red CI checks CI_ROWS)."""
    reports = ", ".join(f".work/{a.stage}/audits/{k}{_of_round(rnd)}.md" for k in audits)
    asked = [*(row for k in audits for row in open_rows(a, evs, k + _of_round(rnd))), *ci_rows]
    return f"the audits found blocker / should-fix items in {reports}." + cover_clause(asked), asked


def earlier_ask(a, evs: list[dict], audit: str, suffix: str) -> tuple[str, list[dict]]:
    """-> (the brief text on the findings audit AUDIT + SUFFIX must settle, those findings): what the audit before a fix round left open (for an examiner also
    what the last run of this second look left open), for a first pass what an earlier run of it left open (the Opus rerun after an ESCALATE, a retry)."""
    report = f".work/{a.stage}/audits/{prior_report(audit, suffix) if suffix else audit + '.md'}"
    if not suffix:
        asked = open_rows(a, evs, audit, (CLEAN, FIXES, ESCALATE))
        return earlier_clause(asked, {}, report), asked
    rnd = int(suffix[1:]) - 1  # the fix round before this re-audit: 1 for `-2`
    asked = open_rows(a, evs, audit + _of_round(rnd))
    if entry_of_step(audit):  # a second look that runs again: what its last run found beside them is open too
        again = open_rows(a, evs, audit + suffix, (CLEAN, FIXES, NOT_CHECKED))
        asked = [*{row["id"]: row for row in [*asked, *again]}.values()]
    return earlier_clause(asked, drops_of(evs, f"fix-plan-{rnd}", asked), report), asked


def check_fix_step(a, cfg, sid: str, failed: list[tuple[str, str]], what: str, why: str) -> dict:
    """The fix plan SID for the red checks of the FAILED steps, (step id, report path) pairs: it is asked for those checks and nothing else. WHAT says what
    is red."""
    asked = check_rows([(step_id, os.path.join(a.dir, path)) for step_id, path in failed])
    context = checks_clause(a.dir, a.stage, repo_path(a.dir), getattr(a, "orch_events", None) or [], stage_work_branch(a, cfg))
    retry = f"{tool_cmd('orch.py')} retry {name_of_stage(a.stage)} --step {STALE_RETRY_STEP}"
    return fix_step(a, sid, [path for _, path in failed], what + cover_clause(asked), why, asked, context + STALE_REPORT_NOTE.format(retry=retry))


def audit_fix_step(a, sid: str, reports: list[str], ask: tuple[str, list[dict]], why: str) -> dict:
    """The fix plan SID for the findings of audits; ASK: what audits_ask gives. An audit of an older head has run again before its plan (stale_rerun)."""
    req = read_text(os.path.join(a.dir, WORK_DIR, a.stage, REQUEST_FILE))
    context = read_text(os.path.join(a.dir, WORK_DIR, a.stage, PLAN_CONTEXT_FILE))
    digest = f" Digest of the request and the plan context (1 KB): {brief_digest(req, context)}" if req else ""
    return fix_step(a, sid, reports, ask[0], why, ask[1], entries_clause(a.dir, a.stage) + digest)


def fix_step(a, sid, reports, what, why, asked: list[dict], context: str) -> dict:
    """Architect step that turns a failed check into fix tasks: appended to TASKS.md with a `Depends:` line per task file,
    then run by the normal dispatch (dev -> reviewer -> merger).
    ASKED: the findings this plan answers by id (open_findings rows), which WHAT lists; CONTEXT: what else its brief says about the stage.
    A round whose plan the start check refused FIX_PLAN_CHEAP_TRIES times runs on Opus."""
    stage = a.stage
    failed = failed_checks(getattr(a, "orch_events", None) or [], sid)
    strong = failed >= FIX_PLAN_CHEAP_TRIES
    fix = step(
        sid,
        "architect",
        MODEL_OPUS if strong else None,
        f"Stage {stage}: {what} Reports: {', '.join(reports)}. Split what is wrong into fix tasks exactly as you plan a stage: append the entries "
        f"to the `## Tasks` section of .work/{stage}/{TASKS_FILE} as rows of the form `{ROW_FORM}` (task numbers after the last existing one, "
        f"the driver chooses models, every task starts on Haiku), write the task-N.md files, and give each fix task file a "
        f"`Depends:` line naming the task ids it needs (`Depends: none` when it is independent). Do not touch existing rows. "
        f"Every fix task file gets the header line `Audit-fix: yes` (the arch audit then never counts it as the stage's e2e task). "
        f"If the report shows the tool or environment failed (browser did not start, server unreachable, toolchain missing) "
        f"and not a defect in the change, plan nothing and reply BLOCKED."
        + context
        + FIX_CITE_NOTE
        + BASH_NOTE
        + leads_for(a, sid, "\n\n".join(read_text(os.path.join(a.dir, r)) for r in reports))
        + tail(a, "{rid}", allowed(DONE, BLOCKED), "a 3-line summary naming the new tasks", STATUS_KEYS_TEXT + DROPPED_KEYS, own_scripts=True),
        {DONE},
        None,
        (STRONG_WHY.format(n=failed) if strong else "") + why,
    )
    return {**fix, EVENT_ASKED_KEY: asked, EVENT_FINDINGS_ONLY_KEY: True}


def file_step(a, bad, suffix="") -> dict:
    """The script step that files the findings the audits BAD leave open in pass SUFFIX to the backlog: the stage goes on without a fix round for them."""
    ids = ",".join(k + suffix for k, _ in bad)
    cmd = f"{tool_cmd('ops_steps.py')} {FILE_FINDINGS_STEP} --dir {shlex.quote(os.path.abspath(a.dir))} --stage {a.stage} --ids {ids}"
    return step(FILE_FINDINGS_STEP + suffix, "script", None, cmd, {DONE}, None, f"{ids}: findings that open no fix round go to the backlog")
