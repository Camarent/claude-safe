"""plan_check rules on a `Test:` line's pytest parts: `-m EXPR` selects no test (the run is empty and the dev stops BLOCKED);
a browser test file runs without `-m browser` or the build."""

import os
import re
import shlex
import subprocess
from collections.abc import Callable, Sequence

from .configuration import (
    MARKER_COLLECT_ARGV,
    MARKER_COLLECT_TIMEOUT_S,
    MARKER_EMPTY_EXIT,
    MARKER_EMPTY_PREFIX,
    MARKER_NO_PYTEST_RE,
    MARKER_NODE_SEP,
    MARKER_OPT,
    MARKER_PYTEST_PATH_SUFFIXES,
    MARKER_PYTEST_WORDS,
    MARKER_TEST_FILE_SUFFIX,
)
from .configuration.planning_testcmd import BROWSER_EXPR_RE, BROWSER_IMPORT_RE, BROWSER_MARK_RE, BROWSER_MARKER, BROWSER_MARKER_PREFIX, BROWSER_RUN_RE
from .lang_tests import is_test_file
from .plan_testcmd import test_values
from .shellwords import split_commands
from .util import read_text


class PytestUnavailableError(RuntimeError):
    """The collect interpreter has no pytest module: the part cannot be checked here, so it is skipped, not reported."""


def _pytest_args(toks: Sequence[str]) -> list[str] | None:
    """-> the tokens after the pytest command word, None when the command is not pytest."""
    for i, tok in enumerate(toks):
        valued_by_option = i > 0 and toks[i - 1].startswith("-") and toks[i - 1] != MARKER_OPT  # `--with pytest`: the word is an option's value
        if (tok in MARKER_PYTEST_WORDS or tok.endswith(MARKER_PYTEST_PATH_SUFFIXES)) and not valued_by_option:
            return list(toks[i + 1 :])
    return None


def _pytest_parts(line: str) -> list[tuple[str | None, list[str]]]:
    """-> (EXPR or None, test files) for each pytest part of the Test: line.
    EXPR is None when the part passes no `-m`; the files are the `.py` words of that part."""
    parts: list[tuple[str | None, list[str]]] = []
    for part in split_commands(line.replace("`", " "), amp=False, newline=False):
        try:
            toks = shlex.split(part)
        except ValueError:
            continue
        args = _pytest_args(toks)
        if args is None:
            continue
        at = next((j for j, a in enumerate(args) if a == MARKER_OPT or (a.startswith(MARKER_OPT) and not a.startswith("--"))), None)
        expr = None
        if at is not None:
            attached = args[at][len(MARKER_OPT) :]  # `-mEXPR`: the expression is glued to the option
            expr = attached or (args[at + 1] if at + 1 < len(args) else "")
        files = [a.split(MARKER_NODE_SEP)[0] for a in args if a.endswith(MARKER_TEST_FILE_SUFFIX) or MARKER_NODE_SEP in a]
        parts.append((expr, files))
    return parts


def _marker_runs(line: str) -> list[tuple[str, list[str]]]:
    """-> (EXPR, test files) for each pytest part of the Test: line that passes `-m EXPR`."""
    return [(expr, files) for expr, files in _pytest_parts(line) if expr is not None]


def collect_count(argv: list[str], cwd: str) -> int:
    """-> the number of tests `argv` (a pytest --collect-only run) lists, run in `cwd`. Raises PytestUnavailableError when the interpreter has no pytest, RuntimeError when pytest fails for a reason other than no tests."""
    done = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, check=False, timeout=MARKER_COLLECT_TIMEOUT_S)
    if done.returncode == 1 and re.search(MARKER_NO_PYTEST_RE, done.stderr.strip()):
        raise PytestUnavailableError(done.stderr.strip()[-200:])
    if done.returncode not in (0, MARKER_EMPTY_EXIT):
        raise RuntimeError(f"pytest exit {done.returncode}: {done.stderr.strip()[-200:]}")
    return sum(1 for line in done.stdout.splitlines() if MARKER_NODE_SEP in line)


def check_empty_marker(d: str, tid: str, workspace: str, collect: Callable[[list[str], str], int] = collect_count) -> list[str]:
    """`marker-empty:` error for one task: a pytest `-m EXPR` part of its `Test:` line collects zero tests. `collect` (argv, cwd -> count) is the injected pytest run; a part with no `-m` is never collected."""
    probs: list[str] = []
    for value in test_values(read_text(os.path.join(d, tid + ".md"))):
        for expr, files in _marker_runs(value):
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


def _other_browser_runs(line: str, workspace: str) -> list[str]:
    """-> what the Test: LINE runs in a browser with another runner than pytest: the test files of WORKSPACE that import a browser driver, else the command."""
    words = [w.strip("`'\"") for w in line.split()]
    files = [w for w in words if is_test_file(w) and not w.endswith(".py") and os.path.isfile(os.path.join(workspace, w))]
    found = [f for f in files if re.search(BROWSER_IMPORT_RE, read_text(os.path.join(workspace, f)))]
    return found or ([m[0]] if (m := re.search(BROWSER_RUN_RE, line)) else [])


def check_browser_marker(d: str, tid: str, workspace: str, build: str | None = None) -> list[str]:
    """`marker-browser:` error for one task: a pytest part of its `Test:` line runs a browser test file
    (a `.py` file of the workspace that holds the browser mark) with no `-m` expression naming `browser`,
    or `build` (the project's `webtest_build` command, None when unset) is set and the Test: line does not hold it.
    The build rule holds for the browser tests of any other runner too (_other_browser_runs)."""
    probs: list[str] = []
    for value in test_values(read_text(os.path.join(d, tid + ".md"))):
        browser_files: list[str] = []
        for expr, files in _pytest_parts(value):
            found = [f for f in files if _holds_browser_mark(os.path.join(workspace, f))]
            if not found:
                continue
            browser_files.extend(found)
            if expr is None or not re.search(BROWSER_EXPR_RE, expr):
                given = "no `-m` expression" if expr is None else f"`-m {expr}`"
                probs.append(f"{BROWSER_MARKER_PREFIX} {tid}: Test runs the browser test {' '.join(found)} with {given}: select it with `-m {BROWSER_MARKER}`")
        browser_files.extend(_other_browser_runs(value, workspace))
        if browser_files and build and build not in value:
            probs.append(
                f"{BROWSER_MARKER_PREFIX} {tid}: Test runs the browser test {' '.join(browser_files)} "
                f"without the build `{build}` in its Test: line: run it first"
            )
    return probs
