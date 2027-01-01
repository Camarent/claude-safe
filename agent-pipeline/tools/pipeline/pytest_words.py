"""The pytest words of a Test: line part: the arguments after the pytest command word, the `-m EXPR` marker of each part,
and the test files it names. Shared by plan_marker_select (plan checks) and changed_select (testrun).
A leaf module: it imports only configuration and shellwords."""

import shlex
from collections.abc import Sequence

from .configuration import (
    MARKER_MODULE_OPT,
    MARKER_NODE_SEP,
    MARKER_OPT,
    MARKER_PYTEST_PATH_SUFFIXES,
    MARKER_PYTEST_WORDS,
    MARKER_TEST_FILE_SUFFIX,
    MARKER_VALUE_OPTS,
)
from .shellwords import split_commands


def _pytest_args(toks: Sequence[str]) -> list[str] | None:
    """-> the tokens after the pytest command word, None when the command is not pytest."""
    words = [i for i, tok in enumerate(toks) if tok in MARKER_PYTEST_WORDS or tok.endswith(MARKER_PYTEST_PATH_SUFFIXES)]
    # `python -m pytest` is the command wherever it stands; else the first pytest word that no option takes as its value
    at = next((i for i in words if i > 0 and toks[i - 1] == MARKER_MODULE_OPT), None)
    if at is None:
        at = next((i for i in words if i == 0 or toks[i - 1] not in MARKER_VALUE_OPTS), None)
    return None if at is None else list(toks[at + 1 :])


def pytest_parts(line: str) -> list[tuple[str | None, list[str]]]:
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


def marker_runs(line: str) -> list[tuple[str, list[str]]]:
    """-> (EXPR, test files) for each pytest part of the Test: line that passes `-m EXPR`. An empty EXPR (`-m ""`) selects every test."""
    return [(expr, files) for expr, files in pytest_parts(line) if expr is not None]
