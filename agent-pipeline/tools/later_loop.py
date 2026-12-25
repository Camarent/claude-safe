#!/usr/bin/env python3
"""cs-later-loop: one wake of the unattended later.md loop for each project named with --project.

    cs-later-loop run --project PATH [--project PATH ...]    one wake per project, in the order given

Each project gets its own wake; a failure in one is logged and the next still runs, and the exit code is then 1. The real command, session, sender and clock are built only in the __main__ block, through real_ports; main without a port builder refuses to run."""

import argparse
import logging
import os
import shlex
import subprocess
import sys
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from pipeline import claude
from pipeline import session as session_mod
from pipeline.configuration import LAUNCHER_KEY, ORCH_LOG, WORK_DIR, tool_cmd
from pipeline.configuration.later import LATER_WRAPPER
from pipeline.configuration.later_loop import (
    LATER_LOOP_AGENT,
    LATER_LOOP_BLOCK_FILES,
    LATER_LOOP_DEFAULT,
    LATER_LOOP_KEY,
    LATER_LOOP_REPLANS_KEY,
    LATER_LOOP_RESUME_KEY,
    LATER_LOOP_RETRY_KEY,
    LATER_LOOP_SENDER_KEY,
    LATER_RETRO_DIR,
    LATER_RETRO_NUMBERS_FILE,
    LATER_RETRO_NUMBERS_SCRIPT,
    LATER_SECRETS_PATH,
    LATER_TELEGRAM_MAX_CHARS,
)
from pipeline.configuration.project import project as project_config
from pipeline.later_git import LaterGit
from pipeline.later_ports import LoopPorts
from pipeline.later_send import http_post, make_sender
from pipeline.later_wake import WakeSettings, wake

logger = logging.getLogger(__name__)

PROJECT_OPT = "--project"  # option that names one project checkout; repeat it for each project
NO_PROJECT_EXIT = 2  # exit code when no --project is named
REFUSED_EXIT = 1  # exit code when no port builder is given: nothing ran
FAILED_EXIT = 1  # exit code when one project's wake raised


def real_ports(repo: Path) -> tuple[LoopPorts, WakeSettings]:
    """The real ports and settings of the project at REPO. Called only from the __main__ block."""
    cfg = project_config(repo)
    loop_cfg = cfg.get(LATER_LOOP_KEY, LATER_LOOP_DEFAULT)
    secrets_path = Path.home() / LATER_SECRETS_PATH
    ports = LoopPorts(
        git=_git_output,
        command=_command_exit,
        session=_session_usage,
        send=make_sender(loop_cfg[LATER_LOOP_SENDER_KEY], secrets_path, http_post),
        now=lambda: datetime.now(UTC),
    )
    settings = WakeSettings(
        git=LaterGit(repo),
        launcher=cfg.get(LAUNCHER_KEY),
        replans=loop_cfg[LATER_LOOP_REPLANS_KEY],
        retries=loop_cfg[LATER_LOOP_RETRY_KEY],
        resume_max=loop_cfg[LATER_LOOP_RESUME_KEY],
        block_files=lambda batch: _block_files(repo, batch),
        retro_command=lambda batch: _retro_command(repo, batch),
        pause_command=f"{LATER_WRAPPER} pause",
        message_limit=LATER_TELEGRAM_MAX_CHARS,
    )
    return ports, settings


def _block_files(repo: Path, batch: str) -> tuple[str, ...]:
    """The block files present in the folder of BATCH under REPO: the names a retry prompt cites."""
    folder = repo / WORK_DIR / batch
    return tuple(name for name in LATER_LOOP_BLOCK_FILES if (folder / name).is_file())


def _retro_command(repo: Path, batch: str) -> list[str]:
    """The shared retro tool, writing the numbers file of BATCH under REPO from the batch's orch log."""
    folder = repo / WORK_DIR / batch
    numbers = folder / LATER_RETRO_DIR / LATER_RETRO_NUMBERS_FILE
    return [*shlex.split(tool_cmd(LATER_RETRO_NUMBERS_SCRIPT)), "--verdict", "--orch", str(folder / ORCH_LOG), "--out", str(numbers)]


def _git_output(args: Sequence[str], cwd: Path) -> str:
    """Run git with ARGS in CWD and -> its stdout. A failing git raises CalledProcessError."""
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout


def _command_exit(args: Sequence[str], cwd: Path, env: Mapping[str, str] | None, log_path: Path) -> int:
    """Run ARGS in CWD with ENV added to the environment; its output is appended to LOG_PATH. -> the exit code."""
    run_env = None if env is None else {**os.environ, **env}
    with log_path.open("a", encoding="utf-8") as log:
        return subprocess.run(list(args), cwd=cwd, env=run_env, stdout=log, stderr=subprocess.STDOUT, check=False).returncode


def _session_usage(prompt: str, cwd: Path, env: Mapping[str, str]) -> dict[str, float]:
    """Run one headless session of the loop agent with PROMPT in CWD, with ENV added to its environment. -> its usage."""
    return session_mod.session(claude.claude_args(LATER_LOOP_AGENT, None, None, prompt, cwd), cwd, None, env_extra=dict(env))


def main(
    argv: Sequence[str],
    build: Callable[[Path], tuple[LoopPorts, WakeSettings]] | None = None,
) -> int:
    """Run the wake of each --project in order. -> 0 when every wake ran, 1 when one raised, 2 when no project is named. BUILD gives the ports and settings of a project; without it nothing runs and the exit code is 1."""
    parser = argparse.ArgumentParser(prog="cs-later-loop")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("run", help="one wake per project")
    run.add_argument(PROJECT_OPT, action="append", default=[], dest="projects", metavar="PATH")
    args = parser.parse_args(argv)
    if not args.projects:
        print(f"name the project to wake with {PROJECT_OPT} PATH (repeat it for each project)", file=sys.stderr)
        return NO_PROJECT_EXIT
    if build is None:
        print("cs-later-loop has no ports to run with: refused", file=sys.stderr)
        return REFUSED_EXIT
    code = 0
    for name in args.projects:
        repo = Path(name).resolve()
        try:
            ports, settings = build(repo)
            wake(repo, ports, settings)
        except Exception:  # one project's failure must not stop the others; the traceback is logged here, the batch state stays saved
            logger.exception("loop wake of %s failed", repo)
            code = FAILED_EXIT
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:], real_ports))
