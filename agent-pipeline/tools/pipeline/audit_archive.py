"""Stage audit archive: the driver copies a finished sec or arch stage report into the audited repo's audit history and indexes it, so the auditor writes only the stage report."""

import logging
import os
from collections.abc import Callable
from datetime import datetime

from .audit_format import _header_sha
from .audit_phases import audit_report_name
from .configuration import (
    AUDIT_HISTORY_AGENTS,
    AUDIT_HISTORY_DATE,
    AUDIT_HISTORY_DIR,
    AUDIT_HISTORY_INDEX,
    AUDIT_HISTORY_NAME,
    AUDIT_HISTORY_SHA_LEN,
)
from .util import read_text, work_path, write_text

logger = logging.getLogger(__name__)


def archive_stage_report(agent, stage_dir, task, stage, verdict, audit_dir: Callable[[], str], when: datetime) -> str | None:
    """Copy the stage report of audit step TASK (AGENT's report in STAGE_DIR) into the audit history folder of the audited repo, found by AUDIT_DIR() only when needed, as `<UTC date>-<short sha>-<sec|arch>.md`, and index it (agent, stage, sha, verdict). WHEN is the UTC time of the archive.
    A second call for the same agent, stage and sha (the Opus escalation rerun) adds no index line: the indexed file and verdict take the newest report.
    -> the archived path; None when AGENT is not a stage auditor, the report has no header sha, or an OSError (logged and swallowed)."""
    kind = AUDIT_HISTORY_AGENTS.get(agent)
    name = audit_report_name(task)
    if not kind or not name:
        return None
    report = work_path(stage_dir, name)
    try:
        if not os.path.isfile(report):
            return None
        sha = _header_sha(report)
        if not sha:
            return None
        history = os.path.join(audit_dir(), AUDIT_HISTORY_DIR)
        index = os.path.join(history, AUDIT_HISTORY_INDEX)
        lines = read_text(index).splitlines(keepends=True)
        if lines and not lines[-1].endswith("\n"):  # an unterminated last line: end it, so the appended entry never glues onto it
            lines[-1] += "\n"
        hit = next((i for i, ln in enumerate(lines) if f" {agent} {stage} {sha} " in ln), None)
        if hit is None:
            day = when.strftime(AUDIT_HISTORY_DATE)
            file_name = AUDIT_HISTORY_NAME.format(date=day, sha=sha[:AUDIT_HISTORY_SHA_LEN], kind=kind)
            lines.append(f"- {day} {agent} {stage} {sha} {verdict or 'none'} {file_name}\n")
        else:  # the duplicate guard: the rerun keeps the indexed date and file name, and takes the newest verdict and report
            fields = lines[hit].split()
            file_name = fields[-1]
            lines[hit] = f"- {fields[1]} {agent} {stage} {sha} {verdict or 'none'} {file_name}\n"
        archived = os.path.join(history, file_name)
        write_text(archived, read_text(report))
        write_text(index, "".join(lines))
        return archived
    except OSError:
        logger.exception("stage audit archive of %s failed; swallowed", report)
        return None
