"""The design decision of a plan: the strong model answers the open design questions in a short record (`plan-notes.md`), the planner's own model then writes
every task and does every plan fix from that record. One decision session per plan run."""

import os
from collections.abc import Callable

from .briefs_text import report_ask
from .configuration import FEATURE_HANDOFF_FILE, PLAN_FILE, PLAN_NOTES_FILE, TASKS_FILE, VIBE_PATH_RULE
from .configuration.plan_tool import (
    DECISION_ASK,
    DECISION_DRAFT,
    DECISION_FACTS,
    DECISION_HEAD,
    DECISION_MAX_LINES,
    DECISION_NO_FACTS,
    DECISION_REASON,
    DECISION_WRITE,
    DECISION_WRITE_DRAFT,
    DECISION_WRITE_FACTS,
)
from .plan_files import feature_dir
from .util import read_text, write_text


def _has_draft(folder: str) -> bool:
    return any(os.path.exists(os.path.join(folder, name)) for name in (PLAN_FILE, TASKS_FILE))


def prompt(a, goal: str, extra: str, verdicts, report: str, reason: str = "") -> str:
    """-> the brief of the decision session for the request GOAL. EXTRA: the sentences that name the packs, left out when a handoff holds the
    facts: this session reads for its questions, not for the whole request. VERDICTS and REPORT: its report words and file; REASON: the report of the
    planner that escalated, "" when none ran."""
    folder = feature_dir(a)
    handoff = os.path.exists(os.path.join(folder, FEATURE_HANDOFF_FILE)) and bool(reason)
    facts = DECISION_FACTS.format(feature=a.feature, handoff=FEATURE_HANDOFF_FILE) if handoff else ""
    facts += DECISION_REASON.format(reason=reason) if reason else DECISION_NO_FACTS
    facts += DECISION_DRAFT if _has_draft(folder) else ""
    ask = DECISION_ASK.format(facts=facts, path=f".work/{a.feature}/{PLAN_NOTES_FILE}", lines=DECISION_MAX_LINES)
    return (
        f"Project dir: {os.path.abspath(a.dir)}; plan folder: .work/{a.feature}.\n{ask}{VIBE_PATH_RULE}\n{'' if handoff else extra}\n"
        f"{report_ask('your report', '|'.join(verdicts), report)}\nREQUEST:\n{goal}"
    )


def settle(a, run: Callable[[], str], report: str) -> str:
    """Have RUN, the decision session, write its record. Of a session that left none its report REPORT is the record. -> its verdict."""
    path = os.path.join(feature_dir(a), PLAN_NOTES_FILE)
    before = read_text(path)
    verdict = run()
    if read_text(path) == before and (said := read_text(report).strip()):
        write_text(path, f"{before.rstrip()}\n\n{DECISION_HEAD}{said}\n".lstrip())
    return verdict


def write_note(a) -> str:
    """-> the sentence that sends the planner to the record, "" when there is none."""
    folder = feature_dir(a)
    if not read_text(os.path.join(folder, PLAN_NOTES_FILE)).strip():
        return ""
    facts = DECISION_WRITE_FACTS.format(feature=a.feature, handoff=FEATURE_HANDOFF_FILE) if os.path.exists(os.path.join(folder, FEATURE_HANDOFF_FILE)) else ""
    return DECISION_WRITE.format(feature=a.feature, file=PLAN_NOTES_FILE, facts=facts, draft=DECISION_WRITE_DRAFT if _has_draft(folder) else "")
