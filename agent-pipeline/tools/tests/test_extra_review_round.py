"""Extra dev round after the last failed review round: one dev round with the verbatim text of every failed review, then the lead."""

import json
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import steps, steps_dispatch, steps_history, steps_review
from pipeline.configuration import EXTRA_ROUND_WHY, MAX_TRIES, MODEL_HAIKU, MODEL_SONNET
from tests.support.task_gates import TASK, _SeqBase, dev, done, ev


def rev_dispatch(i):
    return ev("dispatch", id=i, agent="reviewer", role="reviewer", model="haiku", why=None, free=False)


def extra(i):
    return ev("dispatch", id=i, agent="dev", role="dev", model=MODEL_SONNET, why=EXTRA_ROUND_WHY, free=False)


class ExtraReviewRoundTest(_SeqBase):
    def review_fail(self, i, text):
        """A reviewer FAIL report event whose findings file holds TEXT."""
        f = Path(self.d, f"{i}.md")
        f.write_text(text, encoding="utf-8")
        return ev("report", id=i, role="reviewer", verdict="FAIL", file=str(f))

    def nxt(self, mine, task=TASK):
        self.a.orch_events = mine
        s = steps_history.TaskState(self.a, task, mine)
        return steps._after_reviewer(self.a, task, mine, "a9", s, mine[-1])

    def rework_text(self):
        files = sorted(Path(self.d).rglob("reviews-all-task-1-a9.md"))
        self.assertEqual(len(files), 1)
        return files[0].read_text(encoding="utf-8")

    def two_fails(self, model2=MODEL_SONNET):
        return [
            dev("d1"),
            done("d1"),
            rev_dispatch("r1"),
            self.review_fail("r1", "FIRST FINDING text\n"),
            dev("d2", model=model2),
            done("d2"),
            rev_dispatch("r2"),
            self.review_fail("r2", "SECOND FINDING text\n"),
        ]

    def test_first_fail_is_a_normal_dev_round(self):
        mine = [dev("d1"), done("d1"), rev_dispatch("r1"), self.review_fail("r1", "one\n")]
        r = self.nxt(mine)
        self.assertEqual((r["action"], r["role"], r["model"]), ("dispatch", "dev", MODEL_HAIKU))  # first FAIL: Haiku rework
        self.assertNotEqual(r.get("why"), EXTRA_ROUND_WHY)

    def test_second_fail_dispatches_extra_round_with_both_findings_verbatim(self):
        r = self.nxt(self.two_fails())
        self.assertEqual((r["action"], r["role"], r["model"]), ("dispatch", "dev", MODEL_SONNET))
        self.assertIn(EXTRA_ROUND_WHY, r["why"])
        text = self.rework_text()
        self.assertIn("FIRST FINDING text", text)
        self.assertIn("SECOND FINDING text", text)

    def test_the_extra_round_gets_what_to_do_and_the_current_diff(self):
        with mock.patch.object(steps_review, "job_diff", return_value="+the current line"):
            self.nxt(self.two_fails())
        text = self.rework_text()
        self.assertIn("+the current line", text)
        self.assertIn("DISPUTED: <finding id>", text)

    def answered(self, *reset):
        """The log of a task whose extra round ended DONE on the HEAD the last review saw; RESET events come after the extra dispatch."""
        fails = self.two_fails()
        fails[6]["head"] = "sha1"
        return [*fails, extra("d3"), *reset, done("d3")]

    def test_an_answer_without_a_commit_is_judged_once(self):
        mine = self.answered()
        self.a.orch_events = mine
        with mock.patch.object(steps_dispatch, "job_heads", return_value="sha1"):
            self.assertIsNone(steps_dispatch.no_commit_ask(self.a, TASK, mine))
            r = steps_dispatch.disp_reviewer(self.a, TASK, "a9", mine)
            self.assertIn("DISPUTED:", r["prompt"])
            self.assertIn(mine[-1]["file"], r["prompt"])
            self.assertIn("reviews-all-task-1-d3.md", r["prompt"])
            plain = self.two_fails()[:6]
            self.assertNotIn("DISPUTED:", steps_dispatch.disp_reviewer(self.a, TASK, "a9", plain)["prompt"])
            self.assertEqual(self.nxt([*mine, rev_dispatch("r3"), self.review_fail("r3", "three\n")])["action"], "ask_main")

    def test_used_up_reviewer_tries_do_not_stop_the_review_of_the_extra_round(self):
        mine = [*(rev_dispatch(f"x{i}") for i in range(MAX_TRIES)), *self.answered()]
        r = {"action": "dispatch", "agent": "reviewer"}
        self.assertEqual(steps_dispatch.capped(self.a, TASK, mine, r), r)
        fixed_red = [*mine, dev("d4"), done("d4")]  # a red check after the round sent the work to a plain dev
        self.assertEqual(steps_dispatch.capped(self.a, TASK, fixed_red, r), r)
        judged = [*fixed_red, rev_dispatch("r3")]
        self.assertEqual((steps_dispatch.capped(self.a, TASK, judged, r) or {})["action"], "ask_main")

    def test_an_auto_retry_of_the_extra_round_gives_no_second_one(self):
        log = [*self.answered(ev("retry", auto=True)), rev_dispatch("r3"), self.review_fail("r3", "three\n")]
        mine = steps_history.history(log, TASK["id"])
        self.assertEqual(steps_history.extra_rounds_ran(mine), 0)  # the marker dropped the dispatch
        self.assertEqual(steps_dispatch.extra_rounds_used(self.a, TASK, mine), 0)
        self.a.orch_events = log
        s = steps_history.TaskState(self.a, TASK, mine)
        self.assertEqual(steps._after_reviewer(self.a, TASK, mine, "a9", s, mine[-1])["action"], "ask_main")

    def test_a_reset_by_the_lead_allows_a_new_extra_round(self):
        self.a.orch_events = [*self.answered(), ev("retry")]
        self.assertEqual(steps_dispatch.extra_rounds_used(self.a, TASK, []), 0)

    def test_neither_used_up_tries_nor_the_judge_stop_the_extra_round(self):
        mine = [*(dev(f"x{i}") for i in range(MAX_TRIES)), *self.two_fails()]
        self.a.orch_events = mine
        r = steps.next_step(self.a, TASK, mine, "a9") or {}
        self.assertEqual((r["action"], r["role"]), ("dispatch", "dev"))
        self.assertIn(EXTRA_ROUND_WHY, r["why"])

    def test_next_fail_after_the_extra_round_goes_to_the_lead(self):
        mine = [*self.two_fails(), extra("d3"), done("d3"), rev_dispatch("r3"), self.review_fail("r3", "three\n")]
        r = self.nxt(mine)
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("review failed 3 rounds", r["message"])

    def test_the_project_limits_replace_the_defaults_and_the_ask_names_the_one_in_force(self):
        first_fail = [dev("d1"), done("d1"), rev_dispatch("r1"), self.review_fail("r1", "one\n")]
        many_devs = [*first_fail[:-1], *(dev(f"x{i}") for i in range(MAX_TRIES)), first_fail[-1]]
        self.assertIn(f"{MAX_TRIES} dev tries used", self.capped(many_devs)["message"])
        Path(self.d, "pipeline.local.json").write_text(json.dumps({"tool_settings": {"max_rounds": 1, "max_tries": MAX_TRIES + 3}}), encoding="utf-8")
        one_round = self.nxt(first_fail)  # no Haiku rework came before: the extra round is a Sonnet session all the same
        self.assertEqual((one_round["model"], EXTRA_ROUND_WHY in one_round["why"]), (MODEL_SONNET, True))
        again = [*first_fail, extra("d2"), done("d2"), rev_dispatch("r2"), self.review_fail("r2", "two\n")]
        self.assertIn("review failed 2 rounds (limit 1, and the extra round", self.nxt(again)["message"])
        self.assertEqual(self.capped(many_devs)["action"], "dispatch")
        Path(self.d, "pipeline.local.json").write_text(json.dumps({"tool_settings": {"max_tries": 1}}), encoding="utf-8")
        self.assertIn("1 dev tries used", self.capped(first_fail)["message"])

    def capped(self, mine):
        return steps_dispatch.capped(self.a, TASK, mine, {"action": "dispatch", "agent": "dev"})

    def test_setting_zero_restores_ask_main_at_second_fail(self):
        with mock.patch.object(steps, "REVIEW_EXTRA_ROUNDS", 0):
            r = self.nxt(self.two_fails())
        self.assertEqual(r["action"], "ask_main")

    def sonnet_twice(self):
        return [
            dev("d1", model=MODEL_SONNET),
            done("d1"),
            rev_dispatch("r1"),
            self.review_fail("r1", "one\n"),
            dev("d2", model=MODEL_SONNET),
            done("d2"),
            rev_dispatch("r2"),
            self.review_fail("r2", "two\n"),
        ]

    def test_extra_round_is_sonnet_never_opus_after_several_sonnet_devs(self):
        r = self.nxt(self.sonnet_twice())  # two Sonnet devs: the Opus extra-round route is gone, the model is e1.model_for's
        self.assertEqual((r["role"], r["model"]), ("dev", MODEL_SONNET))
        self.assertTrue(r["why"].startswith("E1("))
        self.assertIn(EXTRA_ROUND_WHY, r["why"])  # the extra round stays counted by its reason


if __name__ == "__main__":
    unittest.main()
