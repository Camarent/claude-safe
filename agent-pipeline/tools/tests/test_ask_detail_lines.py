"""BLOCKED ask parsing: an indented line is detail of the ask above; with the stage's known steps, an unindented 'word: text' line of an unknown word is detail too."""

import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import fixer_hook
from pipeline.cli_wave_ask import _ask_text, known_steps, open_asks
from pipeline.configuration import BLOCKED_FILE, ORCH_LOG

ARGS = SimpleNamespace(stage="s")
KNOWN = {"dev-a", "merge-w1"}
MSG = "dev-a: dev answered ESCALATE twice\n  suggested: `orch.py retry --step dev-a`\n  note: stale copy\nptest: 3 failed\nVERDICT: FAIL\nERROR: boom\n"


def _steps(entries):
    return [entry[0] for entry in entries]


class AskDetailLinesTest(unittest.TestCase):
    def test_indented_lines_are_detail_of_the_ask_above(self):
        entries = open_asks("dev-a: dev stuck\n  suggested: `x`\n  note: stale copy\n")
        self.assertEqual(_steps(entries), ["dev-a"])

    def test_unknown_word_unindented_is_detail_with_known_steps(self):
        self.assertEqual(_steps(open_asks(MSG, KNOWN)), ["dev-a"])

    def test_unknown_word_unindented_is_new_ask_without_known_steps(self):
        self.assertEqual(_steps(open_asks("dev-a: dev stuck\nptest: 3 failed\n")), ["dev-a", "ptest"])

    def test_known_step_unindented_is_new_ask(self):
        self.assertEqual(_steps(open_asks("dev-a: dev stuck\nmerge-w1: no conflict\n", KNOWN)), ["dev-a", "merge-w1"])

    def test_first_line_is_entry_when_no_ask_is_above(self):
        self.assertEqual(_steps(open_asks("ptest: 3 failed\n  note: x\n", KNOWN)), ["ptest"])

    def test_ask_text_prints_unindented_detail_lines(self):
        text = _ask_text(ARGS, MSG, KNOWN)
        self.assertIn("  ptest: 3 failed", text)
        self.assertIn("  VERDICT: FAIL", text)
        self.assertIn("  ERROR: boom", text)

    def test_ask_text_gives_one_suggested_command_per_blocked_task(self):
        text = _ask_text(ARGS, MSG + "  suggested: `orch.py retry --step other`\n", KNOWN)
        suggested = [x for x in text.splitlines() if x.lstrip().startswith("suggested:")]
        self.assertEqual(len(suggested), 1, suggested)

    def test_ask_text_reparsed_keeps_the_same_steps(self):
        msg = "dev-a: dev stuck\nmerge-w1: no conflict\n  note: x\n"
        text = _ask_text(ARGS, msg, KNOWN)
        self.assertEqual(_steps(open_asks(text, KNOWN)), _steps(open_asks(msg, KNOWN)))

    def test_known_steps_of_stage_without_tasks_is_empty(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(known_steps(d), set())
            self.assertIn("  ptest: 3 failed", _ask_text(ARGS, MSG, known_steps(d)))

    def test_read_open_asks_names_only_known_steps(self):
        with tempfile.TemporaryDirectory() as stage:
            with open(os.path.join(stage, BLOCKED_FILE), "w", encoding="utf-8") as fh:
                fh.write(MSG)
            with open(os.path.join(stage, ORCH_LOG), "w", encoding="utf-8") as fh:
                fh.write(json.dumps({"task": "dev-a"}) + "\n")
            self.assertEqual(fixer_hook.read_open_asks(stage), ["dev-a"])


if __name__ == "__main__":
    unittest.main()
