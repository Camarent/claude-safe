"""Run one project command in a job worktree: the formatter and the quick check of a dev (dev_fix, wt.py)."""

import os
import signal
import subprocess
import time

from . import slow_suite
from .configuration import CHECK_TAIL_LINES, GATE_TIMEOUT_S
from .util import command_timeout


def run_check(cmd: str, worktree: str) -> tuple[bool, str]:
    """-> (passed, output tail) of `cmd` run in `worktree` as `sh -c cmd`, the cs-qrun prefix kept so qrun applies its test_env,
    scratch TMPDIR and exit status.
    A command that cannot start or runs past command_timeout(GATE_TIMEOUT_S) is a red result; on timeout the whole process group
    is killed, so no part of the chain outlives the check."""
    limit, started = command_timeout(GATE_TIMEOUT_S), time.monotonic()
    try:
        proc = subprocess.Popen(
            ["sh", "-c", cmd],
            cwd=worktree,
            env=slow_suite.child_env(),  # this check writes its own row
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            start_new_session=True,  # own process group: the timeout kill reaches every part of the chain
        )
    except OSError as err:
        return False, f"`{cmd}` could not start in {worktree}: {err}"
    try:
        out, _ = proc.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return False, f"`{cmd}` ran past {limit:g} s and was stopped"
    if proc.returncode == 0:
        slow_suite.note_step_pass(worktree, time.monotonic() - started)
    lines = out.splitlines()
    tail = "\n".join(lines[-CHECK_TAIL_LINES:])
    return proc.returncode == 0, tail
