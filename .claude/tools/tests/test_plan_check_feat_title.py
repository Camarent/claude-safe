"""cs-plan check warns on a `feat` pr-title in a stage whose request names no `release: minor` or `release: major` line."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import REQUEST_FILE
from pipeline.plan_rules_done import feat_title_problems


class FeatTitleWarningTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stage = tmp.name

    def _request(self, text):
        with open(os.path.join(self.stage, REQUEST_FILE), "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_feat_title_without_release_line_warns(self):
        self._request("# request\n\nAdd a thing.\n")
        probs = feat_title_problems(self.stage, "pr-title: feat(pipeline): add a thing\n")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("release:"))

    def test_feat_title_with_release_minor_does_not_warn(self):
        self._request("# request\n\nrelease: minor\n")
        self.assertEqual(feat_title_problems(self.stage, "pr-title: feat(pipeline): add a thing\n"), [])

    def test_feat_title_with_release_major_does_not_warn(self):
        self._request("release: major\n")
        self.assertEqual(feat_title_problems(self.stage, "pr-title: feat(pipeline): add a thing\n"), [])

    def test_fix_title_does_not_warn(self):
        self._request("# request\n")
        self.assertEqual(feat_title_problems(self.stage, "pr-title: fix(pipeline): mend a thing\n"), [])

    def test_no_pr_title_does_not_warn(self):
        self._request("# request\n")
        self.assertEqual(feat_title_problems(self.stage, "goal: something\n"), [])

    def test_missing_request_copy_counts_as_no_level(self):
        probs = feat_title_problems(self.stage, "pr-title: feat(pipeline): add a thing\n")
        self.assertEqual(len(probs), 1)


if __name__ == "__main__":
    unittest.main()
