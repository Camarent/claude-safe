"""Characterization of the review_guard.py split: the moved group PATH_KEYS through in_scratch (the path, git and redirect rules) lives in
review_guard_rules.py and keeps its behaviour. The importable and line-limit checks live in test_split_modules.py."""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import review_guard
import review_guard_rules

# the group moved to review_guard_rules.py: from PATH_KEYS down to in_scratch (path, git and redirect rules)
MOVED = [
    "PATH_KEYS",
    "GIT_DENIED",
    "_is_reviewer",
    "GIT_REDIRECT_CONFIG",
    "GIT_BIN",
    "under",
    "resolve",
    "main_checkout_why",
    "file_verdict",
    "in_scratch_write",
    "git_verdict",
    "redirect_verdict",
    "cd_target",
    "scratch_dir",
    "in_scratch",
]


class SplitReviewGuard(unittest.TestCase):
    def test_moved_group_lives_in_rules_module(self):
        for name in MOVED:
            self.assertIs(getattr(review_guard, name), getattr(review_guard_rules, name), name)

    def test_moved_group_keeps_behaviour(self):
        root = os.path.realpath(TOOLS)
        self.assertEqual(review_guard.git_verdict(["status", "--short"], root, root), "")
        self.assertIn("may not run `git commit`", review_guard.git_verdict(["commit", "-m", "x"], root, root))
        self.assertNotEqual(review_guard.redirect_verdict(["echo", "x", ">", "/etc/review-guard-split"], root, root), "")


if __name__ == "__main__":
    unittest.main()
