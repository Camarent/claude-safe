"""Affected tests: the test files that import the module of each planned path (AST scan).

The architect runs it on the planned paths and pastes the result into the task's `Affected tests:` line:

    python3 -I agent-pipeline/tools/pipeline/affected.py --root agent-pipeline/tools agent-pipeline/tools/pipeline/plan_review.py

`--root` is the source root (the folder whose `tests` dir holds the tests); the script no longer derives it from its own location.
A planned path maps to a dotted module name relative to the source root (`agent-pipeline/tools`): `pipeline.plan_review`.
A test imports it when its `import` or `from ... import` names that module (or a name inside it).
A test also counts when its text contains the file name of a planned path (`plan_check.py`), a plain substring check:
a test that pins a file by name (an ast or text scan) is affected by that file even without an import.
A planned path with a markup suffix (`card.html`) also counts each tracked test file under the markup roots that names its file name or stem and calls a snapshot marker (`toMatchSnapshot`); the markup roots default to the whole repo."""

import argparse
import ast
import json
import os
import re
import shlex
import subprocess
import sys

# The script runs under python3 -I, which ignores PYTHONPATH: put the tools folder on the import path before the pipeline imports.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import planning, planning_affected
from pipeline.plan_ptest import DEV_TEST_CMD

# The basename of a test file: the pipeline's pattern, compiled once.
AFFECTED_TEST_NAME_RE = re.compile(planning.AFFECTED_TEST_NAME_RE)
SNAPSHOT_SUFFIXES = planning_affected.SNAPSHOT_SUFFIXES
SNAPSHOT_SUFFIXES_KEY = planning_affected.SNAPSHOT_SUFFIXES_KEY
SNAPSHOT_MARKERS = planning_affected.SNAPSHOT_MARKERS
SNAPSHOT_MARKERS_KEY = planning_affected.SNAPSHOT_MARKERS_KEY
AFFECTED_MARKUP_ROOTS = planning_affected.AFFECTED_MARKUP_ROOTS
AFFECTED_MARKUP_ROOTS_KEY = planning_affected.AFFECTED_MARKUP_ROOTS_KEY
TESTS_SUBDIR = "tests"  # the folder of a source root that holds its tests


def runs_ptest(cmd) -> bool:
    """-> True when the shell command CMD runs ptest: the `scripts/dev.sh test` wrapper or a ptest.py file."""
    try:
        toks = shlex.split(cmd)
    except ValueError:
        return False
    return any(tok.endswith("ptest.py") for tok in toks) or any(tuple(toks[i : i + 2]) == DEV_TEST_CMD for i in range(len(toks) - 1))


def runner_reads(test_cmd, source_root, path) -> bool:
    """-> True when TEST_CMD can take the test file PATH (repo-relative): one that runs ptest reads only the
    flat tests dir of SOURCE_ROOT, any other takes every file."""
    return not runs_ptest(test_cmd) or os.path.dirname(path) == os.path.normpath(os.path.join(source_root, TESTS_SUBDIR))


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


def importers(paths, tests_dir, root, recursive=True) -> list[str]:
    """-> sorted Python test files under tests_dir (relative to it) that import a module of any planned path or name a planned .py file. RECURSIVE False keeps only the flat tests dir (a runner that does not walk sub-folders). Helpers and conftest.py are never listed: only names AFFECTED_TEST_NAME_RE matches."""
    wanted = {m for m in (module_name(p, root) for p in paths) if m}
    file_names = {os.path.basename(p) for p in paths if p.endswith(".py")}
    if not wanted and not file_names:
        return []
    found = []
    for dirpath, name in _test_files(tests_dir, recursive):
        if not AFFECTED_TEST_NAME_RE.fullmatch(name) or not name.endswith(".py"):
            continue
        full = os.path.join(dirpath, name)
        with open(full, encoding="utf-8") as fh:
            text = fh.read()
        if imported_names(text) & wanted or any(file_name in text for file_name in file_names):
            found.append(os.path.relpath(full, tests_dir))
    return sorted(found)


def tracked_tests(repo, roots, run=None) -> list[str]:
    """-> the git-tracked files of REPO under ROOTS (repo-relative) whose basename matches AFFECTED_TEST_NAME_RE; [] when REPO is not a git work tree, and [] with git's message on stderr when the listing fails inside one. RUN is a git runner shaped like gitx.run; None lists nothing."""
    if run is None:
        return []
    git = run
    try:
        done = git(repo, "ls-files", "-z", "--", *roots)
    except (OSError, subprocess.SubprocessError):
        return []
    if done.returncode != 0:
        if _toplevel_of(repo, git) is not None:
            detail = done.stderr.strip()
            sys.stderr.write(f"affected: git ls-files failed in {repo}, no markup snapshot tests listed (check {AFFECTED_MARKUP_ROOTS_KEY}): {detail}\n")
        return []
    names = done.stdout.split("\0")
    return [name for name in names if name and AFFECTED_TEST_NAME_RE.fullmatch(os.path.basename(name))]


def markup_tests(repo, paths, roots, suffixes, markers, flat_dir=None, run=None) -> list[str]:
    """-> sorted repo-relative tracked test files under ROOTS that name a markup PATHS file (SUFFIXES) and call a snapshot MARKERS call. An untracked file is never listed. FLAT_DIR (repo-relative), when set, keeps only the files directly in it: a flat runner reads no other folder. RUN is the git runner (see tracked_tests)."""
    names = markup_names(paths, suffixes)
    if not names:
        return []
    found = []
    for rel in tracked_tests(repo, roots, run):
        if flat_dir is not None and os.path.dirname(rel) != flat_dir:
            continue
        try:
            with open(os.path.join(repo, rel), encoding="utf-8", errors="replace") as fh:
                text = fh.read()
        except OSError:
            continue  # tracked but deleted from the worktree
        if snapshot_reads(text, names, markers):
            found.append(rel)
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


def _toplevel_of(root, run=None) -> str | None:
    """-> the top of the git work tree holding ROOT, None when ROOT is not in one or RUN is None. RUN is the git runner (see tracked_tests)."""
    if run is None:
        return None
    try:
        done = run(root, "rev-parse", "--show-toplevel")
    except (OSError, subprocess.SubprocessError):
        return None
    top = done.stdout.strip()
    return top if done.returncode == 0 and top else None


def _flat_runner(repo) -> bool:
    """-> True when the project's `affected_test_cmd` (pipeline.local.json over pipeline.json at REPO) runs ptest, so only the flat tests dir is read."""
    for name in ("pipeline.local.json", "pipeline.json"):
        try:
            with open(os.path.join(repo, name), encoding="utf-8") as fh:
                config = json.load(fh)
        except (OSError, ValueError):
            continue
        cmd = config.get("affected_test_cmd") if isinstance(config, dict) else None
        if isinstance(cmd, str):
            return runs_ptest(cmd)
    return False


def _project_list(repo, key, default) -> tuple:
    """-> the list under KEY in pipeline.local.json over pipeline.json at REPO, DEFAULT when neither holds a list (or REPO is None)."""
    for name in ("pipeline.local.json", "pipeline.json"):
        try:
            with open(os.path.join(repo, name), encoding="utf-8") as fh:
                config = json.load(fh)
        except (OSError, ValueError, TypeError):
            continue
        value = config.get(key) if isinstance(config, dict) else None
        if isinstance(value, list):
            return tuple(value)
    return tuple(default)


def main(argv, run=None) -> int:
    """CLI: prints the affected test files of the planned paths as one comma-separated line; only the files the project's runner discovers (flat tests dir when its affected_test_cmd runs ptest). ARGV is `--root SOURCE_ROOT PATH...`; the tests dir is SOURCE_ROOT/tests. RUN is the git runner (see tracked_tests)."""
    p = argparse.ArgumentParser(description="Affected tests of the planned paths: the test files that import their modules.")
    p.add_argument("--root", required=True, help="the source root: the folder whose tests dir is scanned and whose modules the paths name")
    p.add_argument("paths", nargs="*", help="planned paths, relative to the current folder")
    args = p.parse_args(argv)
    paths = args.paths
    root = os.path.abspath(args.root)
    repo = _repo_of(root)
    search = repo or _toplevel_of(root, run) or root
    flat = repo is not None and _flat_runner(repo)
    suffixes = _project_list(repo, SNAPSHOT_SUFFIXES_KEY, SNAPSHOT_SUFFIXES) if repo else SNAPSHOT_SUFFIXES
    markers = _project_list(repo, SNAPSHOT_MARKERS_KEY, SNAPSHOT_MARKERS) if repo else SNAPSHOT_MARKERS
    roots = _project_list(repo, AFFECTED_MARKUP_ROOTS_KEY, AFFECTED_MARKUP_ROOTS) if repo else AFFECTED_MARKUP_ROOTS
    tests_dir = os.path.join(root, TESTS_SUBDIR)
    py_tests = importers(paths, tests_dir, root, recursive=not flat)
    flat_dir = os.path.relpath(tests_dir, search) if flat else None
    markup = markup_tests(search, paths, roots, suffixes, markers, flat_dir=flat_dir, run=run)
    print(",".join(sorted(set(py_tests) | set(markup))))
    return 0


if __name__ == "__main__":
    # composition root of the standalone script: build the real git runner here
    from pipeline import gitx

    sys.exit(main(sys.argv[1:], gitx.run))
