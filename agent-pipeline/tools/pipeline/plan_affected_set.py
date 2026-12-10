"""plan check: the `Affected tests:` line of a task must name every test file that imports a module of its Predicted paths.

The list is the one affected.importers prints over AFFECTED_SOURCE_ROOT; expected_tests is the line builder cli_plan uses when no --affected is given, so the planner and the check read one list. A missing importer is an `affected-set:` warning (never fails a check). A task with no code path gives nothing.
"""

import os

from . import affected
from .configuration import AFFECTED_SOURCE_ROOT
from .plan_files import paths_in, task_affected_tests
from .util import read_text


def expected_tests(repo, paths) -> list[str]:
    """-> the test files under repo that import a module of PATHS (repo-relative), sorted; the `Affected tests:` value the planner writes."""
    root = os.path.join(repo, AFFECTED_SOURCE_ROOT)
    return affected.importers([os.path.join(repo, p) for p in paths], os.path.join(root, "tests"), root)


def _listed(text) -> set[str]:
    """-> every name the task's `Affected tests:` line lists, as written and by its bare file name."""
    names: set[str] = set()
    for item in task_affected_tests(text).split(","):
        words = item.replace("`", " ").split()
        if words:
            names.update((words[0], os.path.basename(words[0])))
    return names


def check_affected_set(d, tid, repo) -> list[str]:
    """`affected-set:` warning naming each test file that expected_tests lists for the task's Predicted paths and its `Affected tests:` line lacks; [] when the lists agree."""
    text = read_text(os.path.join(d, tid + ".md"))
    predicted = [p.rstrip("/") for p in paths_in(text)]
    if not predicted:
        return []
    listed = _listed(text)
    missing = [t for t in expected_tests(repo, predicted) if t not in listed and os.path.basename(t) not in listed]
    if not missing:
        return []
    return [
        f"affected-set: {tid}: Affected tests line lacks {', '.join(missing)}: each imports a module of its Predicted paths (list them, or run affected.py on the paths)"
    ]
