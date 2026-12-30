"""Slow-suite incident: an acceptance command that hit its time limit is BLOCKED `timed out, not verified`, never FAIL and never a green or red state of the stage.
A command that passed after more than tool_settings.slow_pass_warn_s (default GATE_TIMEOUT_S) gets a row too (`note_pass`), so the retro warns about it.
`record` keeps one row per such command in .work/<stage>/retro/slow-suite.jsonl, so the retro sees which limit was hit and which tool setting sets it; the lead raises that one if the limit is too low."""

import os

from .configuration import (
    ENV_SLOW_LOG,
    ENV_SLOW_STEP,
    RETRO_DIR,
    SLOW_PASS_KIND,
    SLOW_SUITE_FILE,
    SLOW_SUITE_KIND,
    tool_setting,
)
from .util import append_jsonl, read_jsonl

REASON = "timed out, not verified"  # verdict head of an acceptance step that hit its time limit
QRUN_TIMEOUT_MARK = "qrun: timeout after"  # qrun.py: the per-command limit qrun enforces itself
CANNOT_RUN_MARK = "cannot run:"  # acceptance.qrun_runner: the subprocess timed out (or could not start)
TIMED_OUT_MARK = "timed out"  # the text of a subprocess.TimeoutExpired inside CANNOT_RUN_MARK


def is_timeout(rc, out) -> bool:
    """-> True when a command failed by its time limit: qrun's own timeout line in OUT, or a runner `cannot run: ... timed out` result."""
    if not rc:
        return False
    return QRUN_TIMEOUT_MARK in out or (CANNOT_RUN_MARK in out and TIMED_OUT_MARK in out)


def record(stage_dir, project, step, seconds, limit, setting="") -> None:
    """Append one row {kind, project, step, seconds, limit} to STAGE_DIR/retro/slow-suite.jsonl (folder created). SECONDS is the measured run time, LIMIT the limit it hit,
    SETTING the tool_settings key that sets it ("" = not known: the row has no `setting`)."""
    row = {"kind": SLOW_SUITE_KIND, "project": project, "step": step, "seconds": round(seconds, 1), "limit": limit}
    if setting:
        row["setting"] = setting
    append_jsonl(_log(stage_dir), row)


def note_pass(path, project, step, seconds, workspace=None) -> None:
    """Add a SLOW_PASS_KIND row to the log at PATH when a command that PASSED took more than
    the SLOW_PASS_WARN_S tool setting (default GATE_TIMEOUT_S: an agent could not have run it)."""
    limit = float(tool_setting("SLOW_PASS_WARN_S", workspace))
    if seconds > limit:
        append_jsonl(path, {"kind": SLOW_PASS_KIND, "project": project, "step": step, "seconds": round(seconds, 1), "limit": limit})


def note_step_pass(cwd, seconds) -> None:
    """note_pass for a command run in CWD under a driver script step (ENV_SLOW_LOG names the log); nothing outside one."""
    if path := os.environ.get(ENV_SLOW_LOG):
        note_pass(path, os.path.basename(os.path.abspath(cwd)), os.environ.get(ENV_SLOW_STEP, ""), seconds)


def child_env() -> dict[str, str]:
    """-> the env of a command whose caller records its slow pass itself: a qrun inside it must not add a second row."""
    return {**os.environ, ENV_SLOW_LOG: ""}


def log_path(stage_dir) -> str:
    """-> the slow-suite log of STAGE_DIR."""
    return _log(stage_dir)


def _log(stage_dir) -> str:
    return os.path.join(stage_dir, RETRO_DIR, SLOW_SUITE_FILE)


def mark(stage_dir) -> int:
    """-> the size of the slow-suite log of STAGE_DIR (0 when there is none), for `rollback`."""
    return os.path.getsize(_log(stage_dir)) if os.path.exists(_log(stage_dir)) else 0


def rollback(stage_dir, size) -> None:
    """Drop the rows added since `mark` returned SIZE."""
    if mark(stage_dir) > size:
        os.truncate(_log(stage_dir), size)


def slow_rows(path) -> list[dict]:
    """-> the rows of the slow-suite log at PATH, in file order ([] when the file is missing)."""
    return read_jsonl(path)
