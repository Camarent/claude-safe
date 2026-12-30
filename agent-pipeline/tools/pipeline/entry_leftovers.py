"""Findings an audit or an examiner made outside the entries of its feature: read from the report and filed to the backlog, so they never enter a fix round."""

import logging
import os
from collections.abc import Iterable

from .backlog_file import BacklogError, BacklogStore, fit_text
from .configuration import BACKLOG_PROBLEM_MAX
from .configuration.entry_flow import OFF_ENTRY_BACKLOG_DONE, OFF_ENTRY_BACKLOG_KIND, OFF_ENTRY_HEADING
from .util import read_text, work_path

logger = logging.getLogger(__name__)

BULLET = "- "


def off_entry_lines(report: str) -> list[str]:
    """-> the finding lines under the off-entry heading of audit REPORT, without their bullet; a `none` line is no finding."""
    found, inside = [], False
    for line in report.splitlines():
        text = line.strip()
        if text.startswith("## "):
            inside = text == OFF_ENTRY_HEADING
        elif inside and text.startswith(BULLET) and (item := text.removeprefix(BULLET).strip()) and not item.lower().startswith("none"):
            found.append(item)
    return found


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
