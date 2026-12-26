"""Review checks by script, before the report preflight: an empty job diff and red related tests (red on the job, green on the job base) send the
dev back as a free round; an empty diff after PREREVIEW_FREE_ROUNDS send-backs asks the main agent; a related-test send-back stops at the cap."""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import review_checks, steps_review
from pipeline.configuration import (
    CAUSE_EMPTY_DIFF,
    CAUSE_RELATED_TESTS,
    DONE,
    EMPTY_DIFF_WHY,
    EVENT_CAUSES,
    FAIL,
    PREREVIEW_FREE_ROUNDS,
    RELATED_TESTS_WHY,
    WORK_DIR,
)
from pipeline.event_cause import script_ids
from pipeline.report_preflight import PREFLIGHT_WHY
from pipeline.util import work_path
from tests.support.task_gates import TASK, _SeqBase, dev, ev

BASE = "stage-base"


class ReviewChecksDispatchTest(_SeqBase):
    def setUp(self):
        super().setUp()
        self.cfg(gates=[])
        patcher = mock.patch.object(steps_review, "job_info", return_value={"root": self.d, "base": BASE})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.brief = work_path(os.path.join(self.d, WORK_DIR, "s"), TASK["id"] + ".md", create=True)
        Path(self.brief).write_text("Title\nDone: C1 fix it\n", encoding="utf-8")
        self.rep = Path(self.d, "d1.md")
        self.rep.write_text("C1 done.\n", encoding="utf-8")

    def dev_done(self):
        return [dev("d1"), ev("report", id="d1", role="dev", verdict=DONE, file=str(self.rep))]

    def check_dispatch(self, i, why):
        return ev("dispatch", id=i, agent="script", role="script", model=None, why=why)

    def check_report(self, i, verdict):
        f = Path(self.d, f"{i}.md")
        f.write_text(f"VERDICT: {verdict}\nmsg\n", encoding="utf-8")
        return ev("report", id=i, role="script", verdict=verdict, file=str(f))

    def empty_check(self, mine, verdict):
        """mine + the empty-diff check dispatched and reported with VERDICT."""
        i = f"ec{len(mine)}"
        return [*mine, self.check_dispatch(i, EMPTY_DIFF_WHY), self.check_report(i, verdict)], None

    def test_dev_done_dispatches_the_empty_diff_check_before_the_preflight(self):
        r = self.nxt(self.dev_done(), TASK)
        self.assertEqual((r["role"], r["why"]), ("script", EMPTY_DIFF_WHY))
        self.assertIn("pipeline/review_checks.py", r["prompt"])
        self.assertIn("--check empty", r["prompt"])
        self.assertIn(BASE, r["prompt"])

    def test_empty_diff_fail_sends_the_dev_back_free_with_no_reviewer(self):
        mine, _ = self.empty_check(self.dev_done(), FAIL)
        r = self.nxt(mine, TASK)
        self.assertEqual((r["action"], r["role"], r["free"]), ("dispatch", "dev", True))
        self.assertNotEqual(r["role"], "reviewer")

    def test_empty_diff_check_is_skipped_for_report_and_research_tasks(self):
        for kind in ("report", "research"):
            with self.subTest(kind=kind), mock.patch.object(steps_review, "_task_type", return_value=kind):
                self.assertNotEqual(self.nxt(self.dev_done(), TASK)["why"], EMPTY_DIFF_WHY)

    def test_empty_diff_after_the_send_backs_asks_main_never_the_reviewer(self):
        mine = self.dev_done()
        for _ in range(PREREVIEW_FREE_ROUNDS):
            mine, _ = self.empty_check(mine, FAIL)
            mine.append(dev("e", free=True))
            mine.append(ev("report", id="e", role="dev", verdict=DONE, file=str(self.rep)))
        mine, _ = self.empty_check(mine, FAIL)
        r = self.nxt(mine, TASK)
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("send-backs", r["message"])

    def test_empty_diff_done_goes_on_to_the_related_tests_check(self):
        mine, _ = self.empty_check(self.dev_done(), DONE)
        r = self.nxt(mine, TASK)
        self.assertEqual((r["role"], r["why"]), ("script", RELATED_TESTS_WHY))
        self.assertIn("--check tests", r["prompt"])

    def test_red_related_test_sends_the_dev_back_free(self):
        mine, _ = self.empty_check(self.dev_done(), DONE)
        r = self.nxt(mine, TASK)
        mine += [self.check_dispatch(r["id"], RELATED_TESTS_WHY), self.check_report(r["id"], FAIL)]
        back = self.nxt(mine, TASK)
        self.assertEqual((back["action"], back["role"], back["free"]), ("dispatch", "dev", True))

    def test_related_test_sends_back_stop_at_the_cap_then_the_check_is_skipped(self):
        mine, _ = self.empty_check(self.dev_done(), DONE)
        for i in range(PREREVIEW_FREE_ROUNDS):
            mine += [
                self.check_dispatch(f"rt{i}", RELATED_TESTS_WHY),
                self.check_report(f"rt{i}", FAIL),
                dev(f"e{i}", free=True),
                ev("report", id=f"e{i}", role="dev", verdict=DONE, file=str(self.rep)),
            ]
        mine, _ = self.empty_check(mine, DONE)
        self.assertEqual(self.nxt(mine, TASK)["why"], PREFLIGHT_WHY)

    def test_both_checks_done_go_on_to_the_preflight(self):
        mine, _ = self.empty_check(self.dev_done(), DONE)
        r = self.nxt(mine, TASK)
        mine += [self.check_dispatch(r["id"], RELATED_TESTS_WHY), self.check_report(r["id"], DONE)]
        self.assertEqual(self.nxt(mine, TASK)["why"], PREFLIGHT_WHY)

    def test_the_new_causes_are_event_causes(self):
        self.assertIn(CAUSE_EMPTY_DIFF, EVENT_CAUSES)
        self.assertIn(CAUSE_RELATED_TESTS, EVENT_CAUSES)
        self.assertEqual(script_ids([self.check_dispatch("x", EMPTY_DIFF_WHY)], CAUSE_EMPTY_DIFF), {"x"})


class ReviewCheckScriptTest(unittest.TestCase):
    def test_empty_diff_check_fails_when_no_file_changed(self):
        with mock.patch.object(review_checks, "changed_paths", return_value=[]):
            passed, text = review_checks.check_empty("/root", BASE)
        self.assertFalse(passed)
        self.assertIn(BASE, text)

    def test_empty_diff_check_passes_when_a_file_changed(self):
        with mock.patch.object(review_checks, "changed_paths", return_value=["a.py"]):
            self.assertTrue(review_checks.check_empty("/root", BASE)[0])

    def test_a_test_red_on_the_base_too_does_not_count(self):
        # t1 red on the job and on the base; t2 red on the job only: only t2 sends the task back
        with (
            mock.patch.object(review_checks, "changed_paths", return_value=["a.py"]),
            mock.patch.object(review_checks, "related_tests", return_value=["t1", "t2"]),
            mock.patch.object(review_checks, "red_tests", return_value=[("t1", "boom"), ("t2", "crash")]),
            mock.patch.object(review_checks, "red_on_base", return_value={"t1"}),
        ):
            passed, text = review_checks.check_tests("/root", BASE)
        self.assertFalse(passed)
        self.assertIn("t2", text)
        self.assertNotIn("t1", text)

    def test_tests_red_only_on_the_base_pass(self):
        with (
            mock.patch.object(review_checks, "changed_paths", return_value=["a.py"]),
            mock.patch.object(review_checks, "related_tests", return_value=["t1"]),
            mock.patch.object(review_checks, "red_tests", return_value=[("t1", "boom")]),
            mock.patch.object(review_checks, "red_on_base", return_value={"t1"}),
        ):
            self.assertTrue(review_checks.check_tests("/root", BASE)[0])


if __name__ == "__main__":
    unittest.main()
