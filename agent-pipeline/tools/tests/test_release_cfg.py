"""The `release` setting: defaults, validation errors, tag names and the bump level a PR title asks for."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import ConfigError, release_enabled, release_entries, tag_name, title_level

FILE = {"path": "pkg/__init__.py", "pattern": r'__version__ = "(?P<version>\d+\.\d+\.\d+)"'}


def _cfg(**release):
    """A project config whose `release` section is RELEASE with overrides; no release_script."""
    return {"release": {"version_files": [FILE], **release}}


class ReleaseDefaultsTest(unittest.TestCase):
    def test_section_fills_defaults(self):
        entries = release_entries(_cfg())
        self.assertEqual(entries["tag_pattern"], "v{version}")
        self.assertEqual(entries["types"], {"feat": "minor", "fix": "patch", "perf": "patch", "chore": "patch"})
        self.assertEqual(entries["extra_workflow"], "")
        self.assertEqual(entries["version_files"], [{"path": "pkg/__init__.py", "pattern": FILE["pattern"], "count": 1}])

    def test_absent_section_is_none(self):
        self.assertIsNone(release_entries({"release": None}))
        self.assertIsNone(release_entries({}))

    def test_release_enabled_by_section_or_release_script(self):
        self.assertTrue(release_enabled(_cfg()))
        self.assertTrue(release_enabled({"release_script": "scripts/release.sh", "release": None}))
        self.assertFalse(release_enabled({"release": None, "release_script": None}))


class ReleaseValidationTest(unittest.TestCase):
    def test_bad_sections_raise_config_error_naming_the_key(self):
        cases = {
            "version_files missing": ({}, "version_files"),
            "version_files empty": ({"version_files": []}, "version_files"),
            "pattern without version group": ({"version_files": [{"path": "a.py", "pattern": r"x = (\d+)"}]}, "pattern"),
            "pattern with two named groups": (
                {"version_files": [{"path": "a.py", "pattern": r"(?P<major>\d+)\.(?P<version>\d+\.\d+)"}]},
                "pattern",
            ),
            "pattern not compiling": ({"version_files": [{"path": "a.py", "pattern": "(?P<version>"}]}, "does not compile"),
            "count zero": ({"version_files": [{**FILE, "count": 0}]}, "count"),
            "count bool": ({"version_files": [{**FILE, "count": True}]}, "count"),
            "tag_pattern without placeholder": ({"version_files": [FILE], "tag_pattern": "release"}, "tag_pattern"),
            "level outside levels": ({"version_files": [FILE], "types": {"feat": "huge"}}, "huge"),
            "extra_workflow not a string": ({"version_files": [FILE], "extra_workflow": 3}, "extra_workflow"),
            "path escapes project": ({"version_files": [{"path": "../x.py", "pattern": FILE["pattern"]}]}, "path"),
            "section not an object": ("minor", "must be an object"),
        }
        for name, (release, needle) in cases.items():
            with self.subTest(name), self.assertRaises(ConfigError) as ctx:
                release_entries({"release": release})
            self.assertIn(needle, str(ctx.exception))


class TagNameTest(unittest.TestCase):
    def test_custom_tag_pattern(self):
        self.assertEqual(tag_name(_cfg(tag_pattern="release-{version}"), "1.2.3"), "release-1.2.3")

    def test_default_tag_without_section(self):
        self.assertEqual(tag_name({"release_script": "scripts/release.sh"}, "1.2.3"), "v1.2.3")

    def test_default_tag_with_section(self):
        self.assertEqual(tag_name(_cfg(), "1.2.3"), "v1.2.3")


class TitleLevelTest(unittest.TestCase):
    def test_conventional_titles_by_type(self):
        cfg = _cfg()
        cases = {
            "feat: add thing": "minor",
            "fix: stop crash": "patch",
            "perf: faster index": "patch",
            "feat(release): opt-in release step": "minor",
            "docs: explain setup": None,
            "chore: bump deps": "patch",
            "Update the readme": None,
        }
        for title, level in cases.items():
            with self.subTest(title):
                self.assertEqual(title_level(cfg, title), level)

    def test_bang_and_breaking_note_are_major(self):
        cfg = _cfg()
        self.assertEqual(title_level(cfg, "feat!: drop old api"), "major")
        self.assertEqual(title_level(cfg, "feat(api)!: drop old api"), "major")
        self.assertEqual(title_level(cfg, "fix: rework BREAKING CHANGE of config"), "major")

    def test_no_section_is_no_release(self):
        self.assertIsNone(title_level({"release_script": "scripts/release.sh"}, "feat: add thing"))
