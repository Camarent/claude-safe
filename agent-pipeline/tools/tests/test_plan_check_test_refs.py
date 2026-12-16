"""plan_check_task.check_test_refs: the mentions rule reads only symbols the task defines in a Predicted source file (or a Predicted file stem); a symbol in more than MAX_TEST_REF_FILES test files is generic and skipped."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_task

TID = "task-1"
SOURCE = "web/audio.js"
TEST_MENTION = "web/tests/clip.test.js"


class TestRefsDefinedSymbolsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="synthetic-test-refs-")
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.d = os.path.join(self.root, "work")
        os.makedirs(self.d)

    def put(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def brief(self, text):
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write(text)

    def refs(self):
        return plan_check_task.check_test_refs(self.d, TID, self.root)

    def test_goal_word_the_predicted_file_does_not_define_is_no_symbol(self):
        self.brief(f"Goal: `clipMeta` gets a field\nPredicted paths: {SOURCE}\nDone: ok\n")
        self.put(SOURCE, "def other():\n    pass\n")
        self.put(TEST_MENTION, "assert clipMeta(1)\n")
        self.assertEqual(self.refs(), [])

    def test_decoy_generic_word_defined_in_no_predicted_file_is_no_symbol(self):
        self.brief(f"Goal: ok\nPredicted paths: {SOURCE}\nDone: `commit` and `interval` are kept\n")
        self.put(SOURCE, "interval = 5\n")
        self.put(TEST_MENTION, "commit('x')\n")
        self.assertEqual(self.refs(), [])

    def test_test_mentioning_a_defined_symbol_is_a_problem(self):
        self.brief(f"Goal: `clipMeta` gets a field\nPredicted paths: {SOURCE}\nDone: ok\n")
        self.put(SOURCE, "clipMeta = 1\n")
        self.put(TEST_MENTION, "assert clipMeta(1)\n")
        probs = self.refs()
        self.assertEqual(len(probs), 1)
        self.assertIn(TEST_MENTION, probs[0])
        self.assertIn("`clipMeta`", probs[0])

    def test_predicted_file_stem_counts_as_a_symbol(self):
        self.brief(f"Goal: `audio` is the module\nPredicted paths: {SOURCE}\nDone: ok\n")
        self.put(TEST_MENTION, "import audio\n")
        self.assertEqual(len(self.refs()), 1)

    def test_symbol_in_more_than_the_cap_of_test_files_is_generic_and_skipped(self):
        self.brief(f"Goal: `interval` is set\nPredicted paths: {SOURCE}\nDone: ok\n")
        self.put(SOURCE, "interval = 5\n")
        for i in range(4):
            self.put(f"web/tests/t{i}.test.js", "interval(1)\n")
        self.assertEqual(self.refs(), [])

    def test_zero_cap_turns_the_generic_skip_off(self):
        self.brief(f"Goal: `interval` is set\nPredicted paths: {SOURCE}\nDone: ok\n")
        self.put(SOURCE, "interval = 5\n")
        for i in range(4):
            self.put(f"web/tests/t{i}.test.js", "interval(1)\n")
        with mock.patch.object(plan_check_task, "MAX_TEST_REF_FILES", 0):
            self.assertEqual(len(self.refs()), 4)


if __name__ == "__main__":
    unittest.main()
