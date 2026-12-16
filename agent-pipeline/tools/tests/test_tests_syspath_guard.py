"""Guard: a test file that imports pipeline or tests puts the tools dir on sys.path before that import.

Root cause: a single test file run without the pyproject pythonpath (ptest runs one file per process, and a bare copy
of the tests has no pythonpath at all) fails with ModuleNotFoundError when it imports pipeline and has no
sys.path insert of its own. No brief rule named it, so the guard scans every sibling test_*.py instead.
"""

import ast
import glob
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS_ROOTS = frozenset({"pipeline", "tests"})  # top-level packages that need the tools dir on sys.path
# Test files that import pipeline or tests before any sys.path insert today. Computed by running the guard; remove a
# name once its file gets the insert. A new test file is never listed here: it must comply.
EXEMPT_UNTIL_FIXED: frozenset[str] = frozenset()


def is_sys_path(node: ast.expr) -> bool:
    """True for the name `sys.path`."""
    return isinstance(node, ast.Attribute) and node.attr == "path" and isinstance(node.value, ast.Name) and node.value.id == "sys"


def is_path_insert(node: ast.stmt) -> bool:
    """True for a top-level statement that changes sys.path: `sys.path.insert(...)`, or `sys.path[:0] = [...]` (slice assign, `+=`)."""
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
        func = node.value.func
        return isinstance(func, ast.Attribute) and func.attr == "insert" and is_sys_path(func.value)
    if isinstance(node, ast.Assign):
        return any(isinstance(t, ast.Subscript) and is_sys_path(t.value) for t in node.targets)
    if isinstance(node, ast.AugAssign):
        return is_sys_path(node.target)
    return False


def imports_tools_package(node: ast.stmt) -> bool:
    """True for a top-level import whose package is one of TOOLS_ROOTS."""
    if isinstance(node, ast.Import):
        return any(alias.name.split(".")[0] in TOOLS_ROOTS for alias in node.names)
    if isinstance(node, ast.ImportFrom):
        return node.level == 0 and node.module is not None and node.module.split(".")[0] in TOOLS_ROOTS
    return False


def unguarded_import_lines(source: str) -> list[int]:
    """Line numbers of top-level pipeline/tests imports that come before any sys.path insert."""
    seen_insert = False
    bad = []
    for node in ast.parse(source).body:
        if is_path_insert(node):
            seen_insert = True
        elif imports_tools_package(node) and not seen_insert:
            bad.append(node.lineno)
    return bad


def sibling_test_files() -> list[str]:
    """Every test_*.py next to this file."""
    return sorted(glob.glob(os.path.join(HERE, "test_*.py")))


def read_source(path: str) -> str:
    """The text of PATH, closed at once."""
    with open(path, encoding="utf-8") as f:
        return f.read()


class TestToolsSysPathGuard(unittest.TestCase):
    def test_insert_before_import_is_not_flagged(self):
        source = "import os\nimport sys\nsys.path.insert(0, os.getcwd())\nimport pipeline\n"
        self.assertEqual(unguarded_import_lines(source), [])

    def test_insert_after_import_is_flagged(self):
        source = "import os\nimport sys\nimport pipeline\nsys.path.insert(0, os.getcwd())\n"
        self.assertEqual(unguarded_import_lines(source), [3])

    def test_every_test_file_inserts_tools_dir_before_pipeline_import(self):
        found = {}
        for path in sibling_test_files():
            lines = unguarded_import_lines(read_source(path))
            if lines:
                found[os.path.basename(path)] = lines
        new = {name: lines for name, lines in found.items() if name not in EXEMPT_UNTIL_FIXED}
        self.assertEqual(new, {}, "add sys.path.insert of the tools dir above the import (practices/pipeline-dev.md)")

    def test_exempt_list_names_only_files_still_missing_the_insert(self):
        present = {os.path.basename(p) for p in sibling_test_files()}
        stale = sorted(name for name in EXEMPT_UNTIL_FIXED if name not in present)
        fixed = sorted(name for name in EXEMPT_UNTIL_FIXED if name in present and not unguarded_import_lines(read_source(os.path.join(HERE, name))))
        self.assertEqual(stale, [], "exempt names with no such test file")
        self.assertEqual(fixed, [], "exempt files that now have the insert: remove them from EXEMPT_UNTIL_FIXED")


if __name__ == "__main__":
    unittest.main()
