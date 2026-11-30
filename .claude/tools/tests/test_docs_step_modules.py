"""final-docs brief: the writer finds code with lp nav, not a module list; the docs index check line stays."""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import phases

NAV_NOTE = "Locate code with `lp nav outline FILE` and `lp nav symbols NAME` (exact), not a modules list."


def _make_repo(root, modules):
    os.makedirs(os.path.join(root, "docs"))
    for mod in modules:
        os.makedirs(os.path.join(root, mod))
        with open(os.path.join(root, mod, "a.py"), "w", encoding="utf-8") as f:
            f.write("x = 1\n")


class DocsStepModules(unittest.TestCase):
    def _step_text(self, root, cfg=None):
        a = SimpleNamespace(stage="s1", dir=root)
        return phases._docs_step(a, cfg or {})["prompt"]

    def test_docs_step_stays_in_the_graph_as_final_docs(self):
        with tempfile.TemporaryDirectory() as root:
            _make_repo(root, ["alpha"])
            step = phases._docs_step(SimpleNamespace(stage="s1", dir=root), {})
        self.assertEqual((step["id"], step["agent"]), ("final-docs", "docs-writer"))

    def test_brief_tells_writer_to_use_lp_nav(self):
        with tempfile.TemporaryDirectory() as root:
            _make_repo(root, ["alpha", "beta"])
            text = self._step_text(root)
        self.assertIn(NAV_NOTE, text)
        self.assertNotIn("Index modules:", text)
        self.assertNotIn("fold the content", text)

    def test_brief_names_no_module_even_when_folders_exist(self):
        with tempfile.TemporaryDirectory() as root:
            _make_repo(root, ["alpha", "beta", "gamma"])
            text = self._step_text(root)
        self.assertNotIn("alpha (`alpha`)", text)
        self.assertNotIn("gamma (`gamma`)", text)

    def test_brief_tells_writer_to_run_docs_check(self):
        with tempfile.TemporaryDirectory() as root:
            _make_repo(root, ["alpha"])
            text = self._step_text(root)
        self.assertIn("Before VERDICT: DONE run `cs-docs-index --root <repo root> --check`", text)
        self.assertIn("`describes no existing module`", text)

    def test_no_docs_root_is_done_not_blocked(self):
        with tempfile.TemporaryDirectory() as root:
            _make_repo(root, ["alpha"])
            text = self._step_text(root)
        self.assertIn("no `docs:` line and the CLAUDE.md names no docs folder -> VERDICT: DONE with a one-line note, write nothing", text)
        self.assertNotIn("none found -> BLOCKED", text)

    def test_nav_note_follows_the_repo_setting_subfolder(self):
        with tempfile.TemporaryDirectory() as ws:
            os.makedirs(os.path.join(ws, "sub"))
            _make_repo(os.path.join(ws, "sub"), ["alpha", "beta"])
            text = self._step_text(ws, {"repo": "sub"})
        self.assertIn(NAV_NOTE, text)
        self.assertIn("Before VERDICT: DONE run `cs-docs-index", text)
