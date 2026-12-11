"""Shared wiring: every pipeline module the repo scripts import is also imported by a non-test file of the pipeline tools tree.

Shared pipeline behaviour must not be reachable only from a repo-local script: the tools tree has to use it too."""

import ast
import tempfile
import unittest
from pathlib import Path

from repo_layout import pipeline_src_dir, repo_root

PKG = "pipeline"
EXEMPT_PREFIXES = ("pipeline.configuration",)


def _module_name(path: Path, tools: Path) -> str:
    """-> dotted module name of path under the tools dir (a package's __init__ names the package)."""
    parts = list(path.relative_to(tools).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def _candidates(tree: ast.AST, module: str, is_package: bool) -> set[str]:
    """-> every dotted name an import in tree may bind: the module, and module.name for each imported name."""
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = ""
            if node.level:
                pkg = module if is_package else module.rpartition(".")[0]
                parts = pkg.split(".") if pkg else []
                parts = parts[: len(parts) - (node.level - 1)]
                base = ".".join(parts)
            target = ".".join(p for p in (base, node.module or "") if p)
            if target:
                out.add(target)
            out.update(f"{target}.{alias.name}" for alias in node.names if target)
    return out


def _parse(path: Path) -> ast.AST:
    with open(path, encoding="utf-8") as fh:
        return ast.parse(fh.read(), filename=str(path))


def _is_test(path: Path, tools: Path) -> bool:
    return path.name.startswith("test_") or "tests" in path.relative_to(tools).parts[:-1]


def unwired_findings(scripts: Path, tools: Path) -> list[str]:
    """-> one line per pipeline module that a repo script imports and no non-test tools file imports.

    Returns [] when the scripts dir is absent, so a repo without claude-safe scripts passes."""
    if not scripts.is_dir():
        return []
    pkg_dir = tools / PKG
    known = {_module_name(p, tools) for p in pkg_dir.rglob("*.py") if p.name != "__init__.py"}
    importers: dict[str, set[str]] = {}
    for path in sorted(tools.rglob("*.py")):
        if _is_test(path, tools):
            continue
        name = _module_name(path, tools)
        is_package = path.name == "__init__.py"
        for cand in _candidates(_parse(path), name, is_package):
            if cand in known:
                importers.setdefault(cand, set()).add(name)
    findings = []
    for path in sorted(scripts.rglob("*.py")):
        for cand in sorted(_candidates(_parse(path), "", False)):
            if cand not in known or cand.startswith(EXEMPT_PREFIXES):
                continue
            if not importers.get(cand):
                findings.append(f"{path.relative_to(scripts.parent)}: {cand} is imported by no non-test file of the pipeline tools tree")
    return findings


class SharedWiringTest(unittest.TestCase):
    def test_repo_scripts_use_only_wired_pipeline_modules(self):
        root = repo_root(__file__)
        self.assertEqual(unwired_findings(root / "scripts", pipeline_src_dir(root) / "tools"), [])

    def test_fixture_reports_unwired_module_by_name(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        scripts = root / "scripts"
        tools = root / "tools"
        scripts.mkdir()
        (tools / PKG).mkdir(parents=True)
        (tools / PKG / "__init__.py").write_text("", encoding="utf-8")
        (tools / PKG / "used.py").write_text("def f():\n    return 1\n", encoding="utf-8")
        (tools / PKG / "orphan.py").write_text("def g():\n    return 2\n", encoding="utf-8")
        (tools / "consumer.py").write_text("from pipeline.used import f\n", encoding="utf-8")
        (scripts / "tool.py").write_text("from pipeline import orphan\nfrom pipeline.used import f\n", encoding="utf-8")
        findings = unwired_findings(scripts, tools)
        self.assertEqual(len(findings), 1)
        self.assertIn("pipeline.orphan", findings[0])
        self.assertNotIn("pipeline.used", findings[0])

    def test_no_scripts_folder_reports_nothing(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "tools" / PKG).mkdir(parents=True)
        (root / "tools" / PKG / "orphan.py").write_text("", encoding="utf-8")
        self.assertEqual(unwired_findings(root / "scripts", root / "tools"), [])


if __name__ == "__main__":
    unittest.main()
