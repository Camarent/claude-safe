"""Affected tests: the test files that import the module of each planned path (AST scan, stdlib only).

The architect runs it on the planned paths and pastes the result into the task's `Affected tests:` line:

    python3 -I agent-pipeline/tools/pipeline/affected.py agent-pipeline/tools/pipeline/plan_review.py

A planned path maps to a dotted module name relative to the source root (`agent-pipeline/tools`): `pipeline.plan_review`.
A test imports it when its `import` or `from ... import` names that module (or a name inside it).
A test also counts when its text contains the file name of a planned path (`plan_check.py`), a plain substring check:
a test that pins a file by name (an ast or text scan) is affected by that file even without an import."""

import ast
import os
import re
import sys

# The basename of a test file; mirrors planning.AFFECTED_TEST_NAME_RE (this script runs without the pipeline package).
AFFECTED_TEST_NAME_RE = re.compile(r"(?:test_[^/]+|[^/]+_test|[^/]+\.(?:test|spec))\.\w+")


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


def importers(paths, tests_dir, root) -> list[str]:
    """-> sorted test files under tests_dir (relative to it) that import a module of any planned path or name a planned file. Helpers and conftest.py are never listed: only names AFFECTED_TEST_NAME_RE matches."""
    wanted = {m for m in (module_name(p, root) for p in paths) if m}
    file_names = {os.path.basename(p) for p in paths if p.endswith(".py")}
    if not wanted and not file_names:
        return []
    found = []
    for dirpath, _, files in os.walk(tests_dir):
        for name in files:
            if not name.endswith(".py") or not AFFECTED_TEST_NAME_RE.fullmatch(name):
                continue
            full = os.path.join(dirpath, name)
            with open(full, encoding="utf-8") as fh:
                text = fh.read()
            if imported_names(text) & wanted or any(file_name in text for file_name in file_names):
                found.append(os.path.relpath(full, tests_dir))
    return sorted(found)


def main(argv) -> int:
    """CLI: prints the affected test files of the planned paths as one comma-separated line."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    print(",".join(importers(argv, os.path.join(root, "tests"), root)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
