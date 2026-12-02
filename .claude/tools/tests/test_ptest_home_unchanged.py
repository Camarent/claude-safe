"""ptest home guard: a run that changes ~/.claude, ~/.local/bin or ~/.profile is named; an unchanged home passes. Uses a temp HOME."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import ptest

RELS = [".claude", ".local/bin", ".profile"]


class HomeUnchangedTest(unittest.TestCase):
    def make_home(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = tmp.name
        os.makedirs(os.path.join(home, ".claude", "sub"))
        os.makedirs(os.path.join(home, ".local", "bin"))
        with open(os.path.join(home, ".claude", "settings.json"), "w", encoding="utf-8") as f:
            f.write("{}")
        with open(os.path.join(home, ".claude", "sub", "a.md"), "w", encoding="utf-8") as f:
            f.write("a")
        with open(os.path.join(home, ".local", "bin", "tool"), "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n")
        with open(os.path.join(home, ".profile"), "w", encoding="utf-8") as f:
            f.write("export X=1\n")
        return home

    def test_unchanged_home_passes(self):
        home = self.make_home()
        before = ptest.home_snapshot(home, RELS)
        after = ptest.home_snapshot(home, RELS)
        self.assertEqual(ptest.home_changed(before, after), [])

    def test_changed_file_is_named(self):
        home = self.make_home()
        before = ptest.home_snapshot(home, RELS)
        with open(os.path.join(home, ".claude", "sub", "a.md"), "w", encoding="utf-8") as f:
            f.write("changed content")
        after = ptest.home_snapshot(home, RELS)
        self.assertEqual(ptest.home_changed(before, after), [os.path.join(".claude", "sub", "a.md")])

    def test_created_profile_is_named(self):
        home = self.make_home()
        os.remove(os.path.join(home, ".profile"))
        before = ptest.home_snapshot(home, RELS)
        self.assertEqual(before[".profile"], ptest.ABSENT)
        with open(os.path.join(home, ".profile"), "w", encoding="utf-8") as f:
            f.write("export Y=2\n")
        after = ptest.home_snapshot(home, RELS)
        self.assertEqual(ptest.home_changed(before, after), [".profile"])

    def test_missing_path_hashes_as_absent(self):
        home = self.make_home()
        snap = ptest.home_snapshot(home, ["no-such-dir"])
        self.assertEqual(snap, {"no-such-dir": ptest.ABSENT})

    def test_ignored_session_file_is_left_out(self):
        home = self.make_home()
        os.makedirs(os.path.join(home, ".claude", "projects"))
        ignore = [".claude/projects/*"]
        before = ptest.home_snapshot(home, RELS, ignore)
        with open(os.path.join(home, ".claude", "projects", "s.jsonl"), "w", encoding="utf-8") as f:
            f.write("x")
        self.assertEqual(ptest.home_changed(before, ptest.home_snapshot(home, RELS, ignore)), [])
        self.assertIn(".claude/projects/s.jsonl", ptest.home_snapshot(home, RELS))

    def test_main_exits_1_and_names_changed_home_path(self):
        home = self.make_home()
        changed = os.path.join(".claude", "settings.json")

        def fake_run_all(tests_dir, names, cov_dir, jobs):
            with open(os.path.join(home, changed), "a", encoding="utf-8") as f:
                f.write("mutated")
            return [], []

        with (
            mock.patch.dict(os.environ, {"HOME": home}),
            mock.patch.object(ptest, "home_guard_paths", return_value=RELS),
            mock.patch.object(ptest, "home_guard_ignore", return_value=[]),
            mock.patch.object(ptest, "run_all", fake_run_all),
        ):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ptest.main(["--dir", os.path.join(ptest.HERE, "tests"), "test_ptest_nomatch.py"])
        self.assertEqual(rc, 1)
        self.assertIn(changed, buf.getvalue())

    def test_vanished_file_hashes_as_unreadable(self):
        home = self.make_home()
        digest = ptest.file_digest(os.path.join(home, "no-such-file"))
        self.assertTrue(digest.startswith("unreadable "), digest)

    def test_symlinked_folder_is_followed(self):
        home = self.make_home()
        real = os.path.join(home, "real-dir")
        os.makedirs(real)
        with open(os.path.join(real, "inside.txt"), "w", encoding="utf-8") as f:
            f.write("x")
        os.symlink(real, os.path.join(home, ".claude", "linked"))
        snap = ptest.home_snapshot(home, RELS)
        self.assertIn(os.path.join(".claude", "linked", "inside.txt"), snap)

    def test_report_names_each_changed_path(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            failed = ptest.report_home_changes([".profile", ".claude/x"])
        self.assertTrue(failed)
        self.assertIn(".profile", buf.getvalue())
        self.assertIn(".claude/x", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
