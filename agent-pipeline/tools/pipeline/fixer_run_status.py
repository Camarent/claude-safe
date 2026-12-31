"""The fix reports of a fixer run: the report path of an ask, its header, and the one status of the run."""

import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from pipeline.configuration import (
    FIX_COMMIT_CHECK_FAILED,
    FIX_FIXED,
    FIX_NEEDS_LEAD,
    FIX_NEEDS_OWNER,
    FIX_PARTIAL,
    FIX_REPORT_NAME,
    FIX_RUN_FAILED,
    FIXES_DIR,
)
from pipeline.fixer_report import FixHeader, note_partial, parse_header, report_files, uncommitted, uncommitted_note


def report_path(stage: str, ask_id: str) -> str:
    """The fix report of one open ask: the fix folder of the stage, one file per ask."""
    return os.path.join(stage, FIXES_DIR, FIX_REPORT_NAME.format(ask_id=ask_id))


def read_header(path: str) -> FixHeader | None:
    """The header of a fix report, or None when the file is missing, unreadable or has no valid header."""
    try:
        with open(path, encoding="utf-8") as fh:
            return parse_header(fh.read())
    except OSError:
        return None


def run_status(reports: Sequence[str], work_dir: str) -> str:
    """One status for a fixer run: failed when any report has no valid header, else needs-owner or needs-lead when one says so, else fixed or partial.

    A run whose reports are all fixed is partial when a file a report names is not committed in WORK_DIR (see _check_commits).
    """
    statuses: list[str] = []
    for path in reports:
        header = read_header(path)
        if header is None:
            return FIX_RUN_FAILED
        statuses.append(header.status)
    for word in (FIX_NEEDS_OWNER, FIX_NEEDS_LEAD):
        if word in statuses:
            return word
    if not all(s == FIX_FIXED for s in statuses):
        return FIX_PARTIAL
    return _check_commits(reports, work_dir)


def _check_commits(reports: Sequence[str], work_dir: str) -> str:
    """FIX_FIXED when every file the reports name is committed in WORK_DIR, else FIX_PARTIAL.

    Each report with an uncommitted file gets a note line appended, so the next fixer session sees it; one stderr line names the files.
    """
    missing: list[str] = []
    for path in reports:
        with open(path, encoding="utf-8") as fh:
            files = report_files(fh.read())
        try:
            gone = uncommitted(files, Path(work_dir)) if files else []
        except (subprocess.CalledProcessError, OSError) as err:
            sys.stderr.write(FIX_COMMIT_CHECK_FAILED.format(work_dir=work_dir, error=err) + "\n")
            for report in reports:
                note_partial(report)
            return FIX_PARTIAL
        if not gone:
            continue
        missing.extend(gone)
        note_partial(path, uncommitted_note(gone))
    if not missing:
        return FIX_FIXED
    sys.stderr.write(uncommitted_note(list(dict.fromkeys(missing))) + "\n")
    return FIX_PARTIAL
