"""Characterization of the review_guard.py split: every name review_guard.py defined before the split stays importable from review_guard
(the hook entry keeps its CLI and shim), the moved group PATH_KEYS through in_scratch (the path, git and redirect rules) lives in
review_guard_rules.py, and both modules stay under 500 lines."""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import review_guard
import review_guard_rules

LINE_LIMIT = 500

# names review_guard.py defined (defs, classes, assigns) and the modules it imported, before the split, pinned as they were
HEAD_DEFINED = [
    "cmd_guard",
    "denial_log",
    "PATH_KEYS",
    "DEST_ONLY",
    "WRITERS",
    "GIT_DENIED",
    "TOOLS_DENIED",
    "NO_WORKTREE",
    "REVIEWER_AGENT",
    "_is_reviewer",
    "SHELL_KEYWORDS",
    "DENIED_HEADS",
    "XARGS_READ_ONLY",
    "XARGS_VALUE_OPTS",
    "XARGS_BAD_ARGS",
    "FIND_DENIED",
    "LIST_WHEN_BARE",
    "UNDO_GIT",
    "GIT_VALUE_OPTS",
    "READONLY_GIT",
    "UNKNOWN_CWD",
    "GIT_REDIRECT_OPTS",
    "GIT_REDIRECT_CONFIG",
    "GIT_CMD_CONFIG",
    "CONFIG_SCOPE_OPTS",
    "GIT_EXPORT",
    "GIT_ENV",
    "TARGET_DIR_CMDS",
    "REDIRECT",
    "DEVNULL",
    "GIT_BIN",
    "GIT_TIMEOUT",
    "under",
    "is_report",
    "resolve",
    "malformed",
    "outside",
    "main_checkout_why",
    "file_verdict",
    "target_ok",
    "report_target",
    "in_scratch_write",
    "moves_git",
    "after_option",
    "runs_command",
    "git_split",
    "config_args",
    "readonly_git",
    "_readonly_form",
    "git_allowed",
    "git_verdict",
    "redirect_verdict",
    "target_dir",
    "cd_target",
    "real_scratch",
    "scratch_dir",
    "in_scratch",
    "mktemp_verdict",
    "write_files",
    "write_ok",
    "snip_verdict",
    "xargs_denied",
    "head_denied",
    "_writes_files",
    "writer_verdict",
    "seg_words",
    "denied_form",
    "head_words",
    "segment_verdict",
    "_head_verdict",
    "chain_verdict",
    "bash_verdict",
    "verdict",
    "main_checkout_deny",
    "log_denial",
    "main",
]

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


def _lines(name):
    with open(os.path.join(TOOLS, name), encoding="utf-8") as fh:
        return fh.read().count("\n")


class SplitReviewGuard(unittest.TestCase):
    def test_every_head_name_importable_from_entry(self):
        missing = [n for n in HEAD_DEFINED if not hasattr(review_guard, n)]
        self.assertEqual(missing, [])

    def test_moved_group_lives_in_rules_module(self):
        for name in MOVED:
            self.assertIs(getattr(review_guard, name), getattr(review_guard_rules, name), name)

    def test_moved_group_keeps_behaviour(self):
        root = os.path.realpath(TOOLS)
        self.assertEqual(review_guard.git_verdict(["status", "--short"], root, root), "")
        self.assertIn("may not run `git commit`", review_guard.git_verdict(["commit", "-m", "x"], root, root))
        self.assertNotEqual(review_guard.redirect_verdict(["echo", "x", ">", "/etc/review-guard-split"], root, root), "")

    def test_both_modules_under_limit(self):
        self.assertLess(_lines("review_guard.py"), LINE_LIMIT)
        self.assertLess(_lines("review_guard_rules.py"), LINE_LIMIT)


if __name__ == "__main__":
    unittest.main()
