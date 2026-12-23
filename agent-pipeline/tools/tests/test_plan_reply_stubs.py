"""plan check `reply-stubs:` (a warning): a reply format change whose marker a tracked test file holds, unpredicted and unlisted, is flagged; the other cases give nothing. The repo is a temp git repo, removed after each test."""

import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_repo
from pipeline.plan_problem import KIND_LEVELS, WARN
from pipeline.plan_reply_stubs import reply_stubs_problems

TASK_ID = "task-1"
TEST_FILE = "tests/test_other.py"
MARKER = "Verdict:"
GOAL_FORMAT = "Goal: change the reply format of the checker."
DONE_MARKER = f"Done: C1: the reply line starts with `{MARKER}`."


def task_text(goal, done, predicted="agent-pipeline/tools/pipeline/x.py", affected=""):
    """Task file text: the fields the check reads."""
    return "\n".join([goal, done, f"Predicted paths: {predicted}", f"Affected tests: {affected}", ""])


class ReplyStubsTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = os.path.join(self._tmp.name, "repo")
        self.stage = os.path.join(self._tmp.name, "stage")
        os.makedirs(os.path.join(self.repo, "tests"))
        os.makedirs(self.stage)
        with open(os.path.join(self.repo, TEST_FILE), "w", encoding="utf-8") as f:
            f.write(f'assert reply.startswith("{MARKER}")\n')
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        subprocess.run(["git", "-C", self.repo, "add", TEST_FILE], check=True)

    def _write_task(self, text):
        with open(os.path.join(self.stage, TASK_ID + ".md"), "w", encoding="utf-8") as f:
            f.write(text)

    def _problems(self):
        ents = [{"id": TASK_ID, "depends": []}]
        tracked = plan_check_repo.tracked_files(self.repo)
        return reply_stubs_problems(self.stage, ents, self.repo, tracked)

    def test_unlisted_test_holding_marker_is_flagged_as_warning(self):
        self._write_task(task_text(GOAL_FORMAT, DONE_MARKER))
        probs = self._problems()
        self.assertEqual(len(probs), 1)
        self.assertIn(TEST_FILE, probs[0])
        self.assertIn(MARKER, probs[0])
        self.assertEqual(KIND_LEVELS["reply-stubs"], WARN)

    def test_listed_in_affected_tests_gives_nothing(self):
        self._write_task(task_text(GOAL_FORMAT, DONE_MARKER, affected=TEST_FILE))
        self.assertEqual(self._problems(), [])

    def test_predicted_path_gives_nothing(self):
        self._write_task(task_text(GOAL_FORMAT, DONE_MARKER, predicted=TEST_FILE))
        self.assertEqual(self._problems(), [])

    def test_trigger_and_marker_on_criterion_line_of_multiline_done_is_flagged(self):
        done = f"Done: C1: the checker runs.\nC2: the reply format starts with `{MARKER}`."
        self._write_task(task_text("Goal: change the checker.", done))
        probs = self._problems()
        self.assertEqual(len(probs), 1)
        self.assertIn(TEST_FILE, probs[0])

    def test_marker_on_second_line_of_multiline_goal_is_flagged(self):
        goal = f"Goal: change the reply format of the checker.\nC2: the reply line starts with `{MARKER}`."
        self._write_task(task_text(goal, "Done: C1: the checker runs."))
        probs = self._problems()
        self.assertEqual(len(probs), 1)
        self.assertIn(TEST_FILE, probs[0])

    def test_one_line_done_with_marker_is_flagged(self):
        self._write_task(task_text(GOAL_FORMAT, DONE_MARKER))
        self.assertEqual(len(self._problems()), 1)

    def test_hyphenated_reply_format_spelling_triggers(self):
        self._write_task(task_text("Goal: change the reply-format of the checker.", DONE_MARKER))
        self.assertEqual(len(self._problems()), 1)

    def test_no_trigger_phrase_gives_nothing(self):
        self._write_task(task_text("Goal: change the checker output.", f"Done: C1: the output starts with `{MARKER}`."))
        self.assertEqual(self._problems(), [])

    def test_no_marker_gives_nothing(self):
        self._write_task(task_text(GOAL_FORMAT, "Done: C1: the reply line is plain text."))
        self.assertEqual(self._problems(), [])


if __name__ == "__main__":
    unittest.main()
