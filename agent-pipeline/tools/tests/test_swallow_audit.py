"""audit/ best-effort paths that swallow an error now log it through swallowed(): the stderr line names the failing call."""

import contextlib
import io
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import taskgates
from pipeline import worktree_base
from tests.support.tmpdirs import tracked_mkdtemp


def _no_git(*_args):
    """A git that cannot answer: the gates must run, so the function returns False."""


class SwallowedLogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tracked_mkdtemp()

    def test_no_change_git_error_logs(self):
        err = io.StringIO()
        with mock.patch.object(worktree_base, "live_job", side_effect=OSError("git gone")), contextlib.redirect_stderr(err):
            changed = taskgates.no_change(self.tmp, "stage", "task-1", _no_git)
        self.assertFalse(changed)
        self.assertIn("swallowed in taskgates.no_change: OSError: git gone", err.getvalue())

    def test_docs_only_git_error_logs(self):
        err = io.StringIO()
        with mock.patch.object(worktree_base, "live_job", side_effect=RuntimeError("lock held")), contextlib.redirect_stderr(err):
            docs = taskgates.docs_only(self.tmp, "stage", "task-1", _no_git)
        self.assertFalse(docs)
        self.assertIn("swallowed in taskgates.docs_only: RuntimeError: lock held", err.getvalue())


if __name__ == "__main__":
    unittest.main()
