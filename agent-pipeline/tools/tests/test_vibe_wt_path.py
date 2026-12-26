"""The wt.py path in the vibe messages comes from the installed tools folder (tool_cmd), not a repo-relative literal."""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

from pipeline import cli_retry, vibe_git, vibe_prompt, worktree_refresh
from pipeline.configuration import paths

OLD_LITERAL = "agent-pipeline/tools/wt.py"


class WtPathTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tools = os.path.join(tmp.name, "tools")
        patcher = mock.patch.object(paths, "TOOLS_DIR", self.tools)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.wt = os.path.join(self.tools, "wt.py")

    def test_stop_rule_names_wt_py_in_the_tools_folder(self):
        rule = vibe_prompt.stop_rule()
        self.assertIn(f"python3 -I {self.wt} commit", rule)
        self.assertNotIn(OLD_LITERAL, rule)

    def test_commit_refusal_names_wt_py_in_the_tools_folder(self):
        reason = vibe_git.git_reason(["git", "commit", "-m", "x"])
        self.assertIn(f"python3 -I {self.wt} commit", reason)
        self.assertNotIn(OLD_LITERAL, reason)

    def test_retry_refusal_names_wt_py_in_the_tools_folder(self):
        args = SimpleNamespace(dir="/job", stage="s", step="task-1", discard=False)
        with (
            mock.patch.object(worktree_refresh, "dirty_tracked", return_value=["a.py"]),
            self.assertRaises(SystemExit) as caught,
        ):
            cli_retry._refuse_dirty(args)
        message = str(caught.exception.code)
        self.assertIn(f"python3 -I {self.wt} commit", message)
        self.assertNotIn(OLD_LITERAL, message)


if __name__ == "__main__":
    unittest.main()
