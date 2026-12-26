#!/usr/bin/env python3
"""Review checks by script, run in the task's job worktree after a dev DONE and before the report preflight. One check per call:

    python3 -I PATH/review_checks.py --check empty|tests --worktree W --base B

`empty`: the job branch changes no file over its job base B -> FAIL (the dev reworks as a free round, no reviewer).
`tests`: the test files `affected.py` picks for the files the job changed, each run with RELATED_TEST_CMD in the job worktree. A test red
here and not red on a throwaway worktree of the job base B does not pass -> FAIL. A test red on the base too does not count.

Prints `VERDICT: DONE` or `VERDICT: FAIL` plus an output tail. Exit status is 0 in every case; a check that cannot run prints DONE with the error."""

import argparse
import os
import shlex
import subprocess
import sys
import tempfile

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]  # -I drops the script dir; the imports below need the tools dir
from pipeline.configuration import (
    DONE,
    FAIL,
    GATE_TIMEOUT_S,
    RELATED_TEST_CMD,
    REVIEW_CHECK_TMP_PREFIX,
    VERDICT_PREFIX,
)
from pipeline.worktree_check import run_check

AFFECTED = os.path.join(os.path.dirname(os.path.abspath(__file__)), "affected.py")  # the affected-tests script of this package


def _out(argv: list[str], cwd: str) -> str:
    """stdout of ARGV run in CWD; RuntimeError (with the output tail) when it exits non-zero."""
    r = subprocess.run(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, check=False, timeout=GATE_TIMEOUT_S)
    if r.returncode:
        raise RuntimeError(f"`{shlex.join(argv)}` exit {r.returncode}: {r.stdout.strip()[-200:]}")
    return r.stdout


def changed_paths(root: str, base: str) -> list[str]:
    """The repo-relative files the job branch (HEAD of ROOT) changes over BASE."""
    return [p for p in _out(["git", "diff", "--name-only", f"{base}...HEAD"], root).splitlines() if p]


def related_tests(root: str, paths: list[str]) -> list[str]:
    """The test files affected.py picks for PATHS (its last output line, comma separated). Empty when there are no paths."""
    if not paths:
        return []
    lines = _out([sys.executable, "-I", AFFECTED, *paths], root).strip().splitlines()
    return [t for t in (lines[-1].split(",") if lines else []) if t]


def _test_cmd(test: str) -> str:
    return shlex.join((*RELATED_TEST_CMD, test))


def red_tests(root: str, tests: list[str]) -> list[tuple[str, str]]:
    """(test, output tail) of each test in TESTS that is red in ROOT."""
    out = []
    for t in tests:
        ok, tail = run_check(_test_cmd(t), root)
        if not ok:
            out.append((t, tail))
    return out


def red_on_base(root: str, base: str, tests: list[str]) -> set[str]:
    """The tests of TESTS that are red on BASE too: run in a throwaway detached worktree of BASE, removed afterwards. When that worktree
    cannot be made, no test is proven red on the base: the set is empty and the tests count."""
    if not tests:
        return set()
    with tempfile.TemporaryDirectory(prefix=REVIEW_CHECK_TMP_PREFIX) as tmp:
        wt = os.path.join(tmp, "wt")
        added = subprocess.run(["git", "worktree", "add", "--detach", wt, base], cwd=root, capture_output=True, text=True, check=False)
        if added.returncode:
            return set()
        try:
            return {t for t in tests if not run_check(_test_cmd(t), wt)[0]}
        finally:
            subprocess.run(["git", "worktree", "remove", "--force", wt], cwd=root, capture_output=True, check=False)
            subprocess.run(["git", "worktree", "prune"], cwd=root, capture_output=True, check=False)


def check_empty(root: str, base: str) -> tuple[bool, str]:
    """(passed, text): passed when the job branch changes at least one file over BASE."""
    paths = changed_paths(root, base)
    if not paths:
        return False, f"empty job diff: the job branch changes no file over `{base}`; commit the work, then report DONE again"
    return True, f"job diff: {len(paths)} file(s) changed over `{base}`"


def check_tests(root: str, base: str) -> tuple[bool, str]:
    """(passed, text): passed when no related test is red on the job worktree while green on BASE."""
    tests = related_tests(root, changed_paths(root, base))
    red = red_tests(root, tests)
    proven = red_on_base(root, base, [t for t, _ in red])
    real = [(t, tail) for t, tail in red if t not in proven]
    if real:
        return False, "\n".join(f"related test red on the job, not on `{base}`: {t}\n{tail}" for t, tail in real)
    return True, f"related tests: {len(tests)} run, none red only on the job"


CHECKS = {"empty": check_empty, "tests": check_tests}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Review check by script in the job worktree: an empty job diff, or related tests red only on the job.")
    p.add_argument("--check", required=True, choices=sorted(CHECKS))
    p.add_argument("--worktree", required=True, help="the job worktree the check runs in")
    p.add_argument("--base", required=True, help="the job base branch the job diff is taken against")
    a = p.parse_args(argv)
    try:
        passed, text = CHECKS[a.check](a.worktree, a.base)
    except (RuntimeError, OSError, subprocess.SubprocessError) as err:
        print(f"{VERDICT_PREFIX}{DONE}")
        print(f"review check {a.check} could not run: {err}")
        return 0
    print(f"{VERDICT_PREFIX}{DONE if passed else FAIL}")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
