"""Plan-time pin warnings for plan_check: a task that changes an output shape, a config key or a release host template misses the test, the doc or the deploy line that pins it. Warnings only (never fail a check). Settings: `shape_pins` rows {source, tests}, `config_reference` rows {source, doc}, and `release.host_template` (a glob); all unset means silent."""

import fnmatch
import os

from . import task_text
from .configuration import project
from .configuration.errors import ConfigError
from .configuration.release import RELEASE_HOST_TEMPLATE, release_entries
from .plan_files import task_paths
from .util import read_text

SHAPE_PINS_KEY = "shape_pins"  # project setting: rows {source: glob of source paths, tests: [test files that pin their output shape]}
CONFIG_REFERENCE_KEY = "config_reference"  # project setting: rows {source: glob of config source paths, doc: the reference doc of its keys}
ROW_SOURCE, ROW_TESTS, ROW_DOC = "source", "tests", "doc"  # keys of one row of the two settings above
AFFECTED_FIELD = "Affected tests"  # the task-file line that names the affected tests
DEPLOY_FIELD = "Deploy"  # the task-file line that says how a new required key reaches a kept host config
SHAPE_PIN_PREFIX = "shape-pin: "  # warning prefix: a pinned-shape test is neither in Predicted paths nor in Affected tests
CONFIG_DOC_PREFIX = "config-doc: "  # warning prefix: the reference doc of a config source is predicted by no task that this one leads to
HOST_KEY_PREFIX = "host-key: "  # warning prefix: a release host template is edited with no Deploy line


def _rows(cfg, key, want, kind) -> list[dict]:
    """-> the rows of the setting KEY: each a dict with a string `source` and a WANT value of type KIND; [] when unset. ConfigError names the key when a row is malformed."""
    raw = cfg.get(key)
    if raw is None:
        return []
    if not isinstance(raw, list) or not all(isinstance(r, dict) and isinstance(r.get(ROW_SOURCE), str) and isinstance(r.get(want), kind) for r in raw):
        raise ConfigError(f"pipeline.json: `{key}` must be a list of {{source, {want}}} objects")
    return raw


def _listed_tests(text) -> set[str]:
    """-> every name the task's `Affected tests:` line lists: each item's first word, as written and by its bare file name."""
    names: set[str] = set()
    for _, value in task_text.lines(text, AFFECTED_FIELD):
        for item in value.split(","):
            words = item.replace("`", " ").split()
            if words:
                names.update({words[0], os.path.basename(words[0])})
    return names


def _matching(paths, source) -> list[str]:
    """-> the Predicted paths PATHS that match the glob SOURCE, in order."""
    return [p for p in paths if fnmatch.fnmatchcase(p, source)]


def _dependents(tid, ents) -> set[str]:
    """-> the ids of the tasks that depend on TID, directly or through another such task."""
    found: set[str] = set()
    todo = [tid]
    while todo:
        cur = todo.pop()
        for e in ents:
            if cur in e["depends"] and e["id"] not in found:
                found.add(e["id"])
                todo.append(e["id"])
    return found


def _shape_problems(tid, text, paths, rows) -> list[str]:
    """`shape-pin:` warning per test a shape_pins row names for a matching Predicted path, when the task lists that test in neither Predicted paths nor Affected tests."""
    listed = set(paths) | _listed_tests(text)
    out: list[str] = []
    for row in rows:
        matched = _matching(paths, row[ROW_SOURCE])
        if not matched:
            continue
        out.extend(
            f"{SHAPE_PIN_PREFIX}{tid}: {t} pins the output shape of {matched[0]} (shape_pins) but the task lists it in neither Predicted paths nor Affected tests: add it, so the dev runs the test that pins the shape"
            for t in row[ROW_TESTS]
            if t not in listed
        )
    return out


def _doc_problems(tid, paths, rows, dependent_paths) -> list[str]:
    """`config-doc:` warning per config_reference row whose source matches a Predicted path when its doc is predicted by neither this task nor a task that depends on it."""
    out: list[str] = []
    for row in rows:
        matched = _matching(paths, row[ROW_SOURCE])
        doc = row[ROW_DOC]
        if matched and doc not in paths and doc not in dependent_paths:
            out.append(
                f"{CONFIG_DOC_PREFIX}{tid}: {matched[0]} matches config_reference source {row[ROW_SOURCE]} but its reference doc {doc} is predicted by neither this task nor a task that depends on it: add it to Predicted paths"
            )
    return out


def _host_key_problems(tid, text, paths, pattern) -> list[str]:
    """`host-key:` warning when a Predicted path matches the release host_template glob and the task has no Deploy line."""
    matched = _matching(paths, pattern) if pattern else []
    if not matched or any(value.strip() for _, value in task_text.lines(text, DEPLOY_FIELD)):
        return []
    return [
        f"{HOST_KEY_PREFIX}{tid}: {matched[0]} is a release host template ({pattern}): a new required key reaches a kept host config only at release time: add a Deploy line saying how it reaches the kept host config"
    ]


def shape_pin_warnings(d, ents, workspace) -> list[str]:
    """-> the `shape-pin:`, `config-doc:` and `host-key:` warnings of the stage in D (entries ENTS), read against the project settings of WORKSPACE. Silent when none of the three settings is set."""
    cfg = project(workspace)
    shape_rows = _rows(cfg, SHAPE_PINS_KEY, ROW_TESTS, list)
    doc_rows = _rows(cfg, CONFIG_REFERENCE_KEY, ROW_DOC, str)
    entries = release_entries(cfg)
    pattern = entries[RELEASE_HOST_TEMPLATE] if entries else ""
    if not (shape_rows or doc_rows or pattern):
        return []
    predicted = {e["id"]: task_paths(d, e["id"]) for e in ents}
    out: list[str] = []
    for e in ents:
        tid = e["id"]
        paths = predicted[tid]
        text = read_text(os.path.join(d, tid + ".md"))
        dependent_paths = {p for dep in _dependents(tid, ents) for p in predicted.get(dep, [])}
        out += _shape_problems(tid, text, paths, shape_rows)
        out += _doc_problems(tid, paths, doc_rows, dependent_paths)
        out += _host_key_problems(tid, text, paths, pattern)
    return out
