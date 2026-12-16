"""plan check: the `Affected tests:` line of a task must name every test file that imports a module of its Predicted paths.

The list is the one affected.importers prints over AFFECTED_SOURCE_ROOT; expected_tests is the line builder cli_plan uses when no --affected is given, so the planner and the check read one list. A missing importer is an `affected-set:` warning (never fails a check). A task with no code path gives nothing.

The project's runner decides which files it can run: when its `affected_test_cmd` runs ptest, the tests dir is flat and a file in a sub-folder is neither expected nor accepted (`affected-entry:` error).
"""

import os

from . import affected
from .configuration import (
    AFFECTED_ENTRY_PREFIX,
    AFFECTED_SOURCE_ROOT,
    AFFECTED_TEST_CMD_KEY,
    SNAPSHOT_MARKERS,
    SNAPSHOT_MARKERS_KEY,
    SNAPSHOT_SUFFIXES,
    SNAPSHOT_SUFFIXES_KEY,
    project,
)
from .plan_files import paths_in, task_affected_tests
from .plan_ptest import runs_ptest
from .util import read_text


def flat_tests(repo) -> bool:
    """-> True when the project's `affected_test_cmd` runs ptest, which reads only the flat tests dir (no sub-folder file)."""
    cmd = project(repo).get(AFFECTED_TEST_CMD_KEY)
    return isinstance(cmd, str) and runs_ptest(cmd)


def _project_list(cfg, key, default) -> tuple[str, ...]:
    """-> the list under KEY of the project settings CFG, DEFAULT when it holds no list there."""
    value = cfg.get(key)
    return tuple(value) if isinstance(value, list) else default


def expected_tests(repo, paths) -> list[str]:
    """-> the test files under repo that import a module of PATHS (repo-relative), sorted, plus the snapshot tests of PATHS' markup files; the `Affected tests:` value the planner writes."""
    root = os.path.join(repo, AFFECTED_SOURCE_ROOT)
    cfg = project(repo)
    return affected.importers(
        [os.path.join(repo, p) for p in paths],
        os.path.join(root, "tests"),
        root,
        recursive=not flat_tests(repo),
        suffixes=_project_list(cfg, SNAPSHOT_SUFFIXES_KEY, SNAPSHOT_SUFFIXES),
        markers=_project_list(cfg, SNAPSHOT_MARKERS_KEY, SNAPSHOT_MARKERS),
    )


def _listed_items(text) -> list[str]:
    """-> the first word of each comma item of the task's `Affected tests:` line, as written."""
    items = []
    for item in task_affected_tests(text).split(","):
        words = item.replace("`", " ").split()
        if words:
            items.append(words[0])
    return items


def _listed(text) -> set[str]:
    """-> every name the task's `Affected tests:` line lists, as written and by its bare file name."""
    names: set[str] = set()
    for word in _listed_items(text):
        names.update((word, os.path.basename(word)))
    return names


def check_affected_set(d, tid, repo) -> list[str]:
    """`affected-set:` warning naming each test file that expected_tests lists for the task's Predicted paths and its `Affected tests:` line lacks; `affected-entry:` error naming each listed test a flat runner cannot run; [] when both hold."""
    text = read_text(os.path.join(d, tid + ".md"))
    predicted = [p.rstrip("/") for p in paths_in(text)]
    if not predicted:
        return []
    probs = []
    if flat_tests(repo):
        flat_dir = os.path.normpath(os.path.join(AFFECTED_SOURCE_ROOT, "tests"))
        probs += [
            f"{AFFECTED_ENTRY_PREFIX} {tid}: Affected tests lists {word}, which the project runner cannot run (its affected_test_cmd runs ptest, which reads only the flat tests folder): drop it or move it there"
            for word in _listed_items(text)
            if os.path.dirname(os.path.normpath(word)) not in ("", flat_dir)
        ]
    listed = _listed(text)
    missing = [t for t in expected_tests(repo, predicted) if t not in listed and os.path.basename(t) not in listed]
    if missing:
        probs.append(
            f"affected-set: {tid}: Affected tests line lacks {', '.join(missing)}: each imports a module of its Predicted paths (list them, or run affected.py on the paths)"
        )
    return probs
