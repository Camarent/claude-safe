"""plan check: the `Affected tests:` line of a task must name every test file that imports a module of its Predicted paths or snapshots one of its markup files.

The list joins the Python tests affected.importers finds over the project's `affected_source_root` and the repo-relative snapshot tests
affected.markup_tests finds under the markup roots; expected_tests is the line builder cli_plan uses when no --affected is given, so the planner and the
check read one list. A missing importer is an `affected-set:` warning (never fails a check). A task with no code path gives nothing.

The project's runner decides which files it can run: when its `affected_test_cmd` runs ptest, the tests dir is flat and a file in a sub-folder is neither expected nor accepted (`affected-entry:` error).
"""

import os

from . import affected, gitx
from .configuration import (
    AFFECTED_ENTRY_PREFIX,
    AFFECTED_MARKUP_ROOTS,
    AFFECTED_MARKUP_ROOTS_KEY,
    AFFECTED_SOURCE_ROOT,
    AFFECTED_SOURCE_ROOT_KEY,
    AFFECTED_TEST_CMD_KEY,
    SNAPSHOT_MARKERS,
    SNAPSHOT_MARKERS_KEY,
    SNAPSHOT_SUFFIXES,
    SNAPSHOT_SUFFIXES_KEY,
    project,
)
from .plan_files import csv, paths_in, task_affected_tests
from .plan_ptest import runs_ptest
from .util import read_text


def _source_root(repo) -> str:
    """-> the project's `affected_source_root` of REPO."""
    return project(repo).get(AFFECTED_SOURCE_ROOT_KEY) or AFFECTED_SOURCE_ROOT


def _flat_dir(repo) -> str:
    """-> the only tests folder a flat runner (ptest) reads, repo-relative."""
    return os.path.normpath(os.path.join(_source_root(repo), "tests"))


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
    root = os.path.join(repo, _source_root(repo))
    cfg = project(repo)
    planned = [os.path.join(repo, p) for p in paths]
    flat = flat_tests(repo)
    py_tests = affected.importers(planned, os.path.join(root, "tests"), root, recursive=not flat)
    markup = affected.markup_tests(
        repo,
        planned,
        _project_list(cfg, AFFECTED_MARKUP_ROOTS_KEY, AFFECTED_MARKUP_ROOTS),
        _project_list(cfg, SNAPSHOT_SUFFIXES_KEY, SNAPSHOT_SUFFIXES),
        _project_list(cfg, SNAPSHOT_MARKERS_KEY, SNAPSHOT_MARKERS),
        flat_dir=_flat_dir(repo) if flat else None,
        run=gitx.run,
    )
    return sorted(set(py_tests) | set(markup))


def with_computed(given, repo, paths) -> str:
    """-> the `Affected tests:` value: the GIVEN csv entries (`none` adds nothing), then each expected_tests file of PATHS not listed by path or bare name; GIVEN as written when both are empty."""
    kept = [w for w in csv(given) if w.lower().rstrip(".") != "none"]
    listed = {n for w in kept for n in (w, os.path.basename(w))}
    extra = [t for t in expected_tests(repo, paths) if t not in listed and os.path.basename(t) not in listed]
    items = kept + extra
    return ",".join(items) if items else (given or "")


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
        probs += [
            f"{AFFECTED_ENTRY_PREFIX} {tid}: Affected tests lists {word}, which the project runner cannot run (its affected_test_cmd runs ptest, which reads only the flat tests folder): drop it or move it there"
            for word in _listed_items(text)
            if os.path.dirname(os.path.normpath(word)) not in ("", _flat_dir(repo))
        ]
    listed = _listed(text)
    missing = [t for t in expected_tests(repo, predicted) if t not in listed and os.path.basename(t) not in listed]
    if missing:
        probs.append(
            f"affected-set: {tid}: Affected tests line lacks {', '.join(missing)}: each imports a module of its Predicted paths or snapshots one of its markup files (list them, or run affected.py on the paths)"
        )
    return probs
