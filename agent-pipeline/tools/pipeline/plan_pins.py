"""The pins rule: a task that edits a data or setting file must list the test that pins it (`pins:` error)."""

import glob
import os
import re

from . import gitx, task_text, worktree_base
from .configuration import (
    AFFECTED_CODE_EXTS,
    AFFECTED_MAX_TESTS,
    AFFECTED_TEST_DIRS,
    PIN_DATA_DIR,
    PIN_DATA_EXTS,
    PIN_PY_WORDS,
    PINNED_TESTS_FIELD,
    PINS_PREFIX,
    TEST_NAME_RE,
)
from .plan_files import csv, paths_in, set_task_field, task_affected_tests, task_type
from .util import read_text


def is_test_path(path):
    """True for a test file: a TEST_NAME_RE file name, or any file under a `test`/`tests` directory."""
    return bool(re.search(TEST_NAME_RE, os.path.basename(path)) or AFFECTED_TEST_DIRS & set(path.split("/")[:-1]))


def referencing_tests(repo, rels, stem):
    """-> sorted repo-relative test files (TEST_NAME_RE name, or under a `test`/`tests` dir) that mention STEM as a whole word, in REPO and its nested repos."""
    found = set()
    for rel in rels:
        r = os.path.join(repo, rel) if rel else repo
        for f in gitx.try_text(r, "grep", "-l", "-w", "-F", "-e", stem).splitlines():
            full = os.path.join(rel, f)
            if full.endswith(AFFECTED_CODE_EXTS) and is_test_path(full):
                found.add(full)
    return sorted(found)


def _goal_lines(text):
    """The Goal and Done lines of a task file: the only text that may give a .py file its data role."""
    return "\n".join(value for _, value in task_text.lines(text, "Goal", "Done"))


def _pinned_tests(text):
    """-> the test paths named on the `Pinned tests:` line(s) of a task file, comma-separated, backticks dropped."""
    names = (item.strip("` ") for _, value in task_text.lines(text, PINNED_TESTS_FIELD) for item in value.split(","))
    return {name for name in names if name}


def _is_pinnable(p, goal):
    """True for a Predicted path P that is a data or setting file: a data extension, a file under a `configuration` folder, or a .py file that the Goal/Done text names with a whole word of PIN_PY_WORDS."""
    if p.endswith(PIN_DATA_EXTS) or PIN_DATA_DIR in p.split("/")[:-1]:
        return True
    if not p.endswith(".py") or os.path.basename(p) not in goal:
        return False
    low = goal.lower()
    return any(re.search(rf"\b{re.escape(w)}\b", low) for w in PIN_PY_WORDS)


def _file_paths(text):
    """The Predicted paths of a task file that name one file: no directory and no glob entry."""
    return [p for p in paths_in(text) if not p.endswith("/") and not glob.has_magic(p)]


def _pin_requirements(text, repo) -> list[tuple[str, str]]:
    """-> (data path, pinning test) pairs of a task file: each Predicted path that is a data or setting file, with each test file that mentions it. Empty for `Type: report`; a file name more than AFFECTED_MAX_TESTS tests mention is too common and gives nothing."""
    if task_type(text) == "report":
        return []
    paths = _file_paths(text)
    goal = _goal_lines(text)
    pins = [p for p in paths if not is_test_path(p) and _is_pinnable(p, goal)]
    rels = ["", *worktree_base.nested_repos(repo)]
    pairs: list[tuple[str, str]] = []
    for p in pins:
        pinners = referencing_tests(repo, rels, os.path.basename(p))
        if len(pinners) <= AFFECTED_MAX_TESTS:
            pairs.extend((p, t) for t in pinners)
    return pairs


def pinning_tests(text, repo) -> frozenset[str]:
    """-> the test files that a task file's data or setting files need listed (the pins of _pin_requirements), in REPO and its nested repos."""
    return frozenset(t for _, t in _pin_requirements(text, repo))


def with_pins(text, tid, repo) -> str:
    """-> task file TEXT of task TID that lists each test of pinning_tests it does not name yet, under `Pinned tests:` (the check reads it there) and
    `Affected tests:` (so that it runs)."""
    missing = sorted(pinning_tests(text, repo) - set(_file_paths(text)) - _pinned_tests(text))
    if not missing:
        return text
    text = set_task_field(text, tid, "pinned", ", ".join([*sorted(_pinned_tests(text)), *missing]))
    return set_task_field(text, tid, "affected", ", ".join(dict.fromkeys([*csv(task_affected_tests(text)), *missing])))


def check_pinned_tests(d, tid, repo) -> list[str]:
    """`pins:` error: a Predicted path that is a data or setting file is mentioned by a test file that the task does not list in its Predicted paths. Skipped for `Type: report`; a file name more than AFFECTED_MAX_TESTS tests mention is too common and gives nothing."""
    text = read_text(os.path.join(d, tid + ".md"))
    listed = set(_file_paths(text)) | _pinned_tests(text)
    return [
        f"{PINS_PREFIX} {tid}: {t} pins {p} (a data or setting file) but the task does not list {t} under Predicted paths: add it, so the dev runs the test that pins the file"
        for p, t in _pin_requirements(text, repo)
        if t not in listed
    ]
