"""Cite check at plan time: `path:line` cites in a task text must point at real lines and symbols."""

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import cite_check


def progress_py(def_line=136):
    """progress.py with `save_progress` defined at def_line (filler comments before it)."""
    return "\n".join(["# filler"] * (def_line - 1) + ["def save_progress(state):", "    pass"]) + "\n"


def cite_msgs(wt, text, where="core.md:1"):
    """-> the message of each cite in text that does not hold, labelled as the plan check labels it."""
    out = []
    for path, line, end, before in cite_check.cites(text):
        label = f"{where} cites {path}:{line}" + (f"-{end}" if end else "")
        msg = cite_check._cite_msg(wt, label, path, line, end, before)
        if msg:
            out.append(msg)
    return out


class CiteCheck(unittest.TestCase):
    def tree(self, files):
        d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        for name, text in files.items():
            (d / name).parent.mkdir(parents=True, exist_ok=True)
            (d / name).write_text(text, encoding="utf-8")
        return str(d)

    def test_wrong_cite_names_real_place(self):
        wt = self.tree({"progress.py": progress_py(136)})
        self.assertEqual(
            cite_msgs(wt, "`save_progress` (progress.py:82) runs the save", "core.md:153"),
            ["core.md:153 cites progress.py:82 but save_progress is at 136"],
        )

    def test_correct_cite_no_message(self):
        wt = self.tree({"progress.py": progress_py(136)})
        self.assertEqual(cite_msgs(wt, "`save_progress` (progress.py:136) runs the save", "core.md:153"), [])

    def test_symbol_outside_window_is_flagged(self):
        # the symbol sits 10 lines from the cite: outside the window of 3 (fixed here, not read from the constant), so flagged
        wt = self.tree({"progress.py": progress_py(92)})
        self.assertEqual(
            cite_msgs(wt, "`save_progress` (progress.py:82)", "core.md:5"),
            ["core.md:5 cites progress.py:82 but save_progress is at 92"],
        )

    def test_symbol_not_found(self):
        wt = self.tree({"progress.py": progress_py(136)})
        self.assertEqual(cite_msgs(wt, "`ghost` (progress.py:82)", "core.md:7"), ["core.md:7 cites progress.py:82: symbol not found in progress.py"])

    def test_cite_outside_worktree_not_read(self):
        base = self.tree({"secret.py": "# x\n", "wt/keep.py": ""})
        wt = os.path.join(base, "wt")
        self.assertEqual(
            cite_msgs(wt, "see ../secret.py:1"),
            ["core.md:1 cites ../secret.py:1 but ../secret.py is outside the worktree"],
        )

    def test_url_ignored(self):
        self.assertEqual(cite_check.cites("see https://host:80/x now"), [])
        wt = self.tree({"progress.py": progress_py(136)})
        self.assertEqual(cite_msgs(wt, "see https://host:80/x"), [])

    def test_line_beyond_eof(self):
        wt = self.tree({"progress.py": progress_py(136)})
        self.assertEqual(cite_msgs(wt, "see progress.py:500", "core.md:9"), ["core.md:9 cites progress.py:500 but progress.py has 137 lines"])

    def test_missing_file(self):
        wt = self.tree({})
        self.assertEqual(cite_msgs(wt, "see nope.py:4", "core.md:3"), ["core.md:3 cites nope.py:4 but nope.py is missing"])

    def test_bare_name_resolves_to_unique_file(self):
        wt = self.tree({"scripts/smoke/progress.py": progress_py(136)})
        self.assertEqual(cite_msgs(wt, "see progress.py:100", "core.md:9"), [])

    def test_bare_name_with_two_files_names_candidates(self):
        wt = self.tree({"a/progress.py": progress_py(136), "b/progress.py": progress_py(136)})
        self.assertEqual(
            cite_msgs(wt, "see progress.py:100", "core.md:9"),
            ["core.md:9 cites progress.py:100 but progress.py is ambiguous: a/progress.py, b/progress.py"],
        )

    def test_bare_name_prefers_root_file_over_nested_same_name(self):
        wt = self.tree({"progress.py": progress_py(136), "a/progress.py": progress_py(136)})
        self.assertEqual(cite_msgs(wt, "see progress.py:100", "core.md:9"), [])

    def test_bare_name_ignores_dev_cache_dir(self):
        wt = self.tree({".uv/venv/lib/progress.py": progress_py(136), "scripts/smoke/progress.py": progress_py(136)})
        self.assertEqual(cite_msgs(wt, "see progress.py:100", "core.md:9"), [])

    def test_bare_name_with_no_match_stays_missing(self):
        wt = self.tree({"a/other.py": progress_py(136)})
        self.assertEqual(cite_msgs(wt, "see progress.py:100", "core.md:9"), ["core.md:9 cites progress.py:100 but progress.py is missing"])

    def test_range_end_checked(self):
        wt = self.tree({"progress.py": progress_py(136)})
        self.assertEqual(
            cite_msgs(wt, "see progress.py:130-200"),
            ["core.md:1 cites progress.py:130-200 but progress.py has 137 lines"],
        )

    def test_line_past_end_in_prose_flagged(self):
        wt = self.tree({"a.py": "x = 1\n" * 5})
        self.assertEqual(cite_msgs(wt, "the cite a.py:900 is wrong"), ["core.md:1 cites a.py:900 but a.py has 5 lines"])


if __name__ == "__main__":
    unittest.main()
