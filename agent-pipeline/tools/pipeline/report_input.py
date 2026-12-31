"""The input files of `cs-report write` (report_input_path) around a session: each attempt starts without the one an earlier attempt left."""

import os
from collections.abc import Iterable, Mapping
from pathlib import Path

from .configuration import ENV_REPORT_FILE, ENV_REPORT_FILES, report_input_path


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
