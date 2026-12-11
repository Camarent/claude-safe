"""public-words rules: home path, root-home path, hashed private name and internal path, each with its decoy."""

import hashlib
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import public_words
from tests.support.gitrepo import git

PRIVATE_NAME = "sauce"
PRIVATE_NAME_HASH = hashlib.sha256(PRIVATE_NAME.encode("utf-8")).hexdigest()
HOME_PATH = "/" + "home/alice/app"  # split: this file is tracked, so the repo scan would find the home prefix written whole


class PublicWordsRulesTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = os.path.realpath(t.name)
        git(self.d, "init", "-q", "-b", "master")

    def _write(self, rel, text):
        full = os.path.join(self.d, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(text)
        git(self.d, "add", "-A")

    def _rules(self, root_allowed=(), name_hashes=(), internal=(), skip=()):
        return public_words.rule_records(self.d, list(root_allowed), list(name_hashes), list(internal), skip)

    def _words(self, records):
        return [(rec[0], rec[2]) for rec in records]

    def test_root_home_path_to_claude_passes(self):
        self._write("README.md", "Config lives in /root/.claude/settings.json\n")
        self.assertEqual(self._words(self._rules()), [])

    def test_root_home_path_outside_claude_fails(self):
        self._write(
            "README.md", "Config lives in /" + "root/projects/app\n"
        )  # split: this file is tracked, so the root-path scan would find the prefix written whole
        self.assertEqual(self._words(self._rules()), [("README.md", "root-path")])

    def test_root_home_path_outside_claude_passes_in_allowed_file(self):
        self._write(
            "NOTES.md", "Config lives in /" + "root/projects/app\n"
        )  # split: this file is tracked, so the root-path scan would find the prefix written whole
        self.assertEqual(self._words(self._rules(root_allowed=["NOTES.md"])), [])

    def test_home_path_fails_everywhere(self):
        self._write("README.md", f"Copied from {HOME_PATH}\n")
        self.assertEqual(self._words(self._rules(root_allowed=["README.md"])), [("README.md", "home-path")])

    def test_listed_name_hit_is_a_private_name_record(self):
        self._write("README.md", f"The {PRIVATE_NAME} recipe\n")
        records = self._rules(name_hashes=[PRIVATE_NAME_HASH])
        self.assertEqual(self._words(records), [("README.md", "private-name")])

    def test_listed_name_inside_longer_token_does_not_hit(self):
        self._write("README.md", f"the {PRIVATE_NAME}s and x{PRIVATE_NAME}x\n")
        self.assertEqual(self._words(self._rules(name_hashes=[PRIVATE_NAME_HASH])), [])

    def test_private_name_record_never_carries_the_name(self):
        self._write("README.md", f"The {PRIVATE_NAME} recipe\n")
        records = self._rules(name_hashes=[PRIVATE_NAME_HASH])
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0][3], "")
        self.assertNotIn(PRIVATE_NAME, "".join(str(field) for field in records[0]))

    def test_tracked_file_under_internal_path_is_a_record(self):
        self._write("internal/plan.md", "nothing private here\n")
        self._write("README.md", "nothing private here\n")
        self.assertEqual(self._words(self._rules(internal=["internal/"])), [("internal/plan.md", "internal-path")])

    def test_internal_record_has_empty_text(self):
        self._write("internal/plan.md", "nothing private here\n")
        records = self._rules(internal=["internal/"])
        self.assertEqual(records[0][3], "")

    def test_skipped_file_is_not_scanned(self):
        self._write("README.md", f"Copied from {HOME_PATH}\n")
        self.assertEqual(self._rules(skip=("README.md",)), [])

    def test_no_config_leaves_only_the_fixed_path_rules(self):
        self._write(
            "README.md", f"{HOME_PATH} and /" + "root/x and sauce\n"
        )  # split: this file is tracked, so the root-path scan would find the prefix written whole
        self.assertEqual(self._words(self._rules()), [("README.md", "home-path"), ("README.md", "root-path")])


if __name__ == "__main__":
    unittest.main()
