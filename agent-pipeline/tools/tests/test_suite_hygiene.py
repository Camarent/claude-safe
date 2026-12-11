"""Suite hygiene: no import-time env writes, no cross-test imports, no temp-dir listing."""

import ast
import tempfile
import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
ENV_WRITE_METHODS = ("update", "setdefault")
LISTING_CALLS = ("listdir", "scandir", "iterdir")


def _is_environ(node: ast.AST) -> bool:
    return isinstance(node, ast.Attribute) and node.attr == "environ" and isinstance(node.value, ast.Name) and node.value.id == "os"


def _module_level_statements(body: list[ast.stmt]):
    """Yield statements that run at import time (class bodies included, function bodies not)."""
    for stmt in body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if isinstance(stmt, ast.ClassDef):
            yield from _module_level_statements(stmt.body)
        elif isinstance(stmt, (ast.If, ast.With)):
            yield from _module_level_statements(stmt.body)
            yield from _module_level_statements(getattr(stmt, "orelse", []))
        elif isinstance(stmt, ast.Try):
            for part in (stmt.body, stmt.orelse, stmt.finalbody):
                yield from _module_level_statements(part)
            for handler in stmt.handlers:
                yield from _module_level_statements(handler.body)
        else:
            yield stmt


def _is_env_write(node: ast.AST) -> bool:
    if isinstance(node, ast.Subscript):
        return isinstance(node.ctx, ast.Store) and _is_environ(node.value)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
        return node.func.attr in ENV_WRITE_METHODS and _is_environ(node.func.value)
    return False


def _env_write_lines(stmt: ast.stmt) -> list[int]:
    return [node.lineno for node in ast.walk(stmt) if isinstance(node, (ast.Subscript, ast.Call)) and _is_env_write(node)]


def _mentions_temp(node: ast.AST) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call) and (
            (isinstance(sub.func, ast.Name) and sub.func.id == "gettempdir") or (isinstance(sub.func, ast.Attribute) and sub.func.attr == "gettempdir")
        ):
            return True
        if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and (sub.value == "/tmp" or sub.value.startswith("/tmp/")):
            return True
    return False


def _listing_target(call: ast.Call) -> ast.AST | None:
    func = call.func
    if not isinstance(func, ast.Attribute) or func.attr not in LISTING_CALLS:
        return None
    if func.attr == "iterdir":
        return func.value
    if isinstance(func.value, ast.Name) and func.value.id == "os" and call.args:
        return call.args[0]
    return None


def scan_source(source: str, name: str) -> list[str]:
    """Return one 'name:line: reason' string per hygiene offender in source."""
    tree = ast.parse(source, filename=name)
    found = []
    for stmt in _module_level_statements(tree.body):
        for line in _env_write_lines(stmt):
            found.append(f"{name}:{line}: os.environ written at import time")
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[-1].startswith("test_"):
                    found.append(f"{name}:{node.lineno}: imports test module {alias.name}")
        elif isinstance(node, ast.ImportFrom) and node.module:
            if node.module.split(".")[-1].startswith("test_"):
                found.append(f"{name}:{node.lineno}: imports test module {node.module}")
            for alias in node.names:
                if node.module == "tests" and alias.name.startswith("test_"):
                    found.append(f"{name}:{node.lineno}: imports test module {alias.name}")
        elif isinstance(node, ast.Call):
            target = _listing_target(node)
            if target is not None and _mentions_temp(target):
                found.append(f"{name}:{node.lineno}: lists the shared temp dir")
    return found


def scan_tree(root: Path) -> list[str]:
    """Scan every test_*.py under root, integration included."""
    found = []
    for path in sorted(root.rglob("test_*.py")):
        found.extend(scan_source(path.read_text(encoding="utf-8"), str(path)))
    return found


class SuiteHygieneTest(unittest.TestCase):
    def test_tree_has_no_offenders(self):
        self.assertEqual(scan_tree(TESTS_DIR), [])

    def test_decoy_inside_function_is_not_flagged(self):
        src = "import os, tempfile\ndef setUp():\n    os.environ['X'] = '1'\n    os.environ.setdefault('Y', '2')\n"
        self.assertEqual(scan_source(src, "decoy.py"), [])

    def test_top_level_offenders_are_flagged(self):
        src = (
            "import os, tempfile\n"
            "from tests.test_other import helper\n"
            "os.environ['X'] = '1'\n"
            "if True:\n"
            "    os.environ.update({'Y': '2'})\n"
            "try:\n"
            "    os.environ.setdefault('Z', '3')\n"
            "except OSError:\n"
            "    pass\n"
            "names = os.listdir('/tmp')\n"
            "more = list(os.scandir(tempfile.gettempdir()))\n"
        )
        found = scan_source(src, "bad.py")
        self.assertEqual(len(found), 6, found)
        self.assertTrue(any(":2: imports test module" in f for f in found), found)
        self.assertTrue(any(":3: os.environ" in f for f in found), found)
        self.assertTrue(any(":5: os.environ" in f for f in found), found)
        self.assertTrue(any(":7: os.environ" in f for f in found), found)
        self.assertTrue(any(":10: lists the shared temp dir" in f for f in found), found)
        self.assertTrue(any(":11: lists the shared temp dir" in f for f in found), found)

    def test_mutation_scratch_copy_is_flagged(self):
        # mutation: a top-level os.environ write is added to a scratch copy of a test file
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            (root / "test_scratch.py").write_text(
                "import os\nos.environ['LEAK'] = '1'\n\ndef test_x():\n    pass\n",
                encoding="utf-8",
            )
            found = scan_tree(root)
        self.assertEqual(len(found), 1, found)
        self.assertIn("test_scratch.py:2:", found[0])


if __name__ == "__main__":
    unittest.main()
