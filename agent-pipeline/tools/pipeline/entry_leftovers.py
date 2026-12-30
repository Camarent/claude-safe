"""Findings an audit or an examiner made outside the entries of its feature: read from the report and filed to the backlog, so they never enter a fix round."""

import logging
import os
import re
from collections.abc import Iterable

from .audit_batch import covers_security
from .backlog_file import BacklogError, BacklogStore, fit_text
from .configuration import BACKLOG_PROBLEM_MAX, project
from .configuration.entry_flow import OFF_ENTRY_BACKLOG_DONE, OFF_ENTRY_BACKLOG_KIND, OFF_ENTRY_HEADING, OFF_ENTRY_SECURITY_KEY
from .steps_fields import audit_report_name
from .util import read_text, work_path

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


def security_findings(root: str, stage_dir: str, d: dict, body: str, evs: list[dict]) -> list[str]:
    """-> the critical and high findings outside the entries that the audit dispatch D, which covers security, reported in its reply BODY or in its report file.
    EVS: the stage log. [] when the project turned the block off."""
    if not covers_security(d["role"], evs) or not project(root).get(OFF_ENTRY_SECURITY_KEY):
        return []
    name = audit_report_name(d.get("task"))
    texts = [body, read_text(work_path(stage_dir, name))] if name else [body]
    return list(dict.fromkeys(line.removeprefix(BULLET).strip() for text in texts for line in _section(text) if _blocks(line)))


def off_entry_lines(report: str) -> list[str]:
    """-> the finding lines under the off-entry heading of audit REPORT, without their bullet; a `none` line is no finding."""
    return [item for line in _section(report) if line.startswith(BULLET) and (item := line.removeprefix(BULLET).strip())]


def audit_leftovers(stage_dir: str, report_name: str, body: str) -> list[str]:
    """-> the off-entry findings of one audit: those of its reply BODY and of the report file it wrote, each once."""
    return list(dict.fromkeys([*off_entry_lines(body), *off_entry_lines(read_text(work_path(stage_dir, report_name)))]))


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
