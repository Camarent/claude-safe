"""The report files around a session: each attempt starts without the report, and without the input file of `cs-report write`, that an earlier attempt
left. A report at the path when a session ends is then the work of that session."""

import os
from collections.abc import Iterable, Mapping
from pathlib import Path

from .configuration import ENV_REPORT_FILE, ENV_REPORT_FILES, earlier_report_path, report_input_path


def reports_env(reports: Iterable[str]) -> dict[str, str]:
    """-> the env_extra of a session that names its REPORTS itself (fixer, plan review), so that each attempt drops their input files."""
    return {ENV_REPORT_FILES: os.pathsep.join(os.path.abspath(path) for path in reports)}


def drop_inputs(env_extra: Mapping[str, str] | None) -> None:
    """Remove the input file of each report ENV_EXTRA names. Give the variables of this run only, never os.environ: a session that an agent
    starts inherits the report of that agent."""
    env = env_extra or {}
    for report in (env.get(ENV_REPORT_FILE, ""), *env.get(ENV_REPORT_FILES, "").split(os.pathsep)):
        if report:
            Path(report_input_path(report)).unlink(missing_ok=True)


def set_aside(report: str | None) -> None:
    """Move the REPORT file, when there is one, to its earlier_report_path."""
    if report and os.path.isfile(report):
        os.replace(report, earlier_report_path(report))


def start_clean(env_extra: Mapping[str, str] | None, done_file: str | None = None) -> None:
    """Before an attempt: drop the input files (drop_inputs) and set the one report that the attempt has to write aside (ENV_REPORT_FILE, DONE_FILE).
    The reports of a session that names several (ENV_REPORT_FILES) stay: it may go on from them."""
    drop_inputs(env_extra)
    for report in {(env_extra or {}).get(ENV_REPORT_FILE), done_file}:
        set_aside(report)
