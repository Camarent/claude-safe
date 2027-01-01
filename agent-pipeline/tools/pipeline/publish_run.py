"""Publish the targets of the project's `publish` block that have a `run` command: build, then run, no model. The command decides where the result goes
(a web server, a package registry, any other place)."""

import os
import shlex
import subprocess

from .configuration import (
    CHECK_TAIL_LINES,
    PUBLISH_BUILD,
    PUBLISH_CWD,
    PUBLISH_KEY,
    PUBLISH_OUT,
    PUBLISH_RUN,
    SCRATCH_DIR,
    WORK_DIR,
    project,
    test_env,
    tool_setting,
)


def _run(cmd: str, cwd: str, out_dir: str, limit: float, env: dict[str, str]) -> str:
    """Run the command line CMD (PUBLISH_OUT = OUT_DIR) in CWD with ENV, without a shell.
    -> "" when it exits 0, else why it failed with the end of its output."""
    line = cmd.replace(PUBLISH_OUT, shlex.quote(out_dir))
    try:
        done = subprocess.run(shlex.split(line), cwd=cwd, capture_output=True, text=True, errors="replace", timeout=limit, check=False, env=env)
    except subprocess.TimeoutExpired:
        return f"`{line}` ran past {limit:g} s and was stopped"
    except (OSError, ValueError) as e:
        return f"`{line}` could not start: {e}"
    if done.returncode == 0:
        return ""
    return "\n".join([f"`{line}` exited {done.returncode}:", *(done.stdout + done.stderr).splitlines()[-CHECK_TAIL_LINES:]])


def publish(d: str, stage: str, names: list[str]) -> tuple[bool, list[str]]:
    """-> (ok, one line per target) after the targets NAMES of the project D are built and published, in order. The first failure ends the run: the lines
    then say which targets are published, which failed and which were not tried."""
    cfg = project(d)
    targets, env = cfg[PUBLISH_KEY], {**os.environ, **test_env(cfg, d)}
    out_dir = os.path.join(os.path.abspath(d), WORK_DIR, stage, SCRATCH_DIR)
    os.makedirs(out_dir, exist_ok=True)
    limit = tool_setting("LONG_CMD_TIMEOUT_S", d)
    lines: list[str] = []
    for i, name in enumerate(names):
        target = targets.get(name) or {}
        if PUBLISH_RUN not in target:
            return False, [*lines, f"{name}: no `{PUBLISH_KEY}` target with a `{PUBLISH_RUN}` command in pipeline.json"]
        cwd = os.path.join(os.path.abspath(d), target[PUBLISH_CWD])
        for cmd in filter(None, (target[PUBLISH_BUILD], target[PUBLISH_RUN])):
            if why := _run(cmd, cwd, out_dir, limit, env):
                rest = [f"{other}: not tried" for other in names[i + 1 :]]
                return False, [*lines, f"{name}: not published: {why}", *rest]
        lines.append(f"{name}: published")
    return True, lines
