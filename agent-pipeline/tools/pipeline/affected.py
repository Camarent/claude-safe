"""Affected tests: the test files that import the module of each planned path (AST scan, stdlib only).

The architect runs it on the planned paths and pastes the result into the task's `Affected tests:` line:

    python3 -I agent-pipeline/tools/pipeline/affected.py agent-pipeline/tools/pipeline/plan_review.py

A planned path maps to a dotted module name relative to the source root (`agent-pipeline/tools`): `pipeline.plan_review`.
A test imports it when its `import` or `from ... import` names that module (or a name inside it).
A test also counts when its text contains the file name of a planned path (`plan_check.py`), a plain substring check:
a test that pins a file by name (an ast or text scan) is affected by that file even without an import.
A planned path with a markup suffix (`card.html`) also counts each test file that names its file name or stem and calls a snapshot marker (`toMatchSnapshot`)."""

import ast
import json
import os
import re
import shlex
import sys

# The basename of a test file; mirrors planning.AFFECTED_TEST_NAME_RE (this script runs without the pipeline package).
AFFECTED_TEST_NAME_RE = re.compile(r"(?:test_[^/]+|[^/]+_test|[^/]+\.(?:test|spec))\.\w+")

# The wrapper's test subcommand, which passes its arguments to ptest.py; mirrors plan_ptest.DEV_TEST_CMD (this script runs without the pipeline package).
DEV_TEST_CMD = ("scripts/dev.sh", "test")

# Snapshot defaults and their pipeline.json keys; mirror planning.SNAPSHOT_* (this script runs without the pipeline package).
SNAPSHOT_SUFFIXES = (".html", ".htm", ".svg", ".xml")
SNAPSHOT_SUFFIXES_KEY = "snapshot_suffixes"
SNAPSHOT_MARKERS = ("toMatchSnapshot", "toMatchInlineSnapshot", "toMatchFileSnapshot", "assert_snapshot")
SNAPSHOT_MARKERS_KEY = "snapshot_markers"


def runs_ptest(cmd) -> bool:
    """-> True when the shell command CMD runs ptest: the `scripts/dev.sh test` wrapper or a ptest.py file."""
    try:
        toks = shlex.split(cmd)
    except ValueError:
        return False
    return any(tok.endswith("ptest.py") for tok in toks) or any(tuple(toks[i : i + 2]) == DEV_TEST_CMD for i in range(len(toks) - 1))


def module_name(path, root) -> str:
    """-> dotted module of a planned path under root, '' when the path is not under root."""
    rel = os.path.relpath(os.path.abspath(path), os.path.abspath(root))
    if rel.startswith(os.pardir) or not rel.endswith(".py"):
        return ""
    parts = rel[: -len(".py")].split(os.sep)
    if parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def imported_names(source) -> set[str]:
    """-> every absolute module name and `module.name` a test source imports."""
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module)
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return names


def _test_files(tests_dir, recursive):
    """-> (dirpath, name) of every file under tests_dir; only the files directly in it when not RECURSIVE."""
    for dirpath, _, files in os.walk(tests_dir):
        for name in files:
            yield dirpath, name
        if not recursive:
            return


def markup_names(paths, suffixes) -> set[str]:
    """-> the file name and the stem of each planned path whose suffix is in SUFFIXES (`card.html`, `card`)."""
    names: set[str] = set()
    for p in paths:
        base = os.path.basename(p)
        stem, suffix = os.path.splitext(base)
        if suffix in suffixes:
            names.update((base, stem))
    return names


def snapshot_reads(text, names, markers) -> bool:
    """-> True when a test TEXT names one of NAMES (a markup file's name or stem) and calls one of MARKERS (a snapshot call)."""
    return bool(names) and any(marker in text for marker in markers) and any(name in text for name in names)


def _names_planned(name, text, wanted, file_names, markup, markers) -> bool:
    """-> True when a test file NAME with TEXT imports a planned module, names a planned .py file, or is a snapshot test of a planned markup file."""
    py_hit = name.endswith(".py") and (imported_names(text) & wanted or any(file_name in text for file_name in file_names))
    return bool(py_hit or snapshot_reads(text, markup, markers))


def importers(paths, tests_dir, root, recursive=True, suffixes=(), markers=()) -> list[str]:
    """-> sorted test files under tests_dir (relative to it) that import a module of any planned path, name a planned file, or are a snapshot test of a planned markup file (SUFFIXES, MARKERS). RECURSIVE False keeps only the flat tests dir (a runner that does not walk sub-folders). Helpers and conftest.py are never listed: only names AFFECTED_TEST_NAME_RE matches."""
    wanted = {m for m in (module_name(p, root) for p in paths) if m}
    file_names = {os.path.basename(p) for p in paths if p.endswith(".py")}
    markup = markup_names(paths, suffixes)
    if not wanted and not file_names and not markup:
        return []
    found = []
    for dirpath, name in _test_files(tests_dir, recursive):
        if not AFFECTED_TEST_NAME_RE.fullmatch(name) or (not name.endswith(".py") and not markup):
            continue  # only a snapshot test can name a markup file, so other languages are read for one
        full = os.path.join(dirpath, name)
        with open(full, encoding="utf-8") as fh:
            text = fh.read()
        if _names_planned(name, text, wanted, file_names, markup, markers):
            found.append(os.path.relpath(full, tests_dir))
    return sorted(found)


def _repo_of(root) -> str | None:
    """-> the nearest ancestor of ROOT (ROOT included) that holds a pipeline.json, None when there is none."""
    d = os.path.abspath(root)
    while True:
        if os.path.isfile(os.path.join(d, "pipeline.json")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _flat_runner(repo) -> bool:
    """-> True when the project's `affected_test_cmd` (pipeline.local.json over pipeline.json at REPO) runs ptest, so only the flat tests dir is read."""
    for name in ("pipeline.local.json", "pipeline.json"):
        try:
            with open(os.path.join(repo, name), encoding="utf-8") as fh:
                cmd = json.load(fh).get("affected_test_cmd")
        except (OSError, ValueError):
            continue
        if isinstance(cmd, str):
            return runs_ptest(cmd)
    return False


def _project_list(repo, key, default) -> tuple:
    """-> the list under KEY in pipeline.local.json over pipeline.json at REPO, DEFAULT when neither holds a list (or REPO is None)."""
    for name in ("pipeline.local.json", "pipeline.json"):
        try:
            with open(os.path.join(repo, name), encoding="utf-8") as fh:
                value = json.load(fh).get(key)
        except (OSError, ValueError, TypeError):
            continue
        if isinstance(value, list):
            return tuple(value)
    return tuple(default)


def main(argv) -> int:
    """CLI: prints the affected test files of the planned paths as one comma-separated line; only the files the project's runner discovers (flat tests dir when its affected_test_cmd runs ptest)."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    repo = _repo_of(root)
    recursive = repo is None or not _flat_runner(repo)
    suffixes = _project_list(repo, SNAPSHOT_SUFFIXES_KEY, SNAPSHOT_SUFFIXES) if repo else SNAPSHOT_SUFFIXES
    markers = _project_list(repo, SNAPSHOT_MARKERS_KEY, SNAPSHOT_MARKERS) if repo else SNAPSHOT_MARKERS
    print(",".join(importers(argv, os.path.join(root, "tests"), root, recursive=recursive, suffixes=suffixes, markers=markers)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
