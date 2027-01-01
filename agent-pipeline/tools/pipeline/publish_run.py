"""Publish the targets of the project's `publish` block that have a `run` command: build, then run, no model. The command decides where the result goes
(a web server, a package registry, any other place)."""

import os
import shlex
import subprocess

from audit.final_check import run_group

from .configuration import (
    CHECK_TAIL_LINES,
    EV_PUBLISHED,
    METRICS_LOG,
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
from .util import append_jsonl, read_jsonl


def _run(cmd: str, cwd: str, out_dir: str, limit: float, env: dict[str, str]) -> str:
    """Run the command line CMD (PUBLISH_OUT = OUT_DIR) in CWD with ENV, without a shell. Past LIMIT seconds it is killed with every process it started.
    -> "" when it exits 0, else why it failed with the end of its output."""
    line = cmd.replace(PUBLISH_OUT, shlex.quote(out_dir))
    try:
        done = run_group(shlex.split(line), cwd=cwd, errors="replace", timeout=limit, env=env)
    except subprocess.TimeoutExpired:
        return f"`{line}` ran past {limit:g} s and was stopped"
    except (OSError, ValueError) as e:
        return f"`{line}` could not start: {e}"
    if done.returncode == 0:
        return ""
    return "\n".join([f"`{line}` exited {done.returncode}:", *(done.stdout + done.stderr).splitlines()[-CHECK_TAIL_LINES:]])


def publish(d: str, stage: str, names: list[str]) -> tuple[bool, list[str]]:
    """-> (ok, one line per target) after the targets NAMES of the project D are built and published, in order. A target that an earlier try of this STAGE
    published (EV_PUBLISHED in its METRICS_LOG) does not run again. The first failure ends the run: the lines then say which targets are published, which
    failed and which were not tried."""
    cfg = project(d)
    targets, env = cfg[PUBLISH_KEY], {**os.environ, **test_env(cfg, d)}
    stage_dir = os.path.join(os.path.abspath(d), WORK_DIR, stage)
    out_dir, log = os.path.join(stage_dir, SCRATCH_DIR), os.path.join(stage_dir, METRICS_LOG)
    os.makedirs(out_dir, exist_ok=True)
    published = {r.get("target") for r in read_jsonl(log) if r.get("ev") == EV_PUBLISHED}
    limit = tool_setting("LONG_CMD_TIMEOUT_S", d)
    lines: list[str] = []
    for i, name in enumerate(names):
        target = targets.get(name) or {}
        if PUBLISH_RUN not in target:
            return False, [*lines, f"{name}: no `{PUBLISH_KEY}` target with a `{PUBLISH_RUN}` command in pipeline.json"]
        if name in published:
            lines.append(f"{name}: published by an earlier try of this stage, not run again")
            continue
        cwd = os.path.join(os.path.abspath(d), target[PUBLISH_CWD])
        for cmd in filter(None, (target[PUBLISH_BUILD], target[PUBLISH_RUN])):
            if why := _run(cmd, cwd, out_dir, limit, env):
                rest = [f"{other}: not tried" for other in names[i + 1 :]]
                return False, [*lines, f"{name}: not published: {why}", *rest]
        append_jsonl(log, {"ev": EV_PUBLISHED, "target": name})
        lines.append(f"{name}: published")
    return True, lines
