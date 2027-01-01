"""The dev brief tells headless runs that recursive grep is refused: name the files or use the Grep tool."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.support.whole_brief import whole_brief

TASK_ID = "t1"
GREP_PHRASE = "Refused in headless runs: recursive search in bash (`grep -r`, `grep -rn`; name the files, or use the Grep tool for those)."


class _Run:
    def __init__(self, stage, d):
        self.stage = stage
        self.dir = d


class HeadlessGrepBriefTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="brief-grep-")
        self.addCleanup(tmp.cleanup)
        self.root = os.path.abspath(tmp.name)

    def _dev_prompt(self, task_text):
        t = os.path.join(self.root, ".work", "s", TASK_ID + ".md")
        os.makedirs(os.path.dirname(t), exist_ok=True)
        with open(t, "w", encoding="utf-8") as f:
            f.write(task_text)
        wt = os.path.join(self.root, ".wt", "s", TASK_ID, "repo")
        info = {"branch": "job/s-" + TASK_ID, "repos": {"repo": wt}, "base": "dev"}
        with mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"}), mock.patch("pipeline.briefs.job_info", return_value=info):
            return whole_brief(_Run("s", self.root), {"id": TASK_ID}, "dev", None, "x1")

    def test_dev_brief_says_recursive_grep_is_refused(self):
        prompt = self._dev_prompt("Predicted paths: x.py\nGoal: rename foo\nTest: true\n")
        self.assertIn(GREP_PHRASE, prompt)


if __name__ == "__main__":
    unittest.main()
