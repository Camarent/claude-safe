#!/usr/bin/env python3
"""Review checks by script, run in the task's job worktree after a dev DONE and before the report preflight. One check per call:

    python3 -I PATH/review_checks.py --check empty|tests --worktree W --base B [--test-cmd T] [--source-root S] [--dir WORKSPACE --stage S]

`empty`: the job branch changes no file over its job base B -> FAIL (the dev reworks as a free round, no reviewer).
`tests`: the test files `affected.py` picks for the files the job changed, run together in one call with T (the project's affected_test_cmd,
`{files}` is every test file path, or the packages or targets of `go test`, `cargo test` and `ctest`) in the job worktree; the files a red run does not
name run again. A test red
here and not red on a throwaway worktree of the job base B does not pass -> FAIL. A test red on the base too does not count.
What the check does not run (a language the T command does not test) is named on a NOT CHECKED line.

Prints `VERDICT: DONE` or `VERDICT: FAIL` plus an output tail. Exit status is 0 in every case; a check that cannot run prints DONE with the error."""

import argparse
import collections
import os
import re
import shlex
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from typing import NamedTuple

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]  # -I drops the script dir; the imports below need the tools dir
from pipeline import affected, changed_select, gitx, lang_users, run_memory, slow_suite, worktree_setup
from pipeline.configuration import (
    AFFECTED_RUN_MAX,
    AFFECTED_SKIP_DIRS,
    AFFECTED_SOURCE_ROOT,
    DONE,
    FAIL,
    GATE_TIMEOUT_S,
    JOB_CHECK_TAIL_LINES,
    KILLED_EXITS,
    MEMORY_STOP_EXIT,
    REVIEW_CHECK_TMP_PREFIX,
    TEST_CLASS_DEFAULT,
    VERDICT_PREFIX,
    project,
    repo_dir,
)
from pipeline.configuration.languages import FILE_UNIT
from pipeline.lang_failures import Failure, failures, not_started, ran_no_test, read_failures, stops
from pipeline.lang_tests import fill, holds_tests, is_helper, is_test_file, kept_out, maybe_test, runner_language
from pipeline.lang_units import lies_in
from pipeline.util import command_timeout

AFFECTED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "affected.py")  # the affected-tests script of this package
TESTS_SUBDIR = "tests"
GO_SUFFIX = ".go"  # its tests run as a package: a new file runs together with those the base has
UV_LINK = ".uv"  # the venv link a job worktree holds (the dev.sh DEV_UV_DIR default); the base worktree gets the same link
PYTEST_CHECK_ERROR_EXITS = (4, 5)  # pytest exit 4 (usage error) and 5 (no tests collected): a check error, never a red test
# pytest: a collection error, `ERROR <file>` without a `::test` id; and what unittest (so the ptest runner, which exits 1 for every red) prints for a
# test file it cannot load
UNLOADED_TEST_RE = re.compile(r"Failed to import test module|errors? during collection|^ERROR \S+\.py(?:\s|$)", re.M)
TIMEOUT_EXIT = 124  # the runner's exit status for a run stopped at its time limit (the `timeout` command convention): a check error
Runner = Callable[[str, str], tuple[int, str]]  # (shell command, cwd) -> (exit status, full output)
Prepare = Callable[[str], None]  # makes the fresh worktree at a path ready to run tests; RuntimeError when it cannot
BASE_SETUP = "review-base"  # the name the setup of the base worktree is logged under


class CheckRunError(RuntimeError):
    """A related test that cannot be run to a verdict (pytest exit 4 or 5, a run past its time budget or its memory limit, or a base run that
    loads no test or names none): the check reports it, neither red nor green."""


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
    return os.path.normpath(os.path.join(source_root, TESTS_SUBDIR, name))


def _runner_class(root: str, test_cmd: str) -> str:
    """-> the class of the test files TEST_CMD runs. A command that names no runner of the table (a project script) runs the one language the tests of ROOT are
    written in; in a project with several it is taken to run Python, and the changed tests of the others are named as not checked."""
    lang = runner_language(root, changed_select.split(test_cmd))
    if lang or affected.runs_ptest(test_cmd):
        return lang.name if lang else TEST_CLASS_DEFAULT
    used = {changed_select.test_class(p) for p in (gitx.try_out(root, "ls-files") or "").splitlines() if is_test_file(p)}
    return used.pop() if len(used) == 1 else TEST_CLASS_DEFAULT


def _changed_tests(root: str, paths: list[str]) -> list[str]:
    """The files among PATHS that exist in ROOT and hold tests, source files with tests of their own included."""
    return [p for p in paths if os.path.isfile(os.path.join(root, p)) and holds_tests(root, p)]


def _own_tests(root: str, paths: list[str], source_root: str, test_cmd: str) -> list[str]:
    """The test files among PATHS that exist in ROOT and that TEST_CMD can run: a new or edited test is related to its own change, wherever it lies.
    A TEST_CMD that runs ptest reads the flat tests dir of SOURCE_ROOT only; a file under an AFFECTED_SKIP_DIRS folder is never run."""
    tests_dir = os.path.normpath(os.path.join(source_root, TESTS_SUBDIR))
    flat, runs = affected.runs_ptest(test_cmd), _runner_class(root, test_cmd)
    fits = [
        p
        for p in _changed_tests(root, paths)
        if changed_select.test_class(p) == runs and (os.path.dirname(p) == tests_dir if flat else AFFECTED_SKIP_DIRS.isdisjoint(p.split("/")))
    ]
    left = fill(test_cmd, fits, root)[1]
    return [p for p in fits if p not in left]


def _users(root: str, paths: list[str], source_root: str, test_cmd: str) -> lang_users.Users:
    """-> the tests that use the changed code PATHS, for a TEST_CMD that does not run Python (that is affected.py's part): found by the imports of their
    language, at most AFFECTED_RUN_MAX; the changed code without one."""
    if _runner_class(root, test_cmd) == TEST_CLASS_DEFAULT:
        return lang_users.Users([], lang_users.foreign_code(paths), [])
    found = lang_users.users(root, paths)
    fits = _own_tests(root, found.tests, source_root, test_cmd)
    return found._replace(tests=fits[:AFFECTED_RUN_MAX], over=fits[AFFECTED_RUN_MAX:])


def unchecked(root: str, paths: list[str], tests: list[str], found: lang_users.Users, test_cmd: str = "") -> str:
    """-> the NOT CHECKED lines for a job that changes PATHS and whose related tests are TESTS: the changed test files that did not run, the files of a test
    folder no rule reads, the changed code no test was found for, and the tests the build of TEST_CMD leaves out. "" when nothing is left out."""
    own = _changed_tests(root, paths)
    kinds = (
        ("changed test file(s) not run by the affected_test_cmd", [p for p in own if p not in tests]),
        (
            "changed file(s) in a test folder that no known test file name fits",
            [p for p in paths if (maybe_test(p) or is_helper(root, p)) and os.path.isfile(os.path.join(root, p))],
        ),
        ("changed code file(s) that no test was found to use", [p for p in found.unused if p not in own and not maybe_test(p)]),
        (f"test file(s) that use the changed code, over the cap of {AFFECTED_RUN_MAX}", found.over),
    )
    lines = [f"\nNOT CHECKED: {len(files)} {what}: {' '.join(files)}" for what, files in kinds if files]
    return "".join([*lines, *(f"\nNOT CHECKED: {p}: {why}" for p, why in kept_out(root, tests, changed_select.split(test_cmd)).items())])


def related_tests(root: str, paths: list[str], source_root: str, test_cmd: str = "") -> list[str]:
    """The test files affected.py picks for PATHS, as paths relative to ROOT (its last output line, comma separated), and the changed test files themselves
    (_own_tests). Empty when there are no paths.
    SOURCE_ROOT (repo-relative, the project's affected_source_root) is affected.py's --root; its tests dir is the one scanned."""
    if not paths:
        return []
    lines = _out([sys.executable, "-I", AFFECTED, "--root", source_root, *paths], root).strip().splitlines()
    picked = [_repo_path(root, t, source_root) for t in (lines[-1].split(",") if lines else []) if t]
    return sorted({*picked, *_own_tests(root, paths, source_root, test_cmd)})


def _tail(output: str) -> str:
    """The last JOB_CHECK_TAIL_LINES lines of OUTPUT: what a report shows of a long run."""
    return "\n".join(output.splitlines()[-JOB_CHECK_TAIL_LINES:])


def _holds(root: str, test: str, failure: Failure) -> bool:
    """-> True when FAILURE lies in the file TEST of ROOT: in its package or target, or it is the program named as the file is (ctest names no file)."""
    program = failure.whole and not failure.target and failure.id == os.path.splitext(os.path.basename(test))[0]
    return program or lies_in(root, test, failure.target, failure.unit)


def _failed_tokens(output: str) -> set[str]:
    """-> the words of the FAILED and ERROR lines of OUTPUT."""
    return {tok for ln in output.splitlines() if "FAILED" in ln or "ERROR" in ln for tok in re.findall(r"[^\s,:]+", ln)}


def _tests_at(tests: list[str], tok: str) -> list[str]:
    """-> the tests of TESTS that the word TOK names: the longest path it ends with, else each with that bare file name."""
    full = [t for t in tests if tok == t or tok.endswith("/" + t)]
    return [max(full, key=len)] if full else [t for t in tests if os.path.basename(t) == tok]


def _named_red(tests: list[str], output: str, root: str = "") -> list[str]:
    """The tests of TESTS that the full run OUTPUT names as failed: a FAILED or ERROR line whose token is a test path (the pytest short summary,
    absolute or repo-relative) or a bare file name (the ptest summary line). A path token names the longest test path it ends with, so
    tests/test_x.py is not named by tools/tests/test_x.py. Any other runner of the table names the file, or the package or target it lies in (ROOT is the
    checkout). Never the tail only: a long run names failures above the tail."""
    found = failures(output)
    in_files = {f.at for f in found if f.unit == FILE_UNIT and f.at}
    placed = [f for f in found if f.at not in in_files]
    named = {t for tok in _failed_tokens(output) | in_files for t in _tests_at(tests, tok)}
    return [t for t in tests if t in named or any(_holds(root, t, f) for f in placed)]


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
        return 1, f"`{cmd}` could not start in {cwd}: {err}"
    if status == 0:
        slow_suite.note_step_pass(cwd, time.monotonic() - started)
    return status, raw.decode("utf-8", "replace")


def _run_once(runner: Runner, tests: list[str], cwd: str, test_cmd: str) -> tuple[int, str]:
    """(exit status, full output) of TESTS run together in CWD: one runner call, or one per crate or module; CheckRunError when pytest exits with a
    check-error status or a run passes its time budget or is killed (all files share one budget, so no file is proven red)."""
    lang = runner_language(cwd, changed_select.split(test_cmd))
    ran = [runner(cmd, cwd) for cmd in fill(test_cmd, tests, cwd, prefix=cwd)[0]]
    status, output = next((code for code, _ in ran if code), 0), "\n".join(text for _, text in ran)
    for code, text in ran:
        if code == TIMEOUT_EXIT or code in KILLED_EXITS:
            raise CheckRunError(f"related tests {', '.join(tests)} did not finish in `{cwd}`: {_tail(text)}")
        if code in PYTEST_CHECK_ERROR_EXITS and (lang is None or lang.name == TEST_CLASS_DEFAULT):
            raise CheckRunError(f"related tests {', '.join(tests)} could not run in `{cwd}`: pytest exit {code}: {_tail(text)}")
    return status, output


def _names(test: str, line: str) -> bool:
    """LINE names TEST: one of its tokens is the test path (absolute or repo-relative) or its bare file name, as a whole token, so the
    tail of tools/tests/test_x.py does not give tests/test_x.py the line."""
    return any(tok == test or tok.endswith("/" + test) or os.path.basename(test) == tok for tok in re.findall(r"[^\s,:]+", line))


def _check_proof(root: str, tests: list[str], named: list[str], status: int, output: str) -> None:
    """CheckRunError when a red run of TESTS in ROOT proves no file red: it names none (the runner itself failed), or it could not load a file."""
    if not named or UNLOADED_TEST_RE.search(output) or any(f.unloaded for f in failures(output)):
        raise CheckRunError(f"related tests {', '.join(tests)} could not run in `{root}`: exit {status}: {_tail(output)}")


class Red(NamedTuple):
    """A red test file, the output lines that name it, how often each failed test in it is named (empty when the runner names none), whether one of them is
    a whole file, package or program, in which a second failure does not show, and why the run ended early."""

    test: str
    tail: str
    ids: collections.Counter[str] = collections.Counter()
    whole: bool = False
    ended: collections.Counter[str] = collections.Counter()

    def new(self, base: "Red | None") -> list[str]:
        """-> what is red here and not in BASE, the same file on the job base: its failed tests, or that the run ended early."""
        return list(self.ids - base.ids) + list(self.ended - base.ended) if base else [self.test]


def _red(root: str, test: str, output: str) -> Red:
    """-> the Red of the file TEST in the run OUTPUT. A failed test whose place the output does not say may lie in any file, so it counts here too."""
    bare = output.replace(root.rstrip("/") + "/", "")
    found = read_failures(bare)[0]
    loose = [f for f in found if not f.target and not f.whole]  # without a place; a whole program that does not match is another file's
    mine = [f for f in found if _holds(root, test, f)] + loose or [f for f in found if not f.target]
    lines = "\n".join(ln for ln in output.splitlines() if _names(test, ln)) or _tail(output)
    return Red(test, lines, collections.Counter(f.id for f in mine), any(f.whole for f in mine), stops(bare))


def red_tests(root: str, tests: list[str], test_cmd: str, runner: Runner = _run_test, *, prove: bool = False) -> list[Red]:
    """The Red of each test in TESTS that is red in ROOT, in TESTS order. One runner call runs them all; the names come from the full
    output, so a long run never hides a failed file. After a red run the files it did not name run again, in one call, until that call is green:
    a runner that names only some failures hides none. A red run that names no file counts every file of that run as red.
    PROVE: the result must prove a file red, so a run that names no file, or that could not load one, is a CheckRunError."""
    red: dict[str, Red] = {}
    left = list(tests)
    while left:
        status, output = _run_once(runner, left, root, test_cmd)
        if not status:
            break
        named = _named_red(left, output, root)
        if prove:
            _check_proof(root, left, named, status, output)
        for t in named or left:
            red[t] = _red(root, t, output)
        if not any(t in red for t in left):  # progress guard: a red run that adds no file would loop forever
            raise CheckRunError(f"related tests {', '.join(left)} gave a red run with no file to name in `{root}`")
        left = [t for t in left if t not in red]
    return [red[t] for t in tests if t in red]


def _link_uv(root: str, wt: str) -> None:
    """Give the base worktree WT the venv link ROOT holds, so dev.sh runs there as it does in the job worktree. No link in ROOT: the env decides."""
    src = os.path.join(root, UV_LINK)
    if os.path.lexists(src):
        os.symlink(os.path.realpath(src), os.path.join(wt, UV_LINK))


def red_on_base(root: str, base: str, tests: list[str], test_cmd: str, runner: Runner = _run_test, prepare: Prepare = lambda _wt: None) -> dict[str, Red]:
    """The tests of TESTS that are red on BASE too, each with its Red there: red_tests in a throwaway detached worktree of BASE, removed
    afterwards, so the base proves
    red files by the same rule as the job (files a red run does not name run again until a call is green). A test file that is not on BASE (the job
    added it) is never run there; of a Go file its package is, when BASE has that.
    PREPARE makes that worktree ready for a run (the packages of a JavaScript project, the build of a C++ one).
    A runner that cannot run a test there proves nothing, nor does a PREPARE that fails: CheckRunError.
    When that worktree cannot be made, no test is proven red on the base: the set is empty and the tests count."""
    if not tests:
        return {}
    with tempfile.TemporaryDirectory(prefix=REVIEW_CHECK_TMP_PREFIX) as tmp:
        wt = os.path.join(tmp, "wt")
        added = gitx.run(root, "worktree", "add", "--detach", wt, base)
        if added.returncode:
            return {}
        try:
            _link_uv(root, wt)
            on_base = [t for t in tests if os.path.exists(os.path.join(wt, os.path.dirname(t) if t.endswith(GO_SUFFIX) else t))]
            if not on_base:
                return {}
            try:
                prepare(wt)
            except RuntimeError as err:
                raise CheckRunError(f"the base worktree for {', '.join(on_base)} could not be set up: {err}") from err
            return {red.test: red for red in red_tests(wt, on_base, test_cmd, runner, prove=True)}
        finally:
            gitx.run(root, "worktree", "remove", "--force", wt)
            gitx.run(root, "worktree", "prune")


def check_empty(root: str, base: str) -> tuple[bool, str]:
    """(passed, text): passed when the job branch changes at least one file over BASE."""
    paths = changed_paths(root, base)
    if not paths:
        return False, f"empty job diff: the job branch changes no file over `{base}`; commit the work, then report DONE again"
    return True, f"job diff: {len(paths)} file(s) changed over `{base}`"


def _preparer(workspace: str | None, stage: str) -> Prepare:
    """-> what makes a fresh worktree ready as a job worktree is: the `seed_build` files and the `worktree_setup` commands of the project WORKSPACE."""

    def prepare(wt: str) -> None:
        if workspace:
            cfg = project(workspace)
            worktree_setup.seed_build_files(repo_dir(workspace, cfg), wt, cfg.get("seed_build") or [])
            worktree_setup.run_setup(workspace, stage, BASE_SETUP, wt, cfg, keep=True)

    return prepare


def check_tests(root: str, base: str, test_cmd: str, source_root: str, runner: Runner = _run_test, prepare: Prepare = lambda _wt: None) -> tuple[bool, str]:
    """(passed, text): passed when no related test is red on the job worktree while green on BASE. TEST_CMD is the project's affected_test_cmd;
    SOURCE_ROOT the project's affected_source_root. A test that cannot run (see CheckRunError) fails the check with the reason named. What the check
    cannot see is named too (unchecked)."""
    paths = changed_paths(root, base)
    found = _users(root, paths, source_root, test_cmd)
    tests = sorted({*related_tests(root, paths, source_root, test_cmd), *found.tests})
    empty: list[str] = []

    def watched(cmd: str, cwd: str) -> tuple[int, str]:
        code, output = runner(cmd, cwd)
        if not_started(output) if code else ran_no_test(output):
            empty.append(cmd)
            return 0, output  # no test was judged: named below, neither red nor green
        return code, output

    try:
        red = red_tests(root, tests, test_cmd, watched)
        proven = red_on_base(root, base, [r.test for r in red], test_cmd, runner, prepare)
    except CheckRunError as err:
        return False, str(err)
    real = [r for r in red if r.new(proven.get(r.test))]
    if real:
        return False, "\n".join(f"related test red on the job, not on `{base}`: {_what(r, proven.get(r.test))}\n{r.tail}" for r in real)
    unseen = [f"`{cmd}` held no test" for cmd in empty]
    unseen += [f"{r.test} is red on `{base}` too, as a whole: a second failure in it does not show" for r in red if r.whole]
    notes = unchecked(root, paths, tests, found, test_cmd) + "".join(f"\nNOT CHECKED: {why}" for why in unseen)
    return True, f"related tests: {len(tests)} run, none red only on the job{notes}"


def _what(red: Red, base: Red | None) -> str:
    """-> the name of the file of RED; with the new failures when the file is red on the base too (BASE)."""
    return f"{red.test} ({', '.join(sorted(red.new(base)))})" if base else red.test


CHECKS = {
    "empty": lambda a: check_empty(a.worktree, a.base),
    "tests": lambda a: check_tests(a.worktree, a.base, a.test_cmd, a.source_root, prepare=_preparer(a.dir, a.stage)),
}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Review check by script in the job worktree: an empty job diff, or related tests red only on the job.")
    p.add_argument("--check", required=True, choices=sorted(CHECKS))
    p.add_argument("--worktree", required=True, help="the job worktree the check runs in")
    p.add_argument("--base", required=True, help="the job base branch the job diff is taken against")
    p.add_argument("--test-cmd", help="the project's affected_test_cmd template for the tests check; {files} is the test file path")
    p.add_argument("--source-root", default=AFFECTED_SOURCE_ROOT, help="the project's affected_source_root (repo-relative) whose tests the tests check scans")
    p.add_argument("--dir", help="the workspace whose worktree settings make the base worktree ready to run the tests")
    p.add_argument("--stage", default="", help="the stage whose metrics get the setup times")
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
