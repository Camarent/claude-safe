"""Logging trap for the commands a test run must never reach for real: `claude` and `gh`.

`write_trap(folder)` writes a fake of each command into `folder`, each one appends its argv to a log and exits 1. A test run puts the folder first on PATH (`trapped_path`): a real call from any test then leaves a line in the log, and the runner fails the run and names the test. A test that puts its own fake first on PATH wins, because its folder comes before the trap.
"""

import os
import shlex
import stat
from pathlib import Path

TRAPPED_COMMANDS = ("claude", "gh")
LOG_NAME = "calls.log"
# Test repos never need background housekeeping: each commit would otherwise start `git maintenance` (404 runs per suite).
QUIET_GIT = {
    "GIT_CONFIG_COUNT": "2",
    "GIT_CONFIG_KEY_0": "gc.auto",
    "GIT_CONFIG_VALUE_0": "0",
    "GIT_CONFIG_KEY_1": "maintenance.auto",
    "GIT_CONFIG_VALUE_1": "false",
}
CALL_PREVIEW = 200  # chars of a logged call shown in a failure listing


def write_trap(folder: Path) -> Path:
    """Write the fake commands into `folder` (must exist); -> the log file they append to."""
    log = folder / LOG_NAME
    quoted_log = shlex.quote(str(log))
    for name in TRAPPED_COMMANDS:
        script = folder / name
        # PYTEST_CURRENT_TEST names the test under pytest; ptest leaves it unset and names the file itself.
        script.write_text(
            "#!/bin/sh\n"
            f'printf "%s %s [%s] in %s\\n" "{name}" "$*" "${{PYTEST_CURRENT_TEST:-}}" "$(pwd)" >> {quoted_log}\n'
            f'echo "{name}: called from a test; the test run traps {name}" >&2\n'
            "exit 1\n",
            encoding="utf-8",
        )
        script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    log.touch()
    return log


def trapped_path(folder: Path, path: str | None) -> str:
    """PATH with the trap `folder` first; `path` is the PATH the run would have had."""
    return os.pathsep.join([str(folder), path if path is not None else os.defpath])


def logged_calls(log: Path) -> list[str]:
    """The trapped calls logged so far, one line each; [] when none."""
    return [line for line in log.read_text(encoding="utf-8").splitlines() if line]
