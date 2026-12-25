"""task_text: a field counts only at a line start and outside fenced code blocks; the anchor is what keeps decoys out."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import task_text

TASK = """# task-9: Example
Goal: fix the thing
Test: cs-qrun -- pytest x.py
Done: C1: the thing works; proven by test_x.py
"""

# a Done line whose value names a backlog-notes file, as a planned task carries it
M25_TASK = """# task-4: Notes
Goal: record the notes
Done: C1: notes written to .work/retro-m25/phases/01-helpers-plan-checks/backlog-notes.md; the file lists every decision
Test: cs-qrun -- scripts/dev.sh test test_task_text.py
"""


class FieldTest(unittest.TestCase):
    def test_field_gives_each_value_stripped(self):
        self.assertEqual(task_text.field(TASK, "Done"), ["C1: the thing works; proven by test_x.py"])
        self.assertEqual(task_text.field(TASK, "Goal"), ["fix the thing"])

    def test_missing_field_gives_empty_list(self):
        self.assertEqual(task_text.field(TASK, "Outputs"), [])

    def test_empty_field_gives_empty_string(self):
        self.assertEqual(task_text.field("Done:   \n", "Done"), [""])

    def test_mid_line_decoy_is_not_a_field(self):
        text = "Goal: see x Done: y in the notes\nprose Done: z\n"
        self.assertEqual(task_text.field(text, "Done"), [])

    def test_mutation_anchor_dropped_would_match_mid_line(self):
        # the anchor is what keeps a mid-line `Done:` out: without it this text yields "y"
        text = "x Done: y\n"
        self.assertEqual(task_text.field(text, "Done"), [])
        self.assertNotIn("y", task_text.field(text, "Done"))

    def test_fenced_block_decoy_is_not_a_field(self):
        text = "Goal: g\n```\nDone: fake\n```\nDone: real\n"
        self.assertEqual(task_text.field(text, "Done"), ["real"])

    def test_tilde_fence_and_longer_closing_fence(self):
        text = "~~~text\nDone: fake\n~~~~\nDone: after\n"
        self.assertEqual(task_text.field(text, "Done"), ["after"])

    def test_longer_fence_is_not_closed_by_a_shorter_run(self):
        text = "````\n```\nDone: fake\n````\nDone: real\n"
        self.assertEqual(task_text.field(text, "Done"), ["real"])

    def test_fence_closes_only_on_same_character(self):
        text = "```\nDone: fake\n~~~\nDone: still-fake\n```\nDone: real\n"
        self.assertEqual(task_text.field(text, "Done"), ["real"])

    def test_m25_done_line_parses_to_one_value(self):
        values = task_text.field(M25_TASK, "Done")
        self.assertEqual(len(values), 1)
        self.assertIn("backlog-notes.md", values[0])


class LinesTest(unittest.TestCase):
    def test_lines_gives_name_value_pairs_in_file_order(self):
        self.assertEqual(
            task_text.lines(TASK, "Done", "Goal", "Test"),
            [("Goal", "fix the thing"), ("Test", "cs-qrun -- pytest x.py"), ("Done", "C1: the thing works; proven by test_x.py")],
        )

    def test_lines_skips_names_not_asked_for(self):
        self.assertEqual(task_text.lines(TASK, "Goal"), [("Goal", "fix the thing")])

    def test_lines_without_names_is_empty(self):
        self.assertEqual(task_text.lines(TASK), [])

    def test_lines_name_is_matched_as_a_whole_word_before_the_colon(self):
        text = "Doneish: no\nDone: yes\n"
        self.assertEqual(task_text.lines(text, "Done"), [("Done", "yes")])

    def test_lines_respects_fences(self):
        text = "```\nTest: fake\n```\nTest: real\n"
        self.assertEqual(task_text.lines(text, "Test"), [("Test", "real")])

    def test_lines_m25_done_line(self):
        self.assertEqual(
            [name for name, _ in task_text.lines(M25_TASK, "Goal", "Done", "Test")],
            ["Goal", "Done", "Test"],
        )


E2E_DONE = "Done: C1: an end-to-end flow runs in a browser against the running server and passes"
PLAIN_DONE = "Done: C1: the unit tests pass"


class HasE2eTaskTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name

    def write(self, tid, text):
        with open(os.path.join(self.d, tid + ".md"), "w", encoding="utf-8") as f:
            f.write(f"Goal: g\n{text}\n")

    def test_e2e_in_wave_one_counts_when_last_wave_is_plain(self):
        self.write("task-1", E2E_DONE)
        self.write("task-2", PLAIN_DONE)
        ents = [{"id": "task-1", "wave": 1}, {"id": "task-2", "wave": 2}]
        self.assertTrue(task_text.has_e2e_task(self.d, ents))

    def test_audit_fix_task_never_counts_as_the_e2e_task(self):
        self.write("task-1", PLAIN_DONE)
        self.write("task-2", f"Audit-fix: yes\n{E2E_DONE}")
        ents = [{"id": "task-1", "wave": 1}, {"id": "task-2", "wave": 2}]
        self.assertFalse(task_text.has_e2e_task(self.d, ents, skip_fix=True))

    def test_no_e2e_anywhere_is_false(self):
        self.write("task-1", PLAIN_DONE)
        ents = [{"id": "task-1", "wave": 1}]
        self.assertFalse(task_text.has_e2e_task(self.d, ents))


class DoneTokensTest(unittest.TestCase):
    FENCED = "Done: C1: a.py\n```\nDone: C2: fenced.py\n```\n"

    def test_tokens_of_field_values_in_file_order(self):
        self.assertEqual(task_text.done_tokens(TASK, ("Done",)), ["C1", "the", "thing", "works", "proven", "by", "test_x.py"])

    def test_fenced_field_is_skipped_by_default(self):
        self.assertEqual(task_text.done_tokens(self.FENCED, ("Done",)), ["C1", "a.py"])

    def test_include_fences_reads_the_fenced_field_too(self):
        self.assertEqual(task_text.done_tokens(self.FENCED, ("Done",), include_fences=True), ["C1", "a.py", "C2", "fenced.py"])


if __name__ == "__main__":
    unittest.main()
