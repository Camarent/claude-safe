"""Nit tier: a nit-only reviewer FAIL closes as PASS only after NIT_TIER_ROUNDS failed rounds; its nits go to the backlog file as open nit entries; a real finding is never closed."""

import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import steps_review
from pipeline.backlog_file import BacklogStore
from pipeline.configuration import BACKLOG_NOTES_PATH, BACKLOG_PROBLEM_MAX, ENV_BACKLOG_BATCH, EV_REPORT, FAIL, MAX_ROUNDS, PASS
from tests.support.tmpdirs import tracked_mkdtemp

NITS = "wrong 0, risky 0, nit 2\n- rename the helper foo\n- drop the unused import bar\n"
REAL = "wrong 1, risky 0, nit 1\n- pipeline/x.py:12 returns the wrong value\n- rename the helper foo\n"
REVIEW_REPORT = (
    "VERDICT: FAIL\n"
    "Criteria:\n"
    "- C1: the helper is named\n"
    "- C2: the tests pass\n"
    "- C3: the docs match\n"
    "wrong 0, risky 0, nit 2\n"
    "Findings:\n"
    "1. nit: a\n"
    "2. nit: b\n"
    "\n"
    "```json status\n"
    '{"verdict": "FAIL", "counts": {"wrong": 0, "risky": 0, "nit": 2}}\n'
    "```\n"
)
PROSE_NITS = "VERDICT: FAIL\nwrong 0, risky 0, nit 2\nrename the helper foo\nand drop bar\n"


def _filed(path):
    """-> (kind, problem, src) of each open entry the store holds at `path`."""
    return [(e.kind, e.problem, e.src) for e in BacklogStore(path, "proj").entries()]


class NitTierTest(unittest.TestCase):
    def setUp(self):
        self.dir = tracked_mkdtemp()
        self.a = types.SimpleNamespace(dir=self.dir, stage="s")
        self.task = {"id": "nit-task"}
        self.last = {"id": "r9", "ev": EV_REPORT, "role": "reviewer", "verdict": FAIL, "file": os.path.join(self.dir, "review.md")}
        self.backlog = os.path.join(self.dir, BACKLOG_NOTES_PATH)
        self.log = mock.Mock()
        self.disp = mock.Mock(return_value={"action": "dispatch", "role": "dev"})

    def _run(self, rounds, text, extra_rounds=0):
        with open(self.last["file"], "w", encoding="utf-8") as f:
            f.write(text)
        return steps_review._after_reviewer(
            self.a, self.task, [self.last], "r9", types.SimpleNamespace(rounds=rounds), self.last, self.disp, extra_rounds, self.log
        )

    def test_nit_only_fail_before_n_is_not_closed(self):
        with mock.patch.object(steps_review, "NIT_TIER_ROUNDS", 3):
            out = self._run(1, NITS)  # one failed round: the dev reworks the nits
        self.assertEqual(out, {"action": "dispatch", "role": "dev"})
        self.assertEqual(self.disp.call_count, 1)
        self.log.assert_not_called()
        self.assertFalse(os.path.exists(self.backlog))

    def test_nit_only_fail_at_configured_n_closes_as_pass_and_files_nits_as_open_entries(self):
        # the default N is MAX_ROUNDS: a fixed round count, so a huge N in limits.py fails this test
        self.assertIsNone(self._run(MAX_ROUNDS, NITS))
        self.disp.assert_not_called()
        self.log.assert_called_once()
        self.assertEqual(self.log.call_args.args[1]["verdict"], PASS)
        self.assertEqual(_filed(self.backlog), [("nit", "rename the helper foo", ("r9",)), ("nit", "drop the unused import bar", ("r9",))])

    def test_driver_filed_nits_carry_the_batch_of_the_environment(self):
        with mock.patch.dict(os.environ, {ENV_BACKLOG_BATCH: "backlog-auto-3"}):
            self.assertIsNone(self._run(MAX_ROUNDS, NITS))
        origins = [e.origin for e in BacklogStore(self.backlog, "proj").entries()]
        self.assertEqual(origins, [f"{Path(self.dir).resolve().name}@backlog-auto-3"] * 2)

    def test_nits_append_to_existing_backlog_notes(self):
        os.makedirs(os.path.dirname(self.backlog))
        with open(self.backlog, "w", encoding="utf-8") as f:
            f.write("- older note")  # no trailing newline: an unparsed line, kept byte for byte
        self.assertIsNone(self._run(MAX_ROUNDS, NITS))
        self.assertEqual(BacklogStore(self.backlog, "proj").unparsed(), ["- older note"])
        self.assertIn(("nit", "rename the helper foo", ("r9",)), _filed(self.backlog))

    def test_reviewer_report_files_one_entry_per_finding_not_per_line(self):
        self.assertIsNone(self._run(MAX_ROUNDS, REVIEW_REPORT))
        self.assertEqual(_filed(self.backlog), [("nit", "nit: a", ("r9",)), ("nit", "nit: b", ("r9",))])

    def test_nit_report_without_list_item_files_one_entry(self):
        self.assertIsNone(self._run(MAX_ROUNDS, PROSE_NITS))
        self.assertEqual(_filed(self.backlog), [("nit", "rename the helper foo and drop bar", ("r9",))])

    def test_entry_done_text_names_the_review_id(self):
        self.assertIsNone(self._run(MAX_ROUNDS, NITS))
        done = {e.done for e in BacklogStore(self.backlog, "proj").entries()}
        self.assertEqual(done, {"check the nit from review r9 is fixed or dropped"})

    def test_long_nit_is_cut_to_the_limit_with_an_ellipsis(self):
        long_nit = "- " + "x" * (BACKLOG_PROBLEM_MAX + 50)
        self.assertIsNone(self._run(MAX_ROUNDS, f"VERDICT: FAIL\nwrong 0, risky 0, nit 1\n{long_nit}\n"))
        ((kind, problem, _),) = _filed(self.backlog)
        self.assertEqual(kind, "nit")
        self.assertEqual(len(problem), BACKLOG_PROBLEM_MAX)
        self.assertTrue(problem.endswith("..."))

    def test_bar_and_line_break_in_a_nit_are_cleaned_not_lost(self):
        text = "VERDICT: FAIL\nwrong 0, risky 0, nit 1\nFindings:\n- rename a | b\n  and c\n"
        self.assertIsNone(self._run(MAX_ROUNDS, text))
        self.assertEqual(_filed(self.backlog), [("nit", "rename a / b and c", ("r9",))])

    def test_duplicate_finding_adds_no_second_entry(self):
        text = "VERDICT: FAIL\nwrong 0, risky 0, nit 2\nFindings:\n- rename the helper foo\n- Rename  the helper foo\n"
        self.assertIsNone(self._run(MAX_ROUNDS, text))
        self.assertEqual(len(_filed(self.backlog)), 1)

    def test_store_error_is_logged_as_warning_and_the_review_goes_on(self):
        with open(os.path.join(self.dir, ".notes"), "w", encoding="utf-8") as f:
            f.write("a file where the notes folder must be")  # the folder cannot be made: a real OSError
        with self.assertLogs(level="WARNING") as logs:
            self.assertIsNone(self._run(MAX_ROUNDS, NITS))
        self.assertIn("nit not filed", "".join(logs.output))
        self.log.assert_called_once()
        self.assertEqual(self.log.call_args.args[1]["verdict"], PASS)

    def test_finished_work_items_are_skipped_and_real_nits_kept(self):
        text = "VERDICT: FAIL\nwrong 0, risky 0, nit 2\nFindings:\n- task-8 nit (x): C1: DONE\n- C2: PASS.\n- rename the helper foo\n"
        self.assertIsNone(self._run(MAX_ROUNDS, text))
        self.assertEqual(_filed(self.backlog), [("nit", "rename the helper foo", ("r9",))])

    def test_skipped_finished_work_item_is_logged_at_warning(self):
        text = "VERDICT: FAIL\nwrong 0, risky 0, nit 1\nFindings:\n- C1: DONE\n  but the wiring is missing\n- rename the helper foo\n"
        with self.assertLogs(level="WARNING") as logs:
            self.assertIsNone(self._run(MAX_ROUNDS, text))
        self.assertEqual(len(logs.records), 1)
        self.assertIn("C1: DONE but the wiring is missing", logs.output[0])

    def test_finished_work_without_findings_heading_writes_nothing(self):
        text = "VERDICT: FAIL\nwrong 0, risky 0, nit 1\n- task-8 nit (x): C1: DONE\n"
        self.assertIsNone(self._run(MAX_ROUNDS, text))
        self.assertFalse(os.path.exists(self.backlog))

    def test_finished_prose_under_findings_heading_writes_nothing(self):
        text = "VERDICT: FAIL\nwrong 0, risky 0, nit 1\nFindings:\nC1: DONE.\n"
        self.assertIsNone(self._run(MAX_ROUNDS, text))
        self.assertFalse(os.path.exists(self.backlog))

    def test_finished_lines_without_findings_heading_keep_the_real_nit(self):
        for nit in ("- rename the helper foo", "a.py:7 rename the helper foo"):
            with self.subTest(nit=nit):
                text = f"VERDICT: FAIL\nwrong 0, risky 0, nit 1\nC1: PASS.\n- C2: MET [x]\n- C3: DONE\n{nit}\n"
                self.assertIsNone(self._run(MAX_ROUNDS, text))
                self.assertEqual(_filed(self.backlog), [("nit", nit.removeprefix("- "), ("r9",))])
                os.remove(self.backlog)

    def test_open_criteria_decoys_stay_written(self):
        decoys = (
            "C1: NOT DONE",
            "C1: not DONE",
            "C1: NOT  DONE",
            "C1: the defect is still there",
            "C1: DONE for some cases BUT C2 is open",
            "C1: the thing, UNDONE",
            "nit: constant DONE should be renamed",
            "task-8 nit (x): C1 the helper is wired, DONE",
            "C1: DONE. But the wiring is missing",
            "C1: not yet DONE",
            "C1: the flag is never set to DONE",
            "C1 is open, the probe must print: MET",
            "C1 is open, the wiring: DONE",
            "C2: PASS [a.py:1], yet the helper name misleads",
        )
        for decoy in decoys:
            with self.subTest(decoy=decoy):
                self.assertIsNone(self._run(MAX_ROUNDS, f"VERDICT: FAIL\nwrong 0, risky 0, nit 1\nFindings:\n- {decoy}\n"))
                self.assertIn(decoy, [problem for _, problem, _ in _filed(self.backlog)])
                os.remove(self.backlog)

    def test_real_finding_is_never_closed(self):
        out = self._run(MAX_ROUNDS, REAL)
        self.assertIsNotNone(out)  # the lead is asked, or an extra round runs: never a PASS
        self.log.assert_not_called()
        self.assertFalse(os.path.exists(self.backlog))


if __name__ == "__main__":
    unittest.main()
