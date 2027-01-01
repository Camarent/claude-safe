"""plan_check rules on a `Test:` line's pytest parts: `-m EXPR` selects no test (the run is empty and the dev stops BLOCKED);
a browser test file runs without `-m browser` or the build."""

import os
import re
import subprocess
from collections.abc import Callable

from .configuration import (
    MARKER_COLLECT_ARGV,
    MARKER_COLLECT_TIMEOUT_S,
    MARKER_EMPTY_EXIT,
    MARKER_EMPTY_PREFIX,
    MARKER_NO_PYTEST_RE,
    MARKER_NODE_SEP,
    MARKER_OPT,
)
from .configuration.planning_testcmd import BROWSER_EXPR_RE, BROWSER_MARK_RE, BROWSER_MARKER, BROWSER_MARKER_PREFIX
from .plan_testcmd import test_values
from .pytest_words import marker_runs, pytest_parts
from .util import read_text


class PytestUnavailableError(RuntimeError):
    """The collect interpreter has no pytest module: the part cannot be checked here, so it is skipped, not reported."""


def collect_count(argv: list[str], cwd: str) -> int:
    """-> the number of tests `argv` (a pytest --collect-only run) lists, run in `cwd`. Raises PytestUnavailableError when the interpreter has no pytest, RuntimeError when pytest fails for a reason other than no tests."""
    done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, check=False, timeout=MARKER_COLLECT_TIMEOUT_S)
    if done.returncode == 1 and re.search(MARKER_NO_PYTEST_RE, done.stderr.strip()):
        raise PytestUnavailableError(done.stderr.strip()[-200:])
    if done.returncode not in (0, MARKER_EMPTY_EXIT):
        raise RuntimeError(f"pytest exit {done.returncode}: {done.stderr.strip()[-200:]}")
    return sum(1 for line in done.stdout.splitlines() if MARKER_NODE_SEP in line)


def check_empty_marker(d: str, tid: str, workspace: str, collect: Callable[[list[str], str], int] = collect_count) -> list[str]:
    """`marker-empty:` error for one task: a pytest `-m EXPR` part of its `Test:` line collects zero tests. `collect` (argv, cwd -> count) is the injected pytest run; a part with no `-m` is never collected, nor is one that names a file not in the workspace yet (the task creates it)."""
    probs: list[str] = []
    for value in test_values(read_text(os.path.join(d, tid + ".md"))):
        for expr, files in marker_runs(value):
            if not all(os.path.isfile(os.path.join(workspace, f)) for f in files):
                continue
            where = " ".join(files) or "the project's default test paths"
            try:
                n = collect([*MARKER_COLLECT_ARGV, MARKER_OPT, expr, *files], workspace)
            except PytestUnavailableError:
                continue
            except (OSError, subprocess.TimeoutExpired, RuntimeError) as err:
                probs.append(f"{MARKER_EMPTY_PREFIX} {tid}: cannot collect the tests of `-m {expr}` in {where}: {err}")
                continue
            if n == 0:
                probs.append(f"{MARKER_EMPTY_PREFIX} {tid}: Test selects no test: `-m {expr}` matches zero tests in {where}; fix the expression")
    return probs


def _holds_browser_mark(path: str) -> bool:
    """-> True when `path` is an existing file that marks a test with the browser marker."""
    return os.path.isfile(path) and re.search(BROWSER_MARK_RE, read_text(path)) is not None


def check_browser_marker(d: str, tid: str, workspace: str) -> list[str]:
    """`marker-browser:` error for one task: a pytest part of its `Test:` line runs a browser test file
    (a `.py` file of the workspace that holds the browser mark) with no `-m` expression naming `browser`."""
    probs: list[str] = []
    for value in test_values(read_text(os.path.join(d, tid + ".md"))):
        for expr, files in pytest_parts(value):
            found = [f for f in files if _holds_browser_mark(os.path.join(workspace, f))]
            if not found:
                continue
            if expr is None or not re.search(BROWSER_EXPR_RE, expr):
                given = "no `-m` expression" if expr is None else f"`-m {expr}`"
                probs.append(f"{BROWSER_MARKER_PREFIX} {tid}: Test runs the browser test {' '.join(found)} with {given}: select it with `-m {BROWSER_MARKER}`")
    return probs
