"""Joined-line check: a markdown rewrap that joins two lines is named in the task gate output."""

import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs, docs_join_check
from pipeline.configuration import JOB_DIFF_MAX_CHARS
from pipeline.docs_join_check import joined_lines

HEADER = "diff --git a/{p} b/{p}\nindex 111..222 100644\n--- a/{p}\n+++ b/{p}\n"
CONTEXT = " intro\n"
TAIL = " end\n"
JOIN = "-the quick brown\n-fox jumps\n+the quick brown fox jumps\n"
DECOY = "-the quick brown\n-fox jumps\n+the quick brown fox jumped\n"


def _diff(path, body):
    return HEADER.format(p=path) + "@@ -1,4 +1,3 @@\n" + CONTEXT + body + TAIL


class JoinedLinesTest(unittest.TestCase):
    def test_join_of_two_lines_is_reported(self):
        self.assertEqual(joined_lines(_diff("docs/x.md", JOIN)), [("docs/x.md", "the quick brown fox jumps")])

    def test_join_without_added_space_is_reported(self):
        body = "-the quick brown \n-fox jumps\n+the quick brown fox jumps\n"
        self.assertEqual(joined_lines(_diff("docs/x.md", body)), [("docs/x.md", "the quick brown fox jumps")])

    def test_rewrap_that_changes_the_words_is_not_reported(self):
        self.assertEqual(joined_lines(_diff("docs/x.md", DECOY)), [])

    def test_deleted_blank_line_and_readded_line_is_not_reported(self):
        body = "-\n-foo\n+foo\n"
        self.assertEqual(joined_lines(_diff("docs/x.md", body)), [])

    def test_non_markdown_file_is_not_reported(self):
        self.assertEqual(joined_lines(_diff("agent-pipeline/x.py", JOIN)), [])

    def test_empty_diff_gives_nothing(self):
        self.assertEqual(joined_lines(""), [])
        self.assertEqual(joined_lines(None), [])


class GateOutputJoinedTest(unittest.TestCase):
    def _gate(self, diff):
        a = SimpleNamespace(orch_events=[])
        with mock.patch.object(docs_join_check, "job_diff", autospec=True, return_value=diff):
            return briefs.gate_output(a, {"id": "task-1"})

    def test_joined_line_is_added_to_gate_output(self):
        out = self._gate(_diff("docs/x.md", JOIN))
        self.assertIn("docs/x.md", out)
        self.assertIn("the quick brown fox jumps", out)

    def test_no_joined_line_adds_nothing(self):
        self.assertEqual(self._gate(_diff("docs/x.md", DECOY)), "")

    def test_join_past_reviewer_cut_is_still_named(self):
        # a job diff longer than the reviewer's cut, the join at its end: job_diff cuts at the limit it is given
        full = _diff("docs/x.md", " filler\n" * (JOB_DIFF_MAX_CHARS // len(" filler\n") + 1) + JOIN)
        self.assertGreater(len(full), JOB_DIFF_MAX_CHARS)

        def cut_diff(_a, _task_id, limit=JOB_DIFF_MAX_CHARS):
            return full[:limit]  # the mock cuts as job_diff does; the call site must pass the join limit

        a = SimpleNamespace(orch_events=[])
        with mock.patch.object(docs_join_check, "job_diff", side_effect=cut_diff):
            out = briefs.gate_output(a, {"id": "task-1"})
        self.assertIn("the quick brown fox jumps", out)


if __name__ == "__main__":
    unittest.main()
