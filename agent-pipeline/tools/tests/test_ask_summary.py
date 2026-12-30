"""BLOCKED ask summary: a named report shows its verdict, counts and blocking lines (bounded), else its last lines; each task ask shows its TASKS.md title."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_wave_ask
from pipeline.configuration import TASKS_FILE


class AskSummaryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        self.args = SimpleNamespace(stage=self.d)

    def _ask(self, rep, step="task-1", cause="review failed 2 rounds"):
        msg = f"{step}: {cause}; findings {rep}; fix the cause, then `orch.py retry s --step {step}` (or `skip`)"
        return cli_wave_ask.ask_text(self.args, msg)

    def test_summary_keeps_verdict_counts_and_blocking_lines(self):
        rep = f"{self.d}/report-review.md"
        Path(rep).write_text(
            "Some prose about the run.\nVERDICT: FAIL\ncounts: wrong 1, risky 1, nit 2\nwrong: a.py:3 misses the guard\nnit: spelling\nrisky: b.py race\nFAIL: ptest 1\n",
            encoding="utf-8",
        )
        text = self._ask(rep)
        self.assertIn(f"summary, {rep}:", text)
        for kept in ("VERDICT: FAIL", "counts: wrong 1, risky 1, nit 2", "wrong: a.py:3 misses the guard", "risky: b.py race", "FAIL: ptest 1"):
            self.assertIn(f"    {kept}", text)
        self.assertNotIn("nit: spelling", text)
        self.assertNotIn("Some prose", text)

    def test_summary_is_bounded_to_12_lines_of_200_chars(self):
        rep = f"{self.d}/report-long.md"
        long_text = "wrong: " + "x" * 400
        lines = ["VERDICT: FAIL"] + [f"wrong: finding {i} {long_text}" for i in range(1, 30)]
        Path(rep).write_text("\n".join(lines) + "\n", encoding="utf-8")
        text = self._ask(rep)
        summary = text.split(f"summary, {rep}:\n")[1].split("\n  suggested")[0].split("\n")
        self.assertEqual(len(summary), 12)
        self.assertTrue(all(len(x) <= 200 for x in summary))
        self.assertIn("    wrong: finding 1 ", text)
        self.assertNotIn("finding 13 ", text)

    def test_report_without_summary_lines_falls_back_to_last_tail_lines(self):
        rep = f"{self.d}/report-plain.md"
        Path(rep).write_text("".join(f"l{i}\n" for i in range(1, 11)), encoding="utf-8")
        text = self._ask(rep)
        self.assertIn(f"error tail, {rep}:\n    l6\n    l7\n    l8\n    l9\n    l10", text)
        self.assertNotIn("summary", text)

    def test_summary_that_names_no_cause_keeps_the_last_lines(self):
        cause = "CI red on stage/dev-cwd: ci"
        for name, head in (
            ("verdict", "VERDICT: BLOCKED"),
            ("counts", "VERDICT: FAIL\ncounts: wrong 1, risky 0, nit 0"),
            ("exit", "VERDICT: BLOCKED\nFAIL exit 127 (log: /x/q.log)"),
        ):
            with self.subTest(name):
                rep = f"{self.d}/report-{name}.md"
                Path(rep).write_text(f"{head}\n" + "".join(f"l{i}\n" for i in range(1, 7)) + f"{cause}\n", encoding="utf-8")
                text = self._ask(rep)
                self.assertIn(f"error tail, {rep}:\n    VERDICT: ", text)
                self.assertIn(f"    l6\n    {cause}", text)
                self.assertNotIn("    l1\n", text)

    def test_summary_escapes_non_printable_text(self):
        rep = f"{self.d}/report-escape.md"
        Path(rep).write_text("VERDICT: FAIL\nwrong: a\u200bb\n", encoding="utf-8")
        text = self._ask(rep)
        self.assertIn("    wrong: a\\u200Bb", text)
        self.assertNotIn("\u200b", text)

    def test_task_ask_shows_its_tasks_md_title(self):
        Path(self.d, TASKS_FILE).write_text(
            "## Tasks\n- task-1 L177: rework brief names the dev verdict words - review: task - depends: task-2\n- task-2 L174: other - review: task\n",
            encoding="utf-8",
        )
        rep = f"{self.d}/report-t.md"
        Path(rep).write_text("VERDICT: FAIL\n", encoding="utf-8")
        text = self._ask(rep)
        self.assertIn("task-1: review failed 2 rounds", text)
        self.assertIn("  task: rework brief names the dev verdict words\n", text)

    def test_ask_without_known_task_shows_no_title(self):
        text = self._ask(f"{self.d}/missing.md", step="merge-w1", cause="FAIL but no conflict")
        self.assertNotIn("  task:", text)


if __name__ == "__main__":
    unittest.main()
