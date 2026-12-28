"""pr_land: after the fast-forward of the main checkout nothing starts a cs-* launcher or a tools script.

The land replaces the tool files the running session uses, so a process started after that step would run new code.
Every process start is recorded through a patched subprocess.Popen and os.exec*/os.spawn*/os.system; a start that is not git
is refused (FileNotFoundError), so nothing non-git ever runs.
"""

import ast
import os
import subprocess
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(TESTS_DIR)
PIPELINE_DIR = os.path.join(TOOLS_DIR, "pipeline")
sys.path.insert(0, TOOLS_DIR)
from pipeline import pr_land
from tests.support.gitrepo import git

REAL_POPEN = subprocess.Popen


class Spawns:
    """Argv of every process start since the recorder was made; a non-git start is refused."""

    def __init__(self):
        self.argv: list[list[str]] = []

    def record(self, argv):
        argv = [str(x) for x in argv]
        self.argv.append(argv)
        if os.path.basename(argv[0]) != "git":
            raise FileNotFoundError(argv[0])
        return argv


def _flat(args):
    """The strings of an os.exec*/os.spawn* call: path, arg0, args (a list) in order."""
    out = []
    for x in args:
        if isinstance(x, str):
            out.append(x)
        elif isinstance(x, (list, tuple)):
            out += [s for s in x if isinstance(s, str)]
    return out


class RecordedSpawns(unittest.TestCase):
    """Record every process start of the land code; each one is refused unless it is git."""

    def setUp(self):
        self.spawns = Spawns()
        rec = self.spawns

        class RecordingPopen(REAL_POPEN):
            def __init__(self, args, *a, **k):
                rec.record(args if isinstance(args, (list, tuple)) else [args])
                super().__init__(args, *a, **k)

        self.patch(mock.patch.object(subprocess, "Popen", RecordingPopen))
        self.patch(mock.patch.object(os, "system", side_effect=lambda cmd: rec.record(cmd.split())))
        for name in [n for n in dir(os) if n.startswith(("exec", "spawn")) and callable(getattr(os, n))]:
            self.patch(mock.patch.object(os, name, side_effect=lambda *a, **_k: rec.record(_flat(a))))

    def patch(self, p):
        p.start()
        self.addCleanup(p.stop)

    def tempdir(self) -> str:
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        return td.name

    def work_repo(self, root) -> str:
        """Main checkout with master (a base commit) and stage/s (one commit on top of it); origin is set when ORIGIN is given."""
        work = os.path.join(root, "work")
        git(root, "init", "-q", "-b", "master", work)
        with open(os.path.join(work, "a.txt"), "w", encoding="utf-8") as f:
            f.write("base\n")
        git(work, "add", "-A")
        git(work, "commit", "-q", "-m", "base")
        git(work, "checkout", "-q", "-b", "stage/s")
        with open(os.path.join(work, "b.txt"), "w", encoding="utf-8") as f:
            f.write("stage\n")
        git(work, "add", "-A")
        git(work, "commit", "-q", "-m", "stage")
        git(work, "checkout", "-q", "master")
        return work


class FastForwardPath(RecordedSpawns):
    """pr_land.branch_cleanup on a repo whose origin/master holds the squash of stage/s: the ff of the main checkout."""

    def build(self):
        root = self.tempdir()
        origin = os.path.join(root, "origin.git")
        git(root, "init", "-q", "--bare", "-b", "master", origin)
        work = self.work_repo(root)
        git(work, "remote", "add", "origin", origin)
        git(work, "push", "-q", "origin", "master", "stage/s")
        other = os.path.join(root, "other")
        git(root, "clone", "-q", origin, other)
        git(other, "merge", "-q", "--squash", "origin/stage/s")
        git(other, "commit", "-q", "-m", "squash stage/s")
        git(other, "push", "-q", "origin", "master")
        git(work, "fetch", "-q", "origin")  # origin/master now holds the squash; local master is behind it
        return work

    def test_nothing_starts_after_the_fast_forward(self):
        work = self.build()
        a = SimpleNamespace(dir=work, stage="s", name="s")
        note = pr_land.branch_cleanup(a, work, {}, "stage/s")
        self.assertIn("master fast-forwarded", note)
        self.assertEqual(git(work, "rev-parse", "master"), git(work, "rev-parse", "origin/master"))
        ff = [i for i, argv in enumerate(self.spawns.argv) if "merge" in argv and "--ff-only" in argv]
        self.assertTrue(ff, f"no merge --ff-only recorded: {self.spawns.argv}")
        after = self.spawns.argv[ff[0] + 1 :]
        self.assertEqual([argv for argv in after if os.path.basename(argv[0]) != "git"], [], "a non-git process starts after the fast-forward")
        self.assertFalse([argv for argv in after if os.path.basename(argv[0]).startswith("cs-")])


class LocalSquashPath(RecordedSpawns):
    """pr_land._local_merge_repo: the squash of stage/s into master and its commit, git processes only."""

    def test_only_git_starts_after_the_squash(self):
        work = self.work_repo(self.tempdir())
        note = pr_land._local_merge_repo(work, {}, "stage/s", "s", work)
        self.assertIn("squashed stage/s into master", note)
        self.assertEqual(git(work, "log", "-1", "--format=%s", "master"), "chore(s): squash stage branch stage/s")
        self.assertIn("Co-Authored-By:", git(work, "log", "-1", "--format=%B", "master"))
        sq = [i for i, argv in enumerate(self.spawns.argv) if "merge" in argv and "--squash" in argv]
        self.assertTrue(sq, f"no merge --squash recorded: {self.spawns.argv}")
        after = self.spawns.argv[sq[0] + 1 :]
        self.assertEqual([argv for argv in after if os.path.basename(argv[0]) != "git"], [], "a non-git process starts after the squash")


class ReachableFunctionsHaveNoCsLiteral(unittest.TestCase):
    """Static: no function reachable from pr_land.py names a cs-* launcher in a string constant."""

    @staticmethod
    def _tree(mod):
        for path in (os.path.join(PIPELINE_DIR, mod + ".py"), os.path.join(PIPELINE_DIR, mod, "__init__.py")):
            if os.path.isfile(path):
                with open(path, encoding="utf-8") as f:
                    return ast.parse(f.read(), path)
        return None  # not a pipeline module (stdlib or third party): nothing to read

    @staticmethod
    def _defs(tree):
        return {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}

    @staticmethod
    def _imports(tree):
        """Local name -> (module, attribute), attribute None for a module (`from . import m`)."""
        out = {}
        for node in tree.body:
            if isinstance(node, ast.ImportFrom) and node.level == 1:
                for al in node.names:
                    out[al.asname or al.name] = (al.name, None) if node.module is None else (node.module, al.name)
        return out

    def reachable(self):
        found, todo = {}, [("pr_land", name) for name in self._defs(self._tree("pr_land"))]
        while todo:
            mod, name = todo.pop()
            if (mod, name) in found:
                continue
            tree = self._tree(mod)
            node = self._defs(tree).get(name) if tree else None
            if node is None:
                continue
            found[(mod, name)] = node
            defs, imps = self._defs(tree), self._imports(tree)
            for call in ast.walk(node):
                if not isinstance(call, ast.Call):
                    continue
                f = call.func
                if isinstance(f, ast.Name):
                    if f.id in defs:
                        todo.append((mod, f.id))
                    elif f.id in imps and imps[f.id][1] is not None:
                        todo.append(imps[f.id])
                elif isinstance(f, ast.Attribute) and isinstance(f.value, ast.Name) and f.value.id in imps and imps[f.value.id][1] is None:
                    todo.append((imps[f.value.id][0], f.attr))
        return found

    def test_reachable_functions_reach_the_git_helpers(self):
        found = self.reachable()
        self.assertIn(("pr_land", "_prune_origin"), found)
        self.assertIn(("pr_base", "git"), found)  # the walk follows calls into the helper modules

    def test_no_reachable_function_names_a_cs_launcher(self):
        bad = []
        for (mod, name), node in self.reachable().items():
            for sub in ast.walk(node):
                if isinstance(sub, ast.Constant) and isinstance(sub.value, str) and sub.value.startswith("cs-"):
                    bad.append(f"{mod}.{name}: {sub.value!r}")
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
