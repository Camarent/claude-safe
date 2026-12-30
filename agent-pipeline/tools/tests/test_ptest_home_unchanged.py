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

    def test_default_ignore_leaves_out_bytecode_caches_only(self):
        # another session running the installed tools rewrites their caches during a test run
        home = self.make_home()
        cache = os.path.join(home, ".claude", "tools", "retro", "__pycache__")
        os.makedirs(cache)
        before = ptest.home_snapshot(home, RELS, ptest.home_guard_ignore())
        for path in (os.path.join(cache, "ledger.cpython-314.pyc"), os.path.join(home, ".claude", "tools", "retro", "ledger.py")):
            with open(path, "w", encoding="utf-8") as f:
                f.write("x")
        after = ptest.home_snapshot(home, RELS, ptest.home_guard_ignore())
        self.assertEqual(ptest.home_changed(before, after), [os.path.join(".claude", "tools", "retro", "ledger.py")])

    def test_default_ignore_leaves_out_rm_guard_shims(self):
        # a Claude session starting during a test run writes its `rm` stand-in; a sibling config file it writes still counts
        home = self.make_home()
        shim_dir = os.path.join(home, ".claude", "rm-guard", "0f3c2a1e", "direct")
        before = ptest.home_snapshot(home, RELS, ptest.home_guard_ignore())
        os.makedirs(shim_dir)
        for path in (os.path.join(shim_dir, "rm"), os.path.join(home, ".claude", "rm-guard.json")):
            with open(path, "w", encoding="utf-8") as f:
                f.write("x")
        after = ptest.home_snapshot(home, RELS, ptest.home_guard_ignore())
        self.assertEqual(ptest.home_changed(before, after), [os.path.join(".claude", "rm-guard.json")])

    def test_default_ignore_leaves_out_synced_skill_marker_only(self):
        # the running session rewrites its synced-skill sync marker; a skill file it writes still counts
        home = self.make_home()
        skill = os.path.join(home, ".claude", "skills", "synced", "0f3c2a1e-skill")
        os.makedirs(skill)
        before = ptest.home_snapshot(home, RELS, ptest.home_guard_ignore())
        with open(os.path.join(skill, ".last-complete-round"), "w", encoding="utf-8") as f:
            f.write("round 1")
        self.assertEqual(ptest.home_changed(before, ptest.home_snapshot(home, RELS, ptest.home_guard_ignore())), [])
        with open(os.path.join(skill, "SKILL.md"), "w", encoding="utf-8") as f:
            f.write("# skill")
        after = ptest.home_snapshot(home, RELS, ptest.home_guard_ignore())
        self.assertEqual(ptest.home_changed(before, after), [os.path.join(".claude", "skills", "synced", "0f3c2a1e-skill", "SKILL.md")])

    def test_main_exits_1_and_names_changed_home_path(self):
        home = self.make_home()
        changed = os.path.join(".claude", "settings.json")

        def fake_run_all(tests_dir, names, cov_dir, jobs, *_):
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


LAUNCHER = os.path.join(".local", "bin", "claude")
RELINKS = {LAUNCHER: ".local/share/claude/versions/*"}


class HomeRelinkTest(unittest.TestCase):
    """The updater may relink the claude launcher to another version; any other change under home still fails."""

    def make_home(self, real_home):
        for rel in (os.path.join(".claude", "sub"), os.path.join(".local", "bin"), os.path.join(".local", "share", "claude", "versions")):
            os.makedirs(os.path.join(real_home, rel))
        for rel in (os.path.join(".local", "share", "claude", "versions", "1.0"), os.path.join(".local", "share", "claude", "versions", "2.0")):
            with open(os.path.join(real_home, rel), "w", encoding="utf-8") as f:
                f.write("binary " + rel)
        with open(os.path.join(real_home, ".local", "bin", "tool"), "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n")
        os.symlink(os.path.join(real_home, ".local", "share", "claude", "versions", "1.0"), os.path.join(real_home, LAUNCHER))
        return real_home

    def make_tmp_home(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return self.make_home(tmp.name)

    def relink(self, home, target):
        link = os.path.join(home, LAUNCHER)
        os.remove(link)
        os.symlink(target, link)

    def snap(self, home):
        return ptest.home_snapshot(home, [".local/bin"], (), RELINKS)

    def test_relink_into_versions_folder_passes(self):
        home = self.make_tmp_home()
        before = self.snap(home)
        self.relink(home, os.path.join(home, ".local", "share", "claude", "versions", "2.0"))
        self.assertEqual(ptest.home_changed(before, self.snap(home), RELINKS), [])

    def test_relink_passes_under_a_symlinked_home(self):
        real = self.make_tmp_home()
        alias_parent = tempfile.TemporaryDirectory()
        self.addCleanup(alias_parent.cleanup)
        alias = os.path.join(alias_parent.name, "home-alias")
        os.symlink(real, alias)
        before = ptest.home_snapshot(alias, [".local/bin"], (), RELINKS)
        self.relink(real, os.path.join(real, ".local", "share", "claude", "versions", "2.0"))
        after = ptest.home_snapshot(alias, [".local/bin"], (), RELINKS)
        self.assertEqual(ptest.home_changed(before, after, RELINKS), [])

    def test_relink_outside_the_glob_is_named(self):
        home = self.make_tmp_home()
        before = self.snap(home)
        other = os.path.join(home, ".local", "share", "other")
        os.makedirs(other)
        with open(os.path.join(other, "evil"), "w", encoding="utf-8") as f:
            f.write("x")
        self.relink(home, os.path.join(other, "evil"))
        self.assertEqual(ptest.home_changed(before, self.snap(home), RELINKS), [LAUNCHER])

    def test_launcher_replaced_by_regular_file_is_named(self):
        home = self.make_tmp_home()
        before = self.snap(home)
        os.remove(os.path.join(home, LAUNCHER))
        with open(os.path.join(home, LAUNCHER), "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n")
        self.assertEqual(ptest.home_changed(before, self.snap(home), RELINKS), [LAUNCHER])

    def test_launcher_removed_is_named(self):
        home = self.make_tmp_home()
        before = self.snap(home)
        os.remove(os.path.join(home, LAUNCHER))
        self.assertEqual(ptest.home_changed(before, self.snap(home), RELINKS), [LAUNCHER])

    def test_other_bin_file_changed_is_named_during_a_relink(self):
        home = self.make_tmp_home()
        before = self.snap(home)
        self.relink(home, os.path.join(home, ".local", "share", "claude", "versions", "2.0"))
        with open(os.path.join(home, ".local", "bin", "tool"), "w", encoding="utf-8") as f:
            f.write("changed")
        self.assertEqual(ptest.home_changed(before, self.snap(home), RELINKS), [os.path.join(".local", "bin", "tool")])

    def test_main_passes_when_only_the_launcher_relinks(self):
        home = self.make_tmp_home()

        def fake_run_all(tests_dir, names, cov_dir, jobs, *_):
            self.relink(home, os.path.join(home, ".local", "share", "claude", "versions", "2.0"))
            return [], []

        with (
            mock.patch.dict(os.environ, {"HOME": home}),
            mock.patch.object(ptest, "home_guard_paths", return_value=[".local/bin"]),
            mock.patch.object(ptest, "home_guard_ignore", return_value=[]),
            mock.patch.object(ptest, "home_guard_relink", return_value=RELINKS),
            mock.patch.object(ptest, "run_all", fake_run_all),
        ):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ptest.main(["--dir", os.path.join(ptest.HERE, "tests"), "test_ptest_nomatch.py"])
        self.assertNotIn("changed", buf.getvalue())
        self.assertEqual(rc, 0)

    def test_relink_setting_comes_from_the_project_setting(self):
        project_setting = {".local/bin/other": ".local/share/other/*"}
        with mock.patch.object(ptest, "project", return_value={ptest.HOME_GUARD_RELINK_KEY: project_setting}):
            self.assertEqual(ptest.home_guard_relink(), project_setting)


if __name__ == "__main__":
    unittest.main()
