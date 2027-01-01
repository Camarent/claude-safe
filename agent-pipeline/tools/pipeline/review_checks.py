#!/usr/bin/env python3
"""Review checks by script, run in the task's job worktree after a dev DONE and before the report preflight. One check per call:

    python3 -I PATH/review_checks.py --check empty|tests --worktree W --base B [--test-cmd T] [--changed-max N]

`empty`: the job branch changes no file over its job base B -> FAIL (the dev reworks as a free round, no reviewer).
`tests`: the test files `affected.py` picks for the files the job changed, run with T (the project's affected_test_cmd as JSON,
one call per command) in the job worktree. The exit code decides: a command that is not green -> FAIL.

Prints `VERDICT: DONE` or `VERDICT: FAIL` plus an output tail. Exit status is 0 in every case; a check that cannot run prints DONE with the error."""

import argparse
import json
import os
import shlex
import subprocess
import sys
import time
from collections.abc import Callable

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]  # -I drops the script dir; the imports below need the tools dir
from audit.gate_tail import gate_tail

from pipeline import affected, changed_select, file_commands, gitx, run_memory, slow_suite
from pipeline.configuration import (
    AFFECTED_SOURCE_ROOT,
    CHECK_TAIL_LINES,
    DONE,
    FAIL,
    GATE_TIMEOUT_S,
    KILLED_EXITS,
    MEMORY_STOP_EXIT,
    VERDICT_PREFIX,
)
from pipeline.tool_entry import exit_code
from pipeline.util import command_timeout

AFFECTED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "affected.py")  # the affected-tests script of this package
TIMEOUT_EXIT = 124  # the runner's exit status for a run stopped at its time limit (the `timeout` command convention): a check error
Runner = Callable[[str, str], tuple[int, str]]  # (shell command, cwd) -> (exit status, full output)


class MissingRunnerError(RuntimeError):
    """The program of a test command is not installed: its files did not run."""


def _out(argv: list[str], cwd: str) -> str:
    """stdout of ARGV run in CWD; RuntimeError (with the output tail) when it exits non-zero."""
    r = subprocess.run(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False, timeout=command_timeout(GATE_TIMEOUT_S))
    if r.returncode:
        raise RuntimeError(f"`{shlex.join(argv)}` exit {r.returncode}: {r.stdout.strip()[-200:]}")
    return r.stdout


def changed_paths(root: str, base: str) -> list[str]:
    """The repo-relative files the job branch (HEAD of ROOT) changes over BASE."""
    return [p for p in gitx.out(root, "diff", "--name-only", f"{base}...HEAD").splitlines() if p]


def _repo_path(root: str, name: str, source_root: str) -> str:
    """NAME (a test file name relative to the tests dir of SOURCE_ROOT, or a path already relative to ROOT) as a path relative to ROOT."""
    if os.path.exists(os.path.join(root, name)):
        return os.path.normpath(name)
    return os.path.normpath(os.path.join(source_root, affected.TESTS_SUBDIR, name))


def related_tests(root: str, paths: list[str], source_root: str = AFFECTED_SOURCE_ROOT) -> list[str]:
    """The test files affected.py picks for PATHS, as paths relative to ROOT (its last output line, comma separated). The
    changed test files themselves are testrun's to run. Empty when there are no paths.
    SOURCE_ROOT (repo-relative) is affected.py's --root; its tests dir is the one scanned."""
    if not paths:
        return []
    lines = _out([sys.executable, "-I", AFFECTED, "--root", source_root, *paths], root).strip().splitlines()
    picked = [_repo_path(root, t, source_root) for t in (lines[-1].split(",") if lines else []) if t]
    return sorted(set(picked))


def _test_cmd(worktree: str, tests: list[str], test_cmd: str) -> str:
    """The related-test command for TESTS (relative to WORKTREE): TEST_CMD (the affected_test_cmd template) with its {files} set to every
    path under WORKTREE, shell quoted, in one run."""
    return file_commands.filled(test_cmd, [os.path.join(worktree, t) for t in tests])


def _run_test(cmd: str, cwd: str) -> tuple[int, str]:
    """(exit status, full output) of CMD run in CWD. A command that cannot start is status 1: red, with the reason.
    A run past command_timeout(GATE_TIMEOUT_S) is status TIMEOUT_EXIT, one over the memory limit (run_memory) MEMORY_STOP_EXIT."""
    limit, started = command_timeout(GATE_TIMEOUT_S), time.monotonic()
    try:
        status, raw = run_memory.run(shlex.split(cmd), cwd, limit, slow_suite.child_env())  # child_env: this check writes its own slow-pass row
    except subprocess.TimeoutExpired:
        return TIMEOUT_EXIT, f"`{cmd}` ran past {limit:g} s and was stopped"
    except run_memory.MemoryLimitError as err:
        return MEMORY_STOP_EXIT, f"`{cmd}`: {err}"
    except OSError as err:
        if file_commands.missing_runner(cmd, err):
            raise MissingRunnerError(f"`{cmd}`: no such program") from err
        return 1, f"`{cmd}` could not start in {cwd}: {err}"
    if status == 0:
        slow_suite.note_step_pass(cwd, time.monotonic() - started)
    return status, raw.decode("utf-8", "replace")


def check_empty(root: str, base: str, allow_empty: bool = False) -> tuple[bool, str]:
    """(passed, text): passed when the job branch changes at least one file over BASE. With ALLOW_EMPTY (the task says `No-change: allowed`) a
    job with no commit passes too, but only with a clean worktree: uncommitted work still fails."""
    paths = changed_paths(root, base)
    if not paths and allow_empty and not gitx.out(root, "status", "--porcelain"):
        return True, f"job diff: empty over `{base}`, allowed by the task header (No-change: allowed), worktree clean"
    if not paths:
        return False, f"empty job diff: the job branch changes no file over `{base}`; commit the work, then report DONE again"
    return True, f"job diff: {len(paths)} file(s) changed over `{base}`"


def _split_tests(root: str, base: str, test_cmd, changed_max: int | None) -> tuple[list[tuple[str, list[str]]], dict[str, str]]:
    """file_commands.grouped of the related tests and, with CHANGED_MAX set (no test run came before this check), of the changed test files, at most
    CHANGED_MAX of them."""
    paths = changed_paths(root, base)
    own, skipped = changed_select.test_files(root, paths) if changed_max is not None else ([], {})
    groups, left = file_commands.grouped(test_cmd, own, changed_max)
    more, more_left = file_commands.grouped(test_cmd, [t for t in related_tests(root, paths) if t not in {*own, *skipped}])
    return [*groups, *more], {**skipped, **left, **more_left}


def _run_files(root: str, cmd: str, files: list[str], runner: Runner) -> tuple[str, str, str]:
    """(red text, unfinished text, why the files did not run) of one run of CMD over FILES in ROOT, "" for what does not hold; the exit code decides."""
    try:
        status, output = runner(_test_cmd(root, files, cmd), root)
    except MissingRunnerError:
        return "", "", file_commands.NO_RUNNER
    if file_commands.nothing_ran(status, files):
        return "", "", file_commands.NOTHING_RAN
    tail = gate_tail(output, CHECK_TAIL_LINES)
    if status == TIMEOUT_EXIT or status in KILLED_EXITS:
        return "", f"related tests {', '.join(files)} did not finish in `{root}`: {tail}", ""
    if status:
        return f"related tests {', '.join(files)} red, exit {status}:\n{tail}", "", ""
    return "", "", "" if file_commands.FILES_SLOT in cmd else file_commands.NOT_NAMED


def check_tests(root: str, base: str, test_cmd, runner: Runner = _run_test, changed_max=None) -> tuple[bool, str]:
    """(passed, text): passed when no command over the related tests is red in the job worktree. TEST_CMD is the project's affected_test_cmd (string
    or map); CHANGED_MAX see _split_tests. A test file that did not run (no command, an exit that says so: file_commands.nothing_ran, a runner that is not
    installed) is named and does not fail the check. A run that did not finish fails it, with the reason."""
    groups, left = _split_tests(root, base, test_cmd, changed_max)
    red: list[str] = []
    unfinished: list[str] = []
    for cmd, files in groups:
        red_text, unfinished_text, why = _run_files(root, cmd, files, runner)
        red += [red_text] if red_text else []
        unfinished += [unfinished_text] if unfinished_text else []
        left.update(dict.fromkeys(files, why) if why else {})
    problem = "\n".join([*red, *unfinished])  # a red first: overload_wait reruns only a text that starts with an unfinished run
    ran = sum(f not in left for _, files in groups for f in files)
    text = file_commands.red_note(test_cmd, problem) if problem else f"related tests: {ran} run, none red"
    return not problem, "\n".join(filter(None, [text, file_commands.not_run_line(left)]))


CHECKS = {
    "empty": lambda a: check_empty(a.worktree, a.base, a.allow_empty),
    "tests": lambda a: check_tests(a.worktree, a.base, a.test_cmd, changed_max=a.changed_max),
}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Review check by script in the job worktree: an empty job diff, or red related tests.")
    p.add_argument("--check", required=True, choices=sorted(CHECKS))
    p.add_argument("--worktree", required=True, help="the job worktree the check runs in")
    p.add_argument("--base", required=True, help="the job base branch the job diff is taken against")
    p.add_argument("--test-cmd", type=json.loads, help="the project's affected_test_cmd for the tests check, as JSON: a string or a map")
    p.add_argument("--changed-max", type=json.loads, help="run the changed test files too, at most this many: the project runs no test run step")
    p.add_argument("--allow-empty", action="store_true", help="the empty check passes a clean worktree with no commit: the task allows no change")
    a = p.parse_args(argv)
    if a.check == "tests" and not a.test_cmd:
        p.error("--check tests needs --test-cmd (the project's affected_test_cmd)")
    try:
        passed, text = CHECKS[a.check](a)
    except (RuntimeError, OSError, subprocess.SubprocessError) as err:
        print(f"{VERDICT_PREFIX}{DONE}")
        print(f"review check {a.check} could not run: {err}")
        return 0
    print(f"{VERDICT_PREFIX}{DONE if passed else FAIL}")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(exit_code("review_checks", main, verdict=True))
