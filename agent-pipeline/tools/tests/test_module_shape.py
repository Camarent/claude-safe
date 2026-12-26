"""Module shape: import direction (no import cycle among the pipeline package's modules, nor between pipeline and the top-level scripts) and module size (every Python file under the tools dir stays under LINE_LIMIT lines)."""

import ast
import math
import os
import tomllib
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(TOOLS, "pipeline")


def _edges():
    """-> {module: set(module)} over pipeline.* and the top-level scripts, function-level imports included."""
    tops = {f[:-3] for f in os.listdir(TOOLS) if f.endswith(".py")}
    mods = {f"pipeline.{f[:-3]}" for f in os.listdir(PKG) if f.endswith(".py") and f != "__init__.py"}
    graph = {}
    files = [(m, os.path.join(PKG, m.split(".")[1] + ".py")) for m in mods] + [(t, os.path.join(TOOLS, t + ".py")) for t in tops]
    for name, path in files:
        with open(path, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        out = set()
        for n in ast.walk(tree):
            if isinstance(n, ast.ImportFrom) and n.level == 1 and name.startswith("pipeline."):
                for al in n.names:
                    out.add(f"pipeline.{n.module}" if n.module else f"pipeline.{al.name}")
            elif isinstance(n, ast.ImportFrom) and n.level == 0 and n.module:
                if n.module == "pipeline":
                    out.update(f"pipeline.{al.name}" for al in n.names)
                else:
                    out.add(n.module)
            elif isinstance(n, ast.Import):
                out.update(al.name for al in n.names)
        graph[name] = {o for o in out if o in mods or o in tops}
    return graph


def _cycle(graph):
    state = {}

    def visit(n, path):
        state[n] = 1
        for m in sorted(graph.get(n, ())):
            if state.get(m) == 1:
                return [*path[path.index(m) :], n, m] if m in path else [n, m]
            if m not in state and (c := visit(m, [*path, n])):
                return c
        state[n] = 2
        return None

    for n in sorted(graph):
        if n not in state and (c := visit(n, [])):
            return c
    return None


class ImportCycleTest(unittest.TestCase):
    def test_no_cycles(self):
        self.assertIsNone(_cycle(_edges()))

    def test_cycle_finder_sees_a_cycle(self):
        self.assertIsNotNone(_cycle({"a": {"b"}, "b": {"a"}}))


# lazy, try-guarded entry points that need the model part (goal and phase digests); everything else must work with Strata down
# steps.py still imports with_docs/with_tests from plan_context (R10 owns steps.py: switch it to search.leads_docs, then drop it here)
MODEL_ENTRY = {"plan_run.py", "cli_feature.py", "context_fallback.py"}  # context_fallback: the Haiku fill reads plan_context.REQUEST_PATH_RE


def _imports_plan_context(path):
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and (
            n.module == "localmodel.plan_context" or (n.module == "localmodel" and any(a.name == "plan_context" for a in n.names))
        ):
            return True
        if isinstance(n, ast.Import) and any(a.name == "localmodel.plan_context" for a in n.names):
            return True
    return False


class CoreNeedsNoModelTest(unittest.TestCase):
    def test_pipeline_and_audit_do_not_import_plan_context(self):
        bad = []
        for sub in ("pipeline", "audit"):
            d = os.path.join(TOOLS, sub)
            bad += [f"{sub}/{f}" for f in sorted(os.listdir(d)) if f.endswith(".py") and f not in MODEL_ENTRY and _imports_plan_context(os.path.join(d, f))]
        self.assertEqual(bad, [])


LINE_LIMIT = 500
# the present exceptions: {path relative to the tools dir: weighted line count}, the files of LINE_LIMIT or more. It only shrinks: a file may have that many lines or fewer, and an entry for a file under LINE_LIMIT fails.
SIZE_BASELINE = {
    "pipeline/briefs.py": 518,
    "pipeline/cli_feature.py": 525,
    "pipeline/configuration/planning.py": 608,
    "pipeline/plan_check_task.py": 508,
    "pipeline/plan_run.py": 511,
}


def _py_files():
    """-> sorted relative posix paths of every .py file under the tools dir, tests folders and __pycache__ skipped."""
    out = []
    for root, dirs, files in os.walk(TOOLS):
        dirs[:] = [d for d in dirs if d not in ("tests", "__pycache__")]
        for f in files:
            if f.endswith(".py"):
                out.append(os.path.relpath(os.path.join(root, f), TOOLS).replace(os.sep, "/"))
    return sorted(out)


def _line_limit():
    """-> the [tool.ruff] line-length of the repo pyproject: the length a line counts against."""
    with open(os.path.join(TOOLS, os.pardir, os.pardir, "pyproject.toml"), "rb") as fh:
        return tomllib.load(fh)["tool"]["ruff"]["line-length"]


def _weighted_count(text, limit):
    """-> the weighted line count of TEXT: a line counts ceil(len / limit) lines, at least 1."""
    return sum(max(1, math.ceil(len(line.rstrip("\r\n")) / limit)) for line in text.splitlines(keepends=True))


def _line_count(rel):
    with open(os.path.join(TOOLS, rel), encoding="utf-8") as fh:
        return _weighted_count(fh.read(), _line_limit())


class ModuleSizeTest(unittest.TestCase):
    def test_long_line_counts_as_several(self):
        self.assertEqual(_weighted_count("x" * 321 + "\n", _line_limit()), 3)

    def test_every_module_under_limit_or_baselined(self):
        counts = {rel: _line_count(rel) for rel in _py_files()}
        unexpected = {rel: n for rel, n in counts.items() if n >= LINE_LIMIT and rel not in SIZE_BASELINE}
        self.assertEqual(unexpected, {}, f"modules of {LINE_LIMIT} lines or more, not in SIZE_BASELINE")

    def test_baseline_only_shrinks(self):
        for rel, max_lines in SIZE_BASELINE.items():
            with self.subTest(module=rel):
                self.assertTrue(os.path.isfile(os.path.join(TOOLS, rel)), f"{rel} is gone: drop its SIZE_BASELINE entry")
                n = _line_count(rel)
                self.assertGreaterEqual(n, LINE_LIMIT, f"{rel} has {n} lines, under the limit: drop its SIZE_BASELINE entry")
                self.assertLessEqual(n, max_lines, f"{rel} has {n} lines, baseline is {max_lines}")


if __name__ == "__main__":
    unittest.main()
