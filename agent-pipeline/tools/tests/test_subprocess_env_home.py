"""Guard: a subprocess call that passes an explicit env= must set HOME, or the test leaks the caller's environment.

The scanner walks every test_*.py in this directory with ast. It flags a subprocess.run / Popen / check_output / call
whose env= keyword is a dict literal (or a name bound to a dict literal earlier in the same function) that has no
'HOME' key. A dict built from os.environ (copy, dict(os.environ), {**os.environ}, os.environ itself) is exempt, and so
is a dict with a **spread of os.environ; a spread of anything else is opaque, so its literal keys count and HOME is still required.
Offenders that already existed are listed in subprocess_env_home_baseline.json; the list may only shrink."""

import ast
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
BASELINE = os.path.join(TESTS_DIR, "subprocess_env_home_baseline.json")
SUBPROCESS_CALLS = {"run", "Popen", "check_output", "call"}
# Fixed by task 11/12: these files must never appear in the baseline.
CLEANED_FILES = (
    "test_deps_sweep.py",
    "test_env_repair.py",
    "test_graph_merge_skip.py",
    "test_no_fix_webtest.py",
    "test_claude_md_sync.py",
)


def _is_environ(node: ast.AST) -> bool:
    """True for the expression os.environ."""
    return isinstance(node, ast.Attribute) and node.attr == "environ" and isinstance(node.value, ast.Name) and node.value.id == "os"


def _is_environ_copy(node: ast.AST) -> bool:
    """True for os.environ.copy() and dict(os.environ)."""
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if isinstance(func, ast.Attribute) and func.attr == "copy" and _is_environ(func.value):
        return True
    return isinstance(func, ast.Name) and func.id == "dict" and len(node.args) == 1 and _is_environ(node.args[0])


def _resolve(scope: ast.AST, name: str, line: int) -> ast.AST | None:
    """Value of the last `name = ...` assignment in scope before line, or None."""
    best: ast.Assign | None = None
    for node in ast.walk(scope):
        if not isinstance(node, ast.Assign) or node.lineno >= line:
            continue
        targets_name = any(isinstance(t, ast.Name) and t.id == name for t in node.targets)
        if targets_name and (best is None or node.lineno > best.lineno):
            best = node
    return None if best is None else best.value


def _env_lacks_home(env: ast.AST, scope: ast.AST, line: int) -> bool:
    """True when env is a dict literal with no 'HOME' key and no environ source."""
    if isinstance(env, ast.Name):
        resolved = _resolve(scope, env.id, line)
        if resolved is None:
            return False
        env = resolved
    if _is_environ(env) or _is_environ_copy(env) or not isinstance(env, ast.Dict):
        return False
    keys: set[object] = set()
    for key, value in zip(env.keys, env.values, strict=True):
        if key is None:
            # **spread: os.environ is exempt; any other spread is opaque, so only the literal keys around it count.
            if _is_environ(value):
                return False
            continue
        if isinstance(key, ast.Constant):
            keys.add(key.value)
    return "HOME" not in keys


def _is_subprocess_call(node: ast.Call) -> bool:
    func = node.func
    return isinstance(func, ast.Attribute) and func.attr in SUBPROCESS_CALLS and isinstance(func.value, ast.Name) and func.value.id == "subprocess"


class _Scanner(ast.NodeVisitor):
    def __init__(self, filename: str, root: ast.Module) -> None:
        self.filename = filename
        self.root = root
        self.names: list[str] = []
        self.functions: list[ast.AST] = []
        self.found: set[str] = set()

    def _enter(self, node: ast.AST, name: str, is_function: bool) -> None:
        self.names.append(name)
        if is_function:
            self.functions.append(node)
        self.generic_visit(node)
        if is_function:
            self.functions.pop()
        self.names.pop()

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._enter(node, node.name, True)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._enter(node, node.name, True)

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        self._enter(node, node.name, False)

    def visit_Call(self, node: ast.Call) -> None:
        if _is_subprocess_call(node):
            env = next((kw.value for kw in node.keywords if kw.arg == "env"), None)
            scope = self.functions[-1] if self.functions else self.root
            if env is not None and _env_lacks_home(env, scope, node.lineno):
                qualname = ".".join(self.names) or "<module>"
                self.found.add(f"{self.filename}::{qualname}")
        self.generic_visit(node)


def scan_source(text: str, filename: str = "fixture.py") -> set[str]:
    """Offender keys ("file::function") for one module's source text."""
    tree = ast.parse(text, filename=filename)
    scanner = _Scanner(filename, tree)
    scanner.visit(tree)
    return scanner.found


def scan_tests() -> set[str]:
    """Offender keys across every test_*.py in this directory."""
    found: set[str] = set()
    for fname in sorted(os.listdir(TESTS_DIR)):
        if fname.startswith("test_") and fname.endswith(".py"):
            with open(os.path.join(TESTS_DIR, fname), encoding="utf-8") as fh:
                found |= scan_source(fh.read(), fname)
    return found


def load_baseline() -> list[str]:
    with open(BASELINE, encoding="utf-8") as fh:
        return list(json.load(fh))


class SubprocessEnvHomeTest(unittest.TestCase):
    def test_no_new_offender(self):
        new = scan_tests() - set(load_baseline())
        self.assertEqual(sorted(new), [], "subprocess env= without HOME; set HOME or build env from os.environ")

    def test_baseline_only_shrinks(self):
        stale = set(load_baseline()) - scan_tests()
        self.assertEqual(sorted(stale), [], "baseline row no longer offends; remove it from subprocess_env_home_baseline.json")

    def test_cleaned_files_not_in_baseline(self):
        rows = [row for row in load_baseline() if row.split("::", 1)[0] in CLEANED_FILES]
        self.assertEqual(rows, [])

    def test_scanner_reports_offender_fixture(self):
        # Mutation check: an offending call in fed-in source must be reported; the fixed forms must not be.
        offending = "import subprocess\ndef run_it():\n    subprocess.run(['x'], env={'PATH': '/bin'})\n"
        self.assertEqual(scan_source(offending), {"fixture.py::run_it"})

    def test_scanner_exempts_fixed_forms(self):
        fixed = (
            "import os, subprocess\n"
            "def with_home():\n    subprocess.run(['x'], env={'HOME': '/h', 'PATH': '/bin'})\n"
            "def from_copy():\n    env = os.environ.copy()\n    env['A'] = '1'\n    subprocess.run(['x'], env=env)\n"
            "def from_spread():\n    subprocess.run(['x'], env={**os.environ, 'A': '1'})\n"
            "def from_name_literal():\n    env = {'HOME': '/h'}\n    subprocess.Popen(['x'], env=env)\n"
            "def offending_name_literal():\n    env = {'PATH': '/bin'}\n    subprocess.Popen(['x'], env=env)\n"
        )
        self.assertEqual(scan_source(fixed), {"fixture.py::offending_name_literal"})
        unknown = "import subprocess\ndef unknown_spread():\n    subprocess.run(['x'], env={**base, 'A': '1'})\n"
        self.assertEqual(scan_source(unknown), {"fixture.py::unknown_spread"})


if __name__ == "__main__":
    unittest.main()
