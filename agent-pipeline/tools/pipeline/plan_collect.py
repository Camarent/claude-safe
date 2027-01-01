"""plan_check rule: a `Test:` line that runs pytest selects zero tests. The line runs once more with the collect flag (PYTEST_COLLECT_FLAG), so no test runs; pytest exits PYTEST_NO_TESTS_EXIT when it collects none, and the dev's run would be empty."""

import os
import shlex
import subprocess

from .configuration import (
    DRYRUN_SHELL,
    PYTEST_COLLECT_FLAG,
    PYTEST_COLLECT_TIMEOUT_S,
    PYTEST_NAME,
    PYTEST_NO_TESTS_EXIT,
)
from .plan_files import paths_in
from .plan_testcmd import test_values
from .plan_testrun import may_select_new
from .shellwords import split_commands
from .util import read_text, strip_qrun_prefix


def _is_pytest(part) -> bool:
    """True when one shell command of a Test: line runs pytest: its first token has basename PYTEST_NAME (`.venv/bin/pytest`), or `-m PYTEST_NAME` follows the first token (`python3 -m pytest`). The qrun prefix does not count, nor does a pytest word in the arguments."""
    try:
        toks = shlex.split(strip_qrun_prefix(part))
    except ValueError:
        return False
    if not toks:
        return False
    if os.path.basename(toks[0]) == PYTEST_NAME:
        return True
    return any(a == "-m" and b == PYTEST_NAME for a, b in zip(toks[1:], toks[2:], strict=False))


def _collect_code(part, repo):
    """-> the exit code of `part` with PYTEST_COLLECT_FLAG added, run by the shell in REPO; None when it timed out. The shell runs plan-file text at plan-check time, the same trust as the DRYRUN_SHELL dry run of Test lines."""
    try:
        r = subprocess.run(
            [*DRYRUN_SHELL, f"{part} {PYTEST_COLLECT_FLAG}"],
            cwd=repo,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=PYTEST_COLLECT_TIMEOUT_S,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return None
    return r.returncode


def collect_problems(d, tid, repo) -> list[str]:
    """Problems for one task file: a pytest command in its `Test:` line that collects no test (exit PYTEST_NO_TESTS_EXIT). Other Test: commands are skipped; a pytest command with no repo checkout at REPO is a problem."""
    text = read_text(os.path.join(d, tid + ".md"))
    probs = []
    for value in test_values(text):
        for part in split_commands(value.replace("`", " ")):
            if not _is_pytest(part):
                continue
            if not os.path.isdir(repo):
                probs.append(f"{tid}: Test line runs `{part.strip()}` but repo checkout {repo} is missing: cannot collect it")
                continue
            if _collect_code(part, repo) == PYTEST_NO_TESTS_EXIT and not may_select_new(part, paths_in(text)):
                probs.append(f"{tid}: Test line runs `{part.strip()}` and selects zero tests (pytest collects none): fix the selector or the marker")
    return probs
