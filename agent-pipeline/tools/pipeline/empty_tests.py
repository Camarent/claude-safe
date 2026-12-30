"""Empty-test check: the test functions of a Python test file that assert nothing. find is pure: source text in, findings out. empty_test_findings reads the job diff's test files and runs find on them (testrun calls it)."""

import ast
import os
import re
from collections.abc import Callable

from . import gitx
from .configuration import (
    AFFECTED_TEST_DIRS,
    EMPTY_TEST_DEFAULT,
    EMPTY_TEST_FILE_KEY,
    EMPTY_TEST_FILE_RE,
    EMPTY_TEST_KEY,
    EMPTY_TEST_MARKER_DEFAULT,
    EMPTY_TEST_MARKER_KEY,
    EMPTY_TEST_MARKER_MIN_LINE,
    NO_DIFF_NOTE,
    TESTS_UNREAD_NOTE,
    project,
)
from .lang_tests import is_test_file
from .util import read_text

ASSERT_PREFIXES = ("assert", "_assert")  # assertEqual, assertRaises, assert_called_once, _assert_ok, pytest-free helpers
CHECK_NAMES = ("raises", "fail")  # pytest.raises, self.fail
# (module, name) -> source text of the module that defines NAME, or None when it is not readable in the repo
ImportReader = Callable[[str, str], str | None]


def _call_name(func):
    """The name a call targets: `f` for f(), `g` for x.g(), else None."""
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _direct(node):
    """True when the subtree of NODE (nested defs included) holds an assert statement, an assert-style or raises/fail call, or a mock assertion."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Assert):
            return True
        if isinstance(sub, ast.Call):
            name = _call_name(sub.func)
            if name and (name.startswith(ASSERT_PREFIXES) or name in CHECK_NAMES):
                return True
    return False


def _checks(node, helpers, bindings, reader):
    """True when NODE checks directly, or calls a same-file helper (HELPERS: name -> def) or an imported helper (BINDINGS, READER) whose own body checks directly. One level only."""
    if _direct(node):
        return True
    for sub in ast.walk(node):
        if isinstance(sub, ast.Call):
            helper = helpers.get(_call_name(sub.func))
            if helper is not None and _direct(helper):
                return True
    return _imported_checks(node, bindings, reader)


def _dotted(node):
    """The dotted name of a Name or an Attribute chain (`a.b.c`), else None."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else None
    return None


_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def _module_scope(tree):
    """The nodes of module TREE that run in module scope: function, class and lambda bodies are not entered."""
    stack = list(tree.body)
    while stack:
        n = stack.pop(0)
        if isinstance(n, _SCOPES):
            continue
        yield n
        stack[:0] = ast.iter_child_nodes(n)


def _bindings(nodes):
    """-> (names, modules) of the imports among NODES. NAMES: name bound by `from M import h [as g]` -> (M, h), M keeps its leading dots. MODULES: name bound by `import M [as N]` -> M."""
    names: dict[str, tuple[str, str]] = {}
    modules: dict[str, str] = {}
    for n in nodes:
        if isinstance(n, ast.ImportFrom):
            module = "." * n.level + (n.module or "")
            for alias in n.names:
                names[alias.asname or alias.name] = (module, alias.name)
        elif isinstance(n, ast.Import):
            for alias in n.names:
                modules[alias.asname or alias.name] = alias.name
    return names, modules


def _join_module(module, name):
    """The module path of submodule NAME inside MODULE: `tests` + `helpers` -> `tests.helpers`; a dots-only MODULE keeps its relative form (`.` + `helpers` -> `.helpers`)."""
    return f"{module}{name}" if module.endswith(".") else f"{module}.{name}"


def _bindings_in(func, outer):
    """OUTER (module-scope bindings) overlaid with the imports inside FUNC; an import of FUNC hides the OUTER binding of the same name."""
    names, modules = _bindings(ast.walk(func))
    local = names.keys() | modules.keys()
    return (
        {k: v for k, v in outer[0].items() if k not in local} | names,
        {k: v for k, v in outer[1].items() if k not in local} | modules,
    )


def _imported_targets(func, bindings) -> list[tuple[str, str]]:
    """-> the (module, name) candidates the call FUNC may target through an import: `g()` for `from M import h as g`; `N.h()` for `import M as N`; `m.h()` for `from P import m` (the submodule P.m, then h inside it). Empty when no import is involved."""
    names, modules = bindings
    if isinstance(func, ast.Name):
        return [names[func.id]] if func.id in names else []
    if isinstance(func, ast.Attribute):
        base = _dotted(func.value)
        if base is None:
            return []
        if base in modules:
            return [(modules[base], func.attr)]
        if base in names:
            pkg, sub = names[base]
            return [(_join_module(pkg, sub), func.attr)]
    return []


def _imported_checks(node, bindings, reader):
    """True when NODE calls an imported helper that READER (module, name -> module source text or None) resolves and that checks directly. The helper module is parsed, never imported."""
    if reader is None:
        return False
    for sub in ast.walk(node):
        if not isinstance(sub, ast.Call):
            continue
        for module, name in _imported_targets(sub.func, bindings):
            text = reader(module, name)
            if text is None:
                continue
            try:
                helper = _module_defs(ast.parse(text)).get(name)
            except (SyntaxError, ValueError):
                continue
            if helper is not None and _direct(helper):
                return True
    return False


def _module_defs(tree):
    """name -> def of the module-level functions of TREE: what `from M import name` can bind."""
    defs: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defs.setdefault(n.name, n)
    return defs


def _helpers(tree):
    """name -> def of the functions defined in the module: module-level and directly inside a module-level class."""
    helpers: dict[str, ast.FunctionDef | ast.AsyncFunctionDef] = {}
    for n in tree.body:
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
            helpers.setdefault(n.name, n)
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
        for n in cls.body:
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)):
                helpers.setdefault(n.name, n)
    return helpers


def _tests(tree):
    """The test functions of a module: module-level and directly inside a module-level class; the name starts with `test`."""
    funcs = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
        funcs.extend(n for n in cls.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)))
    return [f for f in funcs if f.name.startswith("test")]


def _marked(func, lines, marker):
    """True when the def line or the line above it holds the marker comment."""
    above = lines[func.lineno - 2] if func.lineno >= EMPTY_TEST_MARKER_MIN_LINE else ""
    return marker in lines[func.lineno - 1] or marker in above


def find(source, path, marker=EMPTY_TEST_MARKER_DEFAULT, reader: ImportReader | None = None):
    """-> [(name, line)] of the test functions of SOURCE (the text of file PATH) that hold no assertion and carry no marker. READER, when given, resolves an imported helper to its module text (one level, never imported). A syntax error -> []."""
    try:
        tree = ast.parse(source, filename=path)
    except SyntaxError:
        return []
    lines = source.splitlines()
    helpers = _helpers(tree)
    bindings = _bindings(_module_scope(tree))
    return [(f.name, f.lineno) for f in _tests(tree) if not _checks(f, helpers, _bindings_in(f, bindings), reader) and not _marked(f, lines, marker)]


def _import_reader(cwd, path, file_re):
    """-> ImportReader for the test file PATH in the repo CWD: a dotted module resolves to its `.py` or package `__init__.py` under CWD (leading dots: relative to PATH's folder; no dots: each ancestor folder of PATH up to the repo root, nearest first). Reads the text only, never imports, and only of a test source: the resolved file must sit under a tests folder or match FILE_RE (the `empty_test_file_re` setting). Missing, outside CWD, not a test source or unreadable -> None."""
    root = os.path.realpath(cwd)
    test_dir = os.path.dirname(os.path.join(root, path))

    def bases(level):
        if level:
            base = test_dir
            for _ in range(level - 1):
                base = os.path.dirname(base)
            return [base]
        folders = []
        base = test_dir
        while base != root and base.startswith(root + os.sep):
            folders.append(base)
            base = os.path.dirname(base)
        return [*folders, root]

    def read(module, _name):
        level = len(module) - len(module.lstrip("."))
        rel = module[level:].replace(".", os.sep)
        if not rel:
            return None
        for base in bases(level):
            for cand in (f"{rel}.py", os.path.join(rel, "__init__.py")):
                full = os.path.realpath(os.path.join(base, cand))
                rel_repo = os.path.relpath(full, root).replace(os.sep, "/")
                if full.startswith(root + os.sep) and os.path.isfile(full) and (AFFECTED_TEST_DIRS & set(rel_repo.split("/")[:-1]) or file_re.search(rel_repo)):
                    try:
                        return read_text(full)
                    except (OSError, UnicodeDecodeError):
                        return None
        return None

    return read


def empty_test_findings(cwd, d, diff):
    """-> (FAIL note naming each test function the job diff's test files hold with no assertion, skip note). The test files are the changed files matching
    `empty_test_file_re` that exist in cwd. Off when the `empty_test_gate` key of pipeline.json is false; no job diff -> no finding, the skip note
    NO_DIFF_NOTE. The finder reads Python only: a test file in another language is named in the note TESTS_UNREAD_NOTE."""
    cfg = project(d)
    if not cfg.get(EMPTY_TEST_KEY, EMPTY_TEST_DEFAULT):
        return "", ""
    if diff is None:
        return "", NO_DIFF_NOTE
    if not diff:
        return "", ""
    file_re, marker = re.compile(cfg.get(EMPTY_TEST_FILE_KEY, EMPTY_TEST_FILE_RE)), cfg.get(EMPTY_TEST_MARKER_KEY, EMPTY_TEST_MARKER_DEFAULT)
    msgs, unread = [], []
    for path in gitx.added_lines(diff):
        full = os.path.join(cwd, path)
        if not path.endswith(".py") and is_test_file(path) and os.path.isfile(full):
            unread.append(path)
            continue
        if not file_re.search(path) or not os.path.isfile(full):
            continue
        for name, line in find(read_text(full), path, marker, _import_reader(cwd, path, file_re)):
            msgs.append(f"FAIL empty test: {path}:{line} {name} has no assert, raises check or mock assertion")
    return "\n".join(msgs), TESTS_UNREAD_NOTE.format(n=len(unread), files=" ".join(unread)) if unread else ""
