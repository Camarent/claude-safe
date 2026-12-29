#!/usr/bin/env python3
"""Job worktree check by script: the project's `job_check_cmd` runs in the task's job worktree after a dev report. A red exit is a FAIL the dev
gets back with the output tail, with no review round. The setting off (None) is a DONE.

    python3 -I PATH/worktree_check.py --dir WORKSPACE --worktree PATH

Prints `VERDICT: DONE` (setting off, or the command exited 0) or `VERDICT: FAIL` plus the output tail. Exit status is 0 in both cases."""

import argparse
import os
import signal
import subprocess
import sys
import time

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]  # -I drops the script dir; the imports below need the tools dir
from pipeline import slow_suite
from pipeline.configuration import (
    DONE,
    FAIL,
    GATE_REUSE_KEY,
    GATE_TIMEOUT_S,
    JOB_CHECK_CMD_KEY,
    JOB_CHECK_TAIL_LINES,
    QRUN_PREFIX,
    TEST_ENV_KEY,
    VERDICT_PREFIX,
    project,
)
from pipeline.gate_record import needs_shell, passed_gates, record, shell_argv, skip_note, tree_hash
from pipeline.util import command_timeout


def run_check(cmd: str, worktree: str) -> tuple[bool, str]:
    """-> (passed, output tail) of `cmd` run in `worktree` as `sh -c cmd`, the cs-qrun prefix kept so qrun applies its test_env,
    scratch TMPDIR and exit status. The gate record is keyed on shell_argv(cmd), the same command without the prefix.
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
        return False, f"job check `{cmd}` could not start in {worktree}: {err}"
    try:
        out, _ = proc.communicate(timeout=limit)
    except subprocess.TimeoutExpired:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        return False, f"job check `{cmd}` ran past {limit:g} s and was stopped"
    if proc.returncode == 0:
        slow_suite.note_step_pass(worktree, time.monotonic() - started)
    lines = out.splitlines()
    tail = "\n".join(lines[-JOB_CHECK_TAIL_LINES:])
    return proc.returncode == 0, tail


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Job worktree check by script: the job_check_cmd setting run in the job worktree.")
    p.add_argument("--dir", required=True, help="the workspace whose pipeline.json holds the setting")
    p.add_argument("--worktree", required=True, help="the job worktree the check runs in")
    a = p.parse_args(argv)
    cfg = project(a.dir)
    cmd = cfg[JOB_CHECK_CMD_KEY]
    if not cmd:
        print(f"{VERDICT_PREFIX}{DONE}")
        print("job check: off (job_check_cmd not set)")
        return 0
    shared = not needs_shell(cmd)  # the check runs without a shell, the record says `sh -c`: only where both read alike
    env = cfg.get(TEST_ENV_KEY) if cmd.lstrip().startswith(QRUN_PREFIX) else None  # only qrun applies test_env
    if shared and cfg[GATE_REUSE_KEY] and (hit := passed_gates(a.worktree, [cmd], env).get(cmd)):
        print(f"{VERDICT_PREFIX}{DONE}")
        print(f"job check: `{cmd}` not rerun, {skip_note(a.worktree, hit)}")
        return 0
    tree = tree_hash(a.worktree)  # before the run: a test may write files
    passed, tail = run_check(cmd, a.worktree)
    if shared:
        record(a.worktree, shell_argv(cmd), 0 if passed else 1, tree=tree, env=env)
    if passed:
        print(f"{VERDICT_PREFIX}{DONE}")
        print(f"job check: `{cmd}` exited 0")
    else:
        print(f"{VERDICT_PREFIX}{FAIL}")
        print(tail or f"job check: `{cmd}` exited non-zero with no output")
    return 0


if __name__ == "__main__":
    sys.exit(main())
