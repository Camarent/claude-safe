"""Audit and examiner findings that open no fix round: those outside the entries of the feature, and the risky ones of a pass without a wrong one. They are
filed to the backlog, and a later audit of the feature is told which."""

import logging
import os
import re
from collections.abc import Iterable

from .audit_batch import covers_security
from .backlog_file import BacklogError, BacklogStore, fit_text
from .configuration import AUDITS_DIR, BACKLOG_PROBLEM_MAX, WORK_DIR
from .configuration.entry_flow import OFF_ENTRY_BACKLOG_DONE, OFF_ENTRY_BACKLOG_KIND, OFF_ENTRY_HEADING

logger = logging.getLogger(__name__)

BULLET = "- "


_NONE_RE = re.compile(r"(?:- *)?none\b", re.I)  # `- none in docs`: no finding
_HARD_RE = re.compile(r"\b(critical|high|blocker|FAIL)\b", re.I)
_SOFT_RE = re.compile(r"\b(medium|low|nit|info|should[- ]fix)\b", re.I)
_SOFT_START_RE = re.compile(r"\W*(medium|low|nit|info)\b(?!\s*[-/]\s*(?:high|critical))", re.I)


def _section(report: str) -> list[str]:
    """-> the non-empty lines under the off-entry heading of audit REPORT, without its `none` lines."""
    found, inside = [], False
    for line in report.splitlines():
        text = line.strip()
        if text.startswith("## "):
            inside = text == OFF_ENTRY_HEADING
        elif inside and text and not _NONE_RE.match(text):
            found.append(text)
    return found


def _blocks(line: str) -> bool:
    """-> True for a LINE whose severity is critical or high, and for a finding that names no severity: what is not known to be small blocks."""
    if _SOFT_START_RE.match(line):
        return False
    return bool(_HARD_RE.search(line)) or (line.startswith(BULLET) and not _SOFT_RE.search(line))


def security_findings(d: dict, body: str, evs: list[dict]) -> list[str]:
    """-> the critical and high findings outside the entries that the audit dispatch D, which covers security, reported in BODY.
    EVS: the stage log."""
    if not covers_security(d["role"], evs):
        return []
    return list(dict.fromkeys(line.removeprefix(BULLET).strip() for line in _section(body) if _blocks(line)))


def off_entry_lines(report: str) -> list[str]:
    """-> the finding lines under the off-entry heading of audit REPORT, without their bullet, each once; a `none` line is no finding."""
    return list(dict.fromkeys(item for line in _section(report) if line.startswith(BULLET) and (item := line.removeprefix(BULLET).strip())))


def file_leftovers(store: BacklogStore, findings: Iterable[str], report: str) -> list[str]:
    """File each finding as one open backlog entry whose src is the path REPORT; the same finding again extends its entry. -> the filed problem texts.
    A store error is logged and the filing goes on: the finding stays in the report."""
    filed = []
    for text in findings:
        problem = fit_text(text, BACKLOG_PROBLEM_MAX)
        try:
            store.add_or_extend(OFF_ENTRY_BACKLOG_KIND, problem, OFF_ENTRY_BACKLOG_DONE.format(report=os.path.basename(report)), (report,))
        except (BacklogError, OSError) as err:
            logger.warning("off-entry finding of %s not filed: %s", report, err)
            continue
        filed.append(problem)
    return filed


def report_src(stage: str, name: str) -> str:
    """-> the src of a backlog entry for a finding of the kept audit report NAME (`audits/<step>.md`) of STAGE."""
    return os.path.join(WORK_DIR, stage, AUDITS_DIR, name)


def filed_clause(store: BacklogStore, stage: str) -> str:
    """-> the audit brief text with the findings that audits of STAGE filed to the backlog in `store`; "" when there is none or it cannot be read."""
    folder = report_src(stage, "")
    try:
        filed = [entry for entry in store.entries(include_blocked=True) if any(src.startswith(folder) for src in entry.src)]
    except (BacklogError, OSError) as err:
        logger.warning("stage %s: its filed findings are not named in the audit brief: %s", stage, err)
        return ""
    listed = "\n".join(f"- {entry.id}: {entry.problem}" for entry in filed)
    said = " These findings of this stage are in the backlog already; do not report one of them again, not under another id and not in other words:"
    return f"{said}\n{listed}\n" if listed else ""
