"""The end-to-end rule: a task whose Predicted paths match an `e2e_globs` glob (pipeline.json) is end-to-end. Its Goal or Done that says mock, stub or fake needs a `Mock of: <path> <symbol>` line naming a consumer path that exists in the repo or is predicted by the task or a dependency (`e2e-mock:`, a warning). It needs one `e2e_harness` file that exists or is predicted by the task or a dependency (`e2e-harness:`, a warning). No `e2e_globs` setting, or a task that is not end-to-end: no check. No `e2e_harness` setting: no harness check."""

import fnmatch
import os
import re

from .configuration import (
    COVERS_MOCK,
    E2E_GLOBS_KEY,
    E2E_HARNESS_KEY,
    E2E_HARNESS_PREFIX,
    E2E_MOCK_PREFIX,
    MOCK_OF_FIELD,
    MOCK_WORD_RE,
    project,
)
from .plan_check_task import workspace
from .plan_files import task_paths
from .task_text import declared, field, lines
from .util import read_text

MOCK_RE = re.compile(MOCK_WORD_RE, re.IGNORECASE)


def says_mock(text) -> bool:
    """-> True when TEXT's Covers header names `mock`, or, without a valid header, when its Goal or Done says mock, stub or fake (MOCK_WORD_RE)."""
    decided = declared(text, COVERS_MOCK)
    if decided is not None:
        return decided
    return bool(MOCK_RE.search(" ".join(value for _, value in lines(text, "Goal", "Done"))))


MOCK_OF_WORDS = 2  # a path and a symbol


def _mock_consumers(text) -> list[tuple[str, str]]:
    """-> (path, symbol) of each `Mock of:` line of TEXT that holds exactly two words, backticks stripped."""
    split = (value.split() for value in field(text, MOCK_OF_FIELD))
    return [(words[0].strip("`"), words[1].strip("`")) for words in split if len(words) == MOCK_OF_WORDS]


def _is_end_to_end(paths, globs) -> bool:
    """-> True when one of PATHS matches one of GLOBS."""
    return any(fnmatch.fnmatchcase(p, g) for p in paths for g in globs)


def _reachable(repo, path, known) -> bool:
    """-> True when PATH exists in REPO or is one of KNOWN (the task's and its dependencies' predicted paths)."""
    return path in known or os.path.exists(os.path.join(repo, path))


def _mock_problem(tid, text, repo, known) -> str | None:
    """-> an `e2e-mock:` warning when TEXT of end-to-end task TID says mock but names no reachable consumer; None otherwise."""
    if not says_mock(text):
        return None
    if any(_reachable(repo, path, known) for path, _ in _mock_consumers(text)):
        return None
    return f"{E2E_MOCK_PREFIX} {tid}: end-to-end task says mock, stub or fake: add `{MOCK_OF_FIELD}: <path> <symbol>` naming the consumer, a path that exists or is predicted by it or a dependency"


def _harness_problem(tid, harness, repo, known) -> str | None:
    """-> an `e2e-harness:` warning when no HARNESS file is reachable from the end-to-end task TID; None otherwise."""
    if not harness or any(_reachable(repo, path, known) for path in harness):
        return None
    return f"{E2E_HARNESS_PREFIX} {tid}: end-to-end task has no e2e harness: predict one of `{E2E_HARNESS_KEY}` ({', '.join(harness)}) or depend on the task that does"


def check_e2e(d, ents, repo) -> list[str]:
    """`e2e-mock:` and `e2e-harness:` warnings for the end-to-end tasks of ENTS (their Predicted paths match `e2e_globs`); none without that setting."""
    cfg = project(workspace(d))
    globs = cfg.get(E2E_GLOBS_KEY) or []
    if not globs:
        return []
    harness = cfg.get(E2E_HARNESS_KEY) or []
    paths = {e["id"]: task_paths(d, e["id"]) for e in ents}
    probs = []
    for e in ents:
        tid = e["id"]
        if not _is_end_to_end(paths[tid], globs):
            continue
        known = set(paths[tid]).union(*(paths.get(dep, []) for dep in e["depends"]))
        text = read_text(os.path.join(d, tid + ".md"))
        probs += [p for p in (_mock_problem(tid, text, repo, known), _harness_problem(tid, harness, repo, known)) if p]
    return probs
