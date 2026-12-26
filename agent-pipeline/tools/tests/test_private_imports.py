"""Private names across modules: a `_x` name (not `__x`) that one scanned module uses from another is a hit, keyed by owner TAB user path TAB name. The keys live in a shrink-only baseline: a new key fails, a gone key fails. Run as a script: no argument checks the tree, `--write` shrinks the baseline."""

import argparse
import ast
import sys
import tempfile
import textwrap
import unittest
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

TOOLS_ROOT = "agent-pipeline/tools"
SCAN_ROOTS = (TOOLS_ROOT, "scripts")
TESTS_PREFIX = "agent-pipeline/tools/tests/"
BASELINE = "agent-pipeline/tools/tests/private_imports_baseline.txt"
LABEL = "private-names"
HEADER = (
    "Private names used across modules: owner TAB user path TAB name, one line per key.",
    "Shrink only: `scripts/dev.sh privnames --write` drops fixed keys and never adds one.",
)
ACCESS_CALLS = frozenset({"setattr", "getattr"})
REPO_ROOT = Path(__file__).resolve().parents[3]

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import baseline_diff


@dataclass(frozen=True, slots=True)
class Module:
    """One scanned file: its dotted name, repo path, package (for relative imports) and the names it binds."""

    name: str
    path: str
    package: str
    tree: ast.Module
    defined: frozenset[str]
    from_names: Mapping[str, tuple[str, str]]
    module_names: Mapping[str, str]


def _is_private(name: str) -> bool:
    return name.startswith("_") and not name.startswith("__")


def _module_name(rel: str) -> tuple[str, str]:
    """-> (dotted name, package) of the repo-relative file `rel`; tools files are named from the tools folder."""
    if rel.startswith(TOOLS_ROOT + "/"):
        rel = rel[len(TOOLS_ROOT) + 1 :]
    parts = PurePosixPath(rel).with_suffix("").parts
    if parts[-1] == "__init__":
        parts = parts[:-1]
        name = ".".join(parts)
        return name, name
    name = ".".join(parts)
    return name, name.rpartition(".")[0]


def _target_names(target: ast.expr) -> set[str]:
    if isinstance(target, ast.Name):
        return {target.id}
    if isinstance(target, (ast.Tuple, ast.List)):
        return set().union(*(_target_names(elt) for elt in target.elts))
    return set()


def _blocks(stmt: ast.stmt) -> list[list[ast.stmt]]:
    """-> the statement lists nested in an if, try or with statement."""
    blocks = [getattr(stmt, "body", []), getattr(stmt, "orelse", []), getattr(stmt, "finalbody", [])]
    blocks += [handler.body for handler in getattr(stmt, "handlers", [])]
    return blocks


def _defined_names(body: Iterable[ast.stmt]) -> set[str]:
    """-> the module-level names a body defines: def, class and assignments, also inside if, try and with."""
    names: set[str] = set()
    for stmt in body:
        if isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(stmt.name)
        elif isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                names |= _target_names(target)
        elif isinstance(stmt, ast.AnnAssign):
            names |= _target_names(stmt.target)
        elif isinstance(stmt, (ast.If, ast.Try, ast.TryStar, ast.With)):
            for block in _blocks(stmt):
                names |= _defined_names(block)
    return names


def _absolute(node: ast.ImportFrom, package: str) -> str:
    """-> the absolute module a from-import reads, resolving relative levels against `package`."""
    if not node.level:
        return node.module or ""
    parts = package.split(".") if package else []
    keep = parts[: len(parts) - (node.level - 1)]
    return ".".join([*keep, *([node.module] if node.module else [])])


def _parse(rel: str, source: str) -> Module:
    tree = ast.parse(source, filename=rel)
    name, package = _module_name(rel)
    from_names: dict[str, tuple[str, str]] = {}
    module_names: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            src = _absolute(node, package)
            for alias in node.names:
                from_names[alias.asname or alias.name] = (src, alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    module_names[alias.asname] = alias.name
                else:
                    head = alias.name.split(".")[0]
                    module_names[head] = head
    return Module(
        name=name,
        path=rel,
        package=package,
        tree=tree,
        defined=frozenset(_defined_names(tree.body)),
        from_names=from_names,
        module_names=module_names,
    )


def scan_modules(root: Path) -> dict[str, Module]:
    """-> every .py file under the scan roots of `root`, keyed by dotted module name."""
    modules: dict[str, Module] = {}
    for base in SCAN_ROOTS:
        for path in sorted((root / base).rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            rel = path.relative_to(root).as_posix()
            mod = _parse(rel, path.read_text(encoding="utf-8"))
            modules[mod.name] = mod
    return modules


def owner(modules: Mapping[str, Module], mod_name: str, name: str, seen: tuple[str, ...] = ()) -> str:
    """-> the module that defines `name`, following the re-export chain; `mod_name` when it defines or does not bind the name."""
    mod = modules[mod_name]
    if name in mod.defined or name not in mod.from_names or mod_name in seen:
        return mod_name
    src, src_name = mod.from_names[name]
    if src not in modules:
        return src
    return owner(modules, src, src_name, (*seen, mod_name))


def _dotted(node: ast.expr) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        inner = _dotted(node.value)
        return f"{inner}.{node.attr}" if inner else None
    return None


def _expand(mod: Module, dotted: str) -> str:
    """-> the module a dotted alias chain names in `mod`, or "" when its head is not an import."""
    head, _, rest = dotted.partition(".")
    if head in mod.module_names:
        base = mod.module_names[head]
    elif head in mod.from_names:
        src, src_name = mod.from_names[head]
        base = f"{src}.{src_name}" if src else src_name
    else:
        return ""
    return f"{base}.{rest}" if rest else base


def _str(node: ast.expr) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _callee(func: ast.expr) -> str | None:
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _call_uses(mod: Module, node: ast.Call) -> Iterator[tuple[str, str]]:
    """-> (module, name) for a setattr, getattr or patch.object call on a module, and for a patch("mod.name") string."""
    func = node.func
    is_patch_object = isinstance(func, ast.Attribute) and func.attr == "object" and (_dotted(func.value) or "").split(".")[-1] == "patch"
    if (isinstance(func, ast.Name) and func.id in ACCESS_CALLS) or is_patch_object:
        if len(node.args) >= 2 and _str(node.args[1]) is not None:
            yield _expand(mod, _dotted(node.args[0]) or ""), _str(node.args[1]) or ""
    elif _callee(func) == "patch" and node.args and _str(node.args[0]) is not None:
        target = _str(node.args[0]) or ""
        module, _, name = target.rpartition(".")
        yield module, name


def _uses(mod: Module, node: ast.AST) -> Iterator[tuple[str, str]]:
    """-> (module, name) for each import, attribute or call in `node` that may reach a private name."""
    if isinstance(node, ast.ImportFrom):
        src = _absolute(node, mod.package)
        for alias in node.names:
            yield src, alias.name
    elif isinstance(node, ast.Attribute):
        yield _expand(mod, _dotted(node.value) or ""), node.attr
    elif isinstance(node, ast.Call):
        yield from _call_uses(mod, node)


def _is_hit(modules: Mapping[str, Module], mod: Module, target: str, name: str) -> bool:
    """-> True when `mod` uses private `name` of the scanned module `target`: tests may use the names their module defines."""
    if target not in modules or target == mod.name or not _is_private(name):
        return False
    if not mod.path.startswith(TESTS_PREFIX):
        return True
    return name not in modules[target].defined


def hits_in(modules: Mapping[str, Module], mod: Module) -> set[str]:
    """-> the baseline keys of the private cross-module uses in `mod`, one per distinct key."""
    keys: set[str] = set()
    for node in ast.walk(mod.tree):
        for target, name in _uses(mod, node):
            if _is_hit(modules, mod, target, name):
                keys.add(baseline_diff.hit_line(owner(modules, target, name), mod.path, name))
    return keys


def scan_keys(root: Path) -> set[str]:
    """-> the baseline keys of every private cross-module use under the scan roots of `root`."""
    modules = scan_modules(root)
    keys: set[str] = set()
    for mod in modules.values():
        keys |= hits_in(modules, mod)
    return keys


def compare_to_baseline(root: Path) -> tuple[list[str], list[str]]:
    """-> (new, gone) keys of `root` against its baseline file; a missing file is an empty baseline."""
    counts = baseline_diff.read(str(root / BASELINE))
    return baseline_diff.compare(sorted(scan_keys(root)), counts)


def write_baseline(root: Path) -> list[str]:
    """Shrink-only write: keep the current keys the baseline already lists; with no baseline file, write every current key. -> the written keys."""
    path = root / BASELINE
    current = scan_keys(root)
    if path.exists():
        current &= set(baseline_diff.read(str(path)))
    keys = sorted(current)
    path.parent.mkdir(parents=True, exist_ok=True)
    baseline_diff.write(str(path), keys, "\n".join(HEADER))
    return keys


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="check private cross-module names against the baseline")
    ap.add_argument("--write", action="store_true", help="shrink the baseline to the current keys it lists")
    a = ap.parse_args(argv)
    if a.write:
        keys = write_baseline(REPO_ROOT)
        print(f"{LABEL}: wrote {len(keys)} keys to {BASELINE}")
        return 0
    new, gone = compare_to_baseline(REPO_ROOT)
    for line in baseline_diff.report(new, gone, LABEL):
        print(line)
    return 1 if new or gone else 0


def _tree(root: Path, files: Mapping[str, str]) -> None:
    for rel, text in files.items():
        path = root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(text), encoding="utf-8")


IMPL = "def _x():\n    return 1\n\n\ndef _y():\n    return 2\n"
USER = "agent-pipeline/tools/user.py"
TESTS = "agent-pipeline/tools/tests"

FORMS = {
    "from-import": "from impl import _x\n",
    "alias-attribute": "import impl as m\nm._x\n",
    "patch-object": "from unittest import mock\nimport impl\nmock.patch.object(impl, '_x')\n",
    "setattr": "import impl\nsetattr(impl, '_x', 1)\n",
    "getattr": "import impl\ngetattr(impl, '_x')\n",
    "patch-string": "from unittest import mock\nmock.patch('impl._x')\n",
}


class PrivateNamesTest(unittest.TestCase):
    def scratch(self) -> Path:
        """A temp tree that is removed when the test ends."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Path(tmp.name)

    def test_each_form_is_reported(self) -> None:
        """Every violation form on a scanned module alias gives the key of its owner, the user path and the name."""
        for form, text in FORMS.items():
            with self.subTest(form=form):
                root = self.scratch()
                _tree(root, {"agent-pipeline/tools/impl.py": IMPL, USER: text})
                self.assertEqual(scan_keys(root), {baseline_diff.hit_line("impl", USER, "_x")})

    def test_owner_access_allowed_facade_access_reported(self) -> None:
        """In tests, the owner's own private name is allowed; a facade that only re-exports it is a hit keyed by the owner."""
        root = self.scratch()
        _tree(
            root,
            {
                "agent-pipeline/tools/impl.py": IMPL,
                "agent-pipeline/tools/facade.py": "from impl import _x\n",
                f"{TESTS}/test_owner.py": "import impl\nimpl._x()\n",
                f"{TESTS}/test_facade.py": "import facade\nfacade._x()\n",
            },
        )
        self.assertEqual(
            scan_keys(root),
            {
                baseline_diff.hit_line("impl", "agent-pipeline/tools/facade.py", "_x"),
                baseline_diff.hit_line("impl", f"{TESTS}/test_facade.py", "_x"),
            },
        )

    def test_tree_matches_baseline(self) -> None:
        """The committed tree lists exactly its baseline keys: no new private cross-module name, no gone key."""
        new, gone = compare_to_baseline(REPO_ROOT)
        self.assertEqual((new, gone), ([], []), baseline_diff.report(new, gone, LABEL))

    def test_write_only_shrinks(self) -> None:
        """--write keeps the baseline's keys that still occur and never adds a new key."""
        root = self.scratch()
        _tree(
            root,
            {
                "agent-pipeline/tools/impl.py": IMPL,
                "agent-pipeline/tools/a.py": "from impl import _x\n",
                "agent-pipeline/tools/b.py": "from impl import _y\n",
            },
        )
        key_a = baseline_diff.hit_line("impl", "agent-pipeline/tools/a.py", "_x")
        _tree(root, {BASELINE: f"{key_a}\t1\n"})
        write_baseline(root)
        self.assertEqual(set(baseline_diff.read(str(root / BASELINE))), {key_a})

    def test_write_all_when_file_missing(self) -> None:
        """With no baseline file, --write writes every current key."""
        root = self.scratch()
        _tree(
            root,
            {
                "agent-pipeline/tools/impl.py": IMPL,
                "agent-pipeline/tools/a.py": "from impl import _x\n",
                "agent-pipeline/tools/b.py": "from impl import _y\n",
            },
        )
        self.assertEqual(write_baseline(root), sorted(scan_keys(root)))
        self.assertEqual(len(baseline_diff.read(str(root / BASELINE))), 2)

    def test_new_private_import_fails(self) -> None:
        """One new private import fails the comparison; a dunder name and self._x report nothing."""
        root = self.scratch()
        _tree(
            root,
            {
                "agent-pipeline/tools/impl.py": IMPL,
                USER: "from impl import _x\n",
                "agent-pipeline/tools/other.py": ("from impl import __doc__\n\n\nclass A:\n    def f(self):\n        return self._x\n"),
            },
        )
        new, gone = compare_to_baseline(root)
        self.assertEqual(new, [baseline_diff.hit_line("impl", USER, "_x")])
        self.assertEqual(gone, [])


if __name__ == "__main__":
    sys.exit(main())
