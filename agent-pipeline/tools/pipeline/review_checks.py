#!/usr/bin/env python3
"""Review checks by script, run in the task's job worktree after a dev DONE and before the report preflight. One check per call:

    python3 -I PATH/review_checks.py --check empty|tests --worktree W --base B [--test-cmd T] [--empty-exits E] [--changed-max N] [--source-root S]

`empty`: the job branch changes no file over its job base B -> FAIL (the dev reworks as a free round, no reviewer).
`tests`: the test files `affected.py` picks for the files the job changed, run with T (the project's affected_test_cmd as JSON,
one call per command) in the job worktree; the files a red run does not name run again. A test red
here and not red on a throwaway worktree of the job base B does not pass -> FAIL. A test red on the base too does not count.

Prints `VERDICT: DONE` or `VERDICT: FAIL` plus an output tail. Exit status is 0 in every case; a check that cannot run prints DONE with the error."""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]  # -I drops the script dir; the imports below need the tools dir
from pipeline import affected, changed_select, file_commands, gitx, run_memory, slow_suite
from pipeline.configuration import (
    AFFECTED_SOURCE_ROOT,
    DONE,
    FAIL,
    GATE_TIMEOUT_S,
    JOB_CHECK_TAIL_LINES,
    KILLED_EXITS,
    MEMORY_STOP_EXIT,
    REVIEW_CHECK_TMP_PREFIX,
    VERDICT_PREFIX,
)
from pipeline.util import command_timeout

AFFECTED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "affected.py")  # the affected-tests script of this package
UV_LINK = ".uv"  # the venv link a job worktree holds (the dev.sh DEV_UV_DIR default); the base worktree gets the same link
PYTEST_CHECK_ERROR_EXITS = (4, 5)  # pytest exit 4 (usage error) and 5 (no tests collected): a check error, never a red test
# pytest: a collection error, `ERROR <file>` without a `::test` id; and what unittest (so the ptest runner, which exits 1 for every red) prints for a
# test file it cannot load
UNLOADED_TEST_RE = re.compile(r"Failed to import test module|errors? during collection|^ERROR \S+\.py(?:\s|$)", re.M)
TIMEOUT_EXIT = 124  # the runner's exit status for a run stopped at its time limit (the `timeout` command convention): a check error
Runner = Callable[[str, str], tuple[int, str]]  # (shell command, cwd) -> (exit status, full output)


class CheckRunError(RuntimeError):
    """A related test that cannot be run to a verdict (pytest exit 4 or 5, a run past its time budget or its memory limit, or a base run that
    loads no test or names none): the check reports it, neither red nor green."""


class MissingRunnerError(CheckRunError):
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


def related_tests(root: str, paths: list[str], source_root: str) -> list[str]:
    """The test files affected.py picks for PATHS, as paths relative to ROOT (its last output line, comma separated). The
    changed test files themselves are testrun's to run. Empty when there are no paths.
    SOURCE_ROOT (repo-relative, the project's affected_source_root) is affected.py's --root; its tests dir is the one scanned."""
    if not paths:
        return []
    lines = _out([sys.executable, "-I", AFFECTED, "--root", source_root, *paths], root).strip().splitlines()
    picked = [_repo_path(root, t, source_root) for t in (lines[-1].split(",") if lines else []) if t]
    return sorted(set(picked))


def _test_cmd(worktree: str, tests: list[str], test_cmd: str) -> str:
    """The related-test command for TESTS (relative to WORKTREE): TEST_CMD (the affected_test_cmd template) with its {files} set to every
    path under WORKTREE, shell quoted, in one run."""
    return file_commands.filled(test_cmd, [os.path.join(worktree, t) for t in tests])


def _tail(output: str) -> str:
    """The last JOB_CHECK_TAIL_LINES lines of OUTPUT: what a report shows of a long run."""
    return "\n".join(output.splitlines()[-JOB_CHECK_TAIL_LINES:])


def _named_red(tests: list[str], output: str) -> list[str]:
    """The tests of TESTS that the full run OUTPUT names as failed: a FAILED or ERROR line whose token is a test path (the pytest short summary,
    absolute or repo-relative) or a bare file name (the ptest summary line). A path token names the longest test path it ends with, so
    tests/test_x.py is not named by tools/tests/test_x.py. Never the tail only: a long run names failures above the tail."""
    tokens = {tok for ln in output.splitlines() if "FAILED" in ln or "ERROR" in ln for tok in re.findall(r"[^\s,:]+", ln)}
    named: set[str] = set()
    for tok in tokens:
        full = [t for t in tests if tok == t or tok.endswith("/" + t)]
        named.update([max(full, key=len)] if full else [t for t in tests if os.path.basename(t) == tok])
    return [t for t in tests if t in named]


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


def _run_once(runner: Runner, tests: list[str], cwd: str, test_cmd: str) -> tuple[int, str]:
    """(exit status, full output) of TESTS run together in one runner call in CWD; CheckRunError when pytest exits with a check-error status
    or the run passes its time budget or is killed (all files share one budget, so no file is proven red)."""
    status, output = runner(_test_cmd(cwd, tests, test_cmd), cwd)
    if status == TIMEOUT_EXIT or status in KILLED_EXITS:
        raise CheckRunError(f"related tests {', '.join(tests)} did not finish in `{cwd}`: {_tail(output)}")
    if status in PYTEST_CHECK_ERROR_EXITS:
        raise CheckRunError(f"related tests {', '.join(tests)} could not run in `{cwd}`: pytest exit {status}: {_tail(output)}")
    return status, output


def _names(test: str, line: str) -> bool:
    """LINE names TEST: one of its tokens is the test path (absolute or repo-relative) or its bare file name, as a whole token, so the
    tail of tools/tests/test_x.py does not give tests/test_x.py the line."""
    return any(tok == test or tok.endswith("/" + test) or os.path.basename(test) == tok for tok in re.findall(r"[^\s,:]+", line))


def _check_proof(root: str, tests: list[str], named: list[str], status: int, output: str) -> None:
    """CheckRunError when a red run of TESTS in ROOT proves no file red: it names none (the runner itself failed), or it could not load a file."""
    if not named or UNLOADED_TEST_RE.search(output):
        raise CheckRunError(f"related tests {', '.join(tests)} could not run in `{root}`: exit {status}: {_tail(output)}")


def red_tests(root: str, tests: list[str], test_cmd: str, runner: Runner = _run_test, *, prove: bool = False) -> list[tuple[str, str]]:
    """(test, output tail) of each test in TESTS that is red in ROOT, in TESTS order. One runner call runs them all; the names come from the full
    output, so a long run never hides a failed file. After a red run the files it did not name run again, in one call, until that call is green:
    a runner that names only some failures hides none. A red run that names no file counts every file of that run as red.
    PROVE: the result must prove a file red, so a run that names no file, or that could not load one, is a CheckRunError."""
    red: dict[str, str] = {}
    left = list(tests)
    while left:
        status, output = _run_once(runner, left, root, test_cmd)
        if not status:
            break
        named = _named_red(left, output)
        if prove:
            _check_proof(root, left, named, status, output)
        for t in named or left:
            red[t] = "\n".join(ln for ln in output.splitlines() if _names(t, ln)) or _tail(output)
        if not any(t in red for t in left):  # progress guard: a red run that adds no file would loop forever
            raise CheckRunError(f"related tests {', '.join(left)} gave a red run with no file to name in `{root}`")
        left = [t for t in left if t not in red]
    return [(t, red[t]) for t in tests if t in red]


def _link_uv(root: str, wt: str) -> None:
    """Give the base worktree WT the venv link ROOT holds, so dev.sh runs there as it does in the job worktree. No link in ROOT: the env decides."""
    src = os.path.join(root, UV_LINK)
    if os.path.lexists(src):
        os.symlink(os.path.realpath(src), os.path.join(wt, UV_LINK))


def red_on_base(root: str, base: str, tests: list[str], test_cmd: str, runner: Runner = _run_test) -> set[str]:
    """The tests of TESTS that are red on BASE too: red_tests in a throwaway detached worktree of BASE, removed afterwards, so the base proves
    red files by the same rule as the job (files a red run does not name run again until a call is green). A test file that is not on BASE (the job
    added it) is never run there.
    A runner that cannot run a test there proves nothing: CheckRunError.
    When that worktree cannot be made, no test is proven red on the base: the set is empty and the tests count."""
    if not tests:
        return set()
    with tempfile.TemporaryDirectory(prefix=REVIEW_CHECK_TMP_PREFIX) as tmp:
        wt = os.path.join(tmp, "wt")
        added = gitx.run(root, "worktree", "add", "--detach", wt, base)
        if added.returncode:
            return set()
        try:
            _link_uv(root, wt)
            on_base = [t for t in tests if os.path.exists(os.path.join(wt, t))]
            if not on_base:
                return set()
            return {t for t, _ in red_tests(wt, on_base, test_cmd, runner, prove=True)}
        finally:
            gitx.run(root, "worktree", "remove", "--force", wt)
            gitx.run(root, "worktree", "prune")


def check_empty(root: str, base: str) -> tuple[bool, str]:
    """(passed, text): passed when the job branch changes at least one file over BASE."""
    paths = changed_paths(root, base)
    if not paths:
        return False, f"empty job diff: the job branch changes no file over `{base}`; commit the work, then report DONE again"
    return True, f"job diff: {len(paths)} file(s) changed over `{base}`"


def _split_tests(root: str, base: str, test_cmd, source_root: str, changed_max: int | None) -> tuple[list[tuple[str, list[str]]], dict[str, str]]:
    """file_commands.grouped of the related tests and, with CHANGED_MAX set (no test run came before this check), of the changed test files, at most
    CHANGED_MAX of them."""
    paths = changed_paths(root, base)
    own, skipped = changed_select.test_files(root, paths) if changed_max is not None else ([], {})
    groups, left = file_commands.grouped(test_cmd, own, changed_max)
    more, more_left = file_commands.grouped(test_cmd, [t for t in related_tests(root, paths, source_root) if t not in {*own, *skipped}])
    return [*groups, *more], {**skipped, **left, **more_left}


def _group_red(root: str, base: str, group: tuple[str, list[str]], runner: Runner, empty_exits) -> tuple[list[tuple[str, str]], dict[str, str]]:
    """([(test, output tail)] red on the job and not on BASE, {file not run: reason}) of one GROUP (command, its files). Raises CheckRunError."""
    cmd, files = group
    empty: list[str] = []

    def run(line: str, cwd: str) -> tuple[int, str]:
        status, output = runner(line, cwd)
        if status not in empty_exits:
            return status, output
        empty.append(cwd)
        return 0, output

    try:
        red = red_tests(root, files, cmd, run)
    except MissingRunnerError:
        return [], dict.fromkeys(files, file_commands.NO_RUNNER)
    why = file_commands.NOTHING_RAN if root in empty else "" if file_commands.FILES_SLOT in cmd else file_commands.NOT_NAMED
    left = {f: why for f in files if why and f not in dict(red)}
    proven = red_on_base(root, base, [t for t, _ in red], cmd, run)
    return [(t, tail) for t, tail in red if t not in proven], left


def check_tests(root: str, base: str, test_cmd, source_root: str, runner: Runner = _run_test, empty_exits=(), changed_max=None) -> tuple[bool, str]:
    """(passed, text): passed when no related test is red on the job worktree while green on BASE. TEST_CMD is the project's affected_test_cmd (string
    or map); SOURCE_ROOT the project's affected_source_root; CHANGED_MAX see _split_tests. A test file that did not run (no command, an exit code of
    EMPTY_EXITS, a runner that is not installed) is named and does not fail the check. A test that cannot run (see CheckRunError) fails it, with the reason."""
    groups, left = _split_tests(root, base, test_cmd, source_root, changed_max)
    real: list[tuple[str, str]] = []
    problem = ""
    try:
        for group in groups:
            red, unrun = _group_red(root, base, group, runner, empty_exits)
            real += red
            left.update(unrun)
    except CheckRunError as err:
        problem = str(err)
    note = file_commands.not_run_line(left)
    if not problem:
        problem = "\n".join(f"related test red on the job, not on `{base}`: {t}\n{tail}" for t, tail in real)
    text = (
        file_commands.red_note(test_cmd, problem)
        if problem
        else f"related tests: {sum(f not in left for _, files in groups for f in files)} run, none red only on the job"
    )
    return not problem, "\n".join(filter(None, [text, note]))


CHECKS = {
    "empty": lambda a: check_empty(a.worktree, a.base),
    "tests": lambda a: check_tests(a.worktree, a.base, a.test_cmd, a.source_root, empty_exits=a.empty_exits, changed_max=a.changed_max),
}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Review check by script in the job worktree: an empty job diff, or related tests red only on the job.")
    p.add_argument("--check", required=True, choices=sorted(CHECKS))
    p.add_argument("--worktree", required=True, help="the job worktree the check runs in")
    p.add_argument("--base", required=True, help="the job base branch the job diff is taken against")
    p.add_argument("--test-cmd", type=json.loads, help="the project's affected_test_cmd for the tests check, as JSON: a string or a map")
    p.add_argument("--empty-exits", type=json.loads, default=[], help="the project's affected_test_empty_exits, as a JSON list")
    p.add_argument("--changed-max", type=json.loads, help="run the changed test files too, at most this many: the project runs no test run step")
    p.add_argument("--source-root", default=AFFECTED_SOURCE_ROOT, help="the project's affected_source_root (repo-relative) whose tests the tests check scans")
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
    sys.exit(main())
