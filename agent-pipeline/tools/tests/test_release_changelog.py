"""CHANGELOG.md section for a release: titles grouped by type, inserted above the newest version."""

import datetime
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_release
from pipeline import release_changelog as rc
from pipeline.configuration import PUBLIC_HOME_PREFIX, PUBLIC_ROOT_HOME_PREFIX

DAY = datetime.date(2026, 12, 2)
BASE = "# Changelog\n\nIntro.\n\n## [0.1.0]\n\nFirst.\n"


class SectionTest(unittest.TestCase):
    def test_groups_titles_by_type_and_skips_chores_and_the_bump(self):
        titles = [
            "feat(x): add a thing (#1)",
            "fix: stop a crash",
            "refactor(y): tidy",
            "chore(release): v0.2.0",
            "chore(deps): bump",
            "not conventional",
        ]
        got = rc.section(titles, "0.2.0", DAY)
        self.assertEqual(
            got,
            "## [0.2.0] - 2026-12-02\n\n### Added\n\n- add a thing (#1)\n\n### Fixed\n\n- stop a crash\n\n### Changed\n\n- tidy\n",
        )

    def test_a_title_with_a_home_path_is_dropped_and_a_similar_word_stays(self):
        titles = [
            f"fix: read {PUBLIC_HOME_PREFIX}cam/notes",
            f"feat: open {PUBLIC_ROOT_HOME_PREFIX}work",
            "feat: add homepage link",
        ]
        got = rc.section(titles, "0.2.0", DAY)
        self.assertNotIn(PUBLIC_HOME_PREFIX, got)
        self.assertNotIn(PUBLIC_ROOT_HOME_PREFIX, got)
        self.assertIn("- add homepage link", got)

    def test_no_user_facing_title_gives_one_maintenance_bullet(self):
        got = rc.section(["chore: x"], "0.2.1", DAY)
        self.assertIn("- Maintenance release.", got)


class InsertTest(unittest.TestCase):
    def test_goes_above_the_first_version_section(self):
        new = rc.section(["fix: a"], "0.1.1", DAY)
        got = rc.insert(BASE, new, "0.1.1")
        assert got is not None
        self.assertLess(got.index("## [0.1.1]"), got.index("## [0.1.0]"))
        self.assertTrue(got.startswith("# Changelog\n\nIntro.\n\n## [0.1.1]"))

    def test_an_existing_section_for_the_version_is_left_alone(self):
        self.assertIsNone(rc.insert(BASE, "x", "0.1.0"))

    def test_a_file_with_no_version_section_gets_it_at_the_end(self):
        got = rc.insert("# Changelog\n", "## [0.1.0] - d\n", "0.1.0")
        self.assertEqual(got, "# Changelog\n\n## [0.1.0] - d\n")


class WriteBumpTest(unittest.TestCase):
    """_write_bump on a temp git repo: the changelog write lands on disk before the bump commit."""

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = {"HOME": home.name, **{f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        version = {"path": "VERSION", "pattern": r"^(?P<version>\d+\.\d+\.\d+)$", "count": 1}
        self.cfg = {"release": {"version_files": [version]}, "branch_release": "master", "changelog_file": "NEWS.md"}
        Path(self.d, "NEWS.md").write_text(BASE, encoding="utf-8")
        Path(self.d, "VERSION").write_text("0.1.0\n", encoding="utf-8")
        Path(self.d, ".work", "s").mkdir(parents=True)
        Path(self.d, ".work", "s", "TASKS.md").write_text("pr-title: fix(x): stop a crash\n", encoding="utf-8")
        subprocess.run(["git", "-C", self.d, "init", "-q", "-b", "master"], check=True, capture_output=True)
        subprocess.run(["git", "-C", self.d, "add", "-A"], check=True, capture_output=True)
        subprocess.run(["git", "-C", self.d, "commit", "-qm", "init"], check=True, capture_output=True)

    def test_write_bump_puts_the_new_version_section_on_disk(self):
        bump = pr_release._Bump("0.1.0", "0.1.1", "bumped", False, "master")
        pr_release._write_bump(self.d, self.cfg, self.d, "s", "master", bump)
        text = Path(self.d, "NEWS.md").read_text(encoding="utf-8")
        self.assertIn("## [0.1.1]", text)
        self.assertLess(text.index("## [0.1.1]"), text.index("## [0.1.0]"))


if __name__ == "__main__":
    unittest.main()
