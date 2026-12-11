"""Refuse a bare `cs-wave run` in a repo that names its launcher (pipeline.json key LAUNCHER_KEY), and print the driver launch line.

The launcher (scripts/pipeline_auto.py) sets the auto permission flags in ENV_CLAUDE_FLAGS before it starts cs-wave. A run
started without them would use the default mode, so the guard says so and names the launcher to use instead. A repo without
the key, a preview run (--dry-run) and the status and metrics commands are never refused. Output redirected to a file or a
pipe is never a reason to refuse: the harness captures background output itself.

`announce` prints the launch line (the command, run_in_background, the BACKGROUND_TIMEOUT_MS value) when a run starts or a plan
run succeeds. It prints nothing for a dry run.
"""

import sys

from .configuration import (
    BACKGROUND_TIMEOUT_MS,
    DRIVER_CMD_NAME,
    ENV_CLAUDE_FLAGS,
    LAUNCHER_KEY,
    PERMISSION_MODE_AUTO,
    PERMISSION_MODE_FLAG,
)

RUN_CMD = "run"  # the cs-wave subcommand the guard checks


def check(cfg, environ, cmd, preview) -> str | None:
    """-> the refusal message, or None when the run may go on: the launcher key is unset, cmd is not `run`, the run is a preview, or the auto flags are in environ[ENV_CLAUDE_FLAGS]."""
    launcher = cfg.get(LAUNCHER_KEY, "")
    if not launcher or cmd != RUN_CMD or preview:
        return None
    if f"{PERMISSION_MODE_FLAG} {PERMISSION_MODE_AUTO}" in environ.get(ENV_CLAUDE_FLAGS, ""):
        return None
    return f"refused: this repo starts runs through its launcher, which sets the auto permission flags. Use: {launcher} run <name>"


def launch_line(cfg, name) -> str:
    """-> the driver launch line for the feature NAME: the launcher named by LAUNCHER_KEY when set, else DRIVER_CMD_NAME, started with run_in_background at BACKGROUND_TIMEOUT_MS."""
    cmd = cfg.get(LAUNCHER_KEY, "") or DRIVER_CMD_NAME
    return f"driver launch (run_in_background, timeout {BACKGROUND_TIMEOUT_MS} ms; no redirect, no pipe): {cmd} {RUN_CMD} {name}"


def announce(cfg, name, dry_run) -> None:
    """Print the launch line of NAME to stdout; a dry run prints nothing."""
    if not dry_run:
        print(launch_line(cfg, name), file=sys.stdout)
