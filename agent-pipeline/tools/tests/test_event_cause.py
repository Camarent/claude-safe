"""Event cause reader: the named fields win, the old why and reason text is the fallback for events that carry no field."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import event_cause
from pipeline.configuration import (
    CAUSE_DOCFIX,
    CAUSE_E1A,
    CAUSE_E1B,
    CAUSE_E1C,
    CAUSE_E1D,
    CAUSE_ENV_REPAIR_GATES,
    CAUSE_ENV_REPAIR_TEST,
    CAUSE_ESCALATION_GATE,
    CAUSE_JOB_CHECK,
    CAUSE_OTHER,
    CAUSE_PREFLIGHT,
    CAUSE_PREREVIEW,
    CAUSE_QUALITY_RUN,
    CAUSE_RESEARCH_APPLY,
    CAUSE_ROUTE,
    CAUSE_SCOPE,
    CAUSE_TASK_GATES,
    CAUSE_TEST_RUN,
    CAUSE_VERIFY,
    CODE_CHECK_ERROR,
    CODE_KILLED,
    CODE_NO_REPORT,
    CODE_NO_VERDICT,
    CODE_OTHER,
    CODE_STUB,
    DOCFIX_WHY,
    E1_WHY,
    ENV_REPAIR_WHY,
    ESCALATION_GATE_WHY,
    EV_DISPATCH,
    EXTRA_ROUND_WHY,
    JOB_CHECK_WHY,
    KILLED_RC,
    NO_REPORT_REASON,
    NO_VERDICT_REASON,
    PREFLIGHT_WHY,
    PREREVIEW_WHY,
    QUALITY_RUN_WHY,
    RESEARCH_APPLY_WHY,
    ROUTE_PREFIX,
    SCOPE_WHY,
    SCRIPT,
    STUB_REASON,
    TASK_GATES_WHY,
    TEST_RUN_WHY,
    VERIFY_WHY,
)
from pipeline.configuration.step_texts import CHECK_ERROR_REASON

REWORDED_WHY = "the dev was sent back with new words"


def dispatch(i, why, task="t1", role=SCRIPT, **fields):
    return {"ev": EV_DISPATCH, "id": i, "task": task, "role": role, "why": why, **fields}


class CauseField(unittest.TestCase):
    def test_field_beats_reworded_why(self):
        e = dispatch("d1", REWORDED_WHY, cause=CAUSE_E1B)
        self.assertEqual(event_cause.cause(e), CAUSE_E1B)

    def test_field_beats_a_why_of_another_cause(self):
        e = dispatch("d1", E1_WHY["a"], cause=CAUSE_TEST_RUN)
        self.assertEqual(event_cause.cause(e), CAUSE_TEST_RUN)

    def test_unrecognised_field_falls_back_to_the_why(self):
        e = dispatch("d1", E1_WHY["a"], cause="not-a-cause")
        self.assertEqual(event_cause.cause(e), CAUSE_E1A)

    def test_missing_why_and_field_is_other(self):
        self.assertEqual(event_cause.cause({"ev": EV_DISPATCH, "id": "d1"}), CAUSE_OTHER)


class CauseOfOldWhy(unittest.TestCase):
    def test_each_e1_letter_gives_its_cause(self):
        for letter, cause in (("a", CAUSE_E1A), ("b", CAUSE_E1B), ("c", CAUSE_E1C), ("d", CAUSE_E1D)):
            with self.subTest(letter=letter):
                self.assertEqual(event_cause.cause_of_why(E1_WHY[letter]), cause)

    def test_each_script_word_gives_its_cause(self):
        cases = (
            (TEST_RUN_WHY, CAUSE_TEST_RUN),
            (QUALITY_RUN_WHY, CAUSE_QUALITY_RUN),
            (TASK_GATES_WHY, CAUSE_TASK_GATES),
            (ESCALATION_GATE_WHY, CAUSE_ESCALATION_GATE),
            (PREFLIGHT_WHY, CAUSE_PREFLIGHT),
            (PREREVIEW_WHY, CAUSE_PREREVIEW),
            (JOB_CHECK_WHY, CAUSE_JOB_CHECK),
            (SCOPE_WHY, CAUSE_SCOPE),
            (DOCFIX_WHY, CAUSE_DOCFIX),
            (VERIFY_WHY, CAUSE_VERIFY),
            (RESEARCH_APPLY_WHY, CAUSE_RESEARCH_APPLY),
        )
        for why, cause in cases:
            with self.subTest(cause=cause):
                self.assertEqual(event_cause.cause_of_why(why), cause)

    def test_env_repair_depends_on_the_red_step_it_repairs(self):
        self.assertEqual(event_cause.cause_of_why(f"{ENV_REPAIR_WHY}: {TEST_RUN_WHY}"), CAUSE_ENV_REPAIR_TEST)
        self.assertEqual(event_cause.cause_of_why(f"{ENV_REPAIR_WHY}: {TASK_GATES_WHY}"), CAUSE_ENV_REPAIR_GATES)

    def test_route_prefix_and_e1_letter_anywhere_give_route(self):
        self.assertEqual(event_cause.cause_of_why(f"{ROUTE_PREFIX} unlogged: Sonnet dispatch"), CAUSE_ROUTE)
        self.assertEqual(event_cause.cause_of_why("Sonnet dispatch after E1(c) was logged"), CAUSE_ROUTE)

    def test_unknown_why_is_other(self):
        self.assertEqual(event_cause.cause_of_why(REWORDED_WHY), CAUSE_OTHER)
        self.assertEqual(event_cause.cause_of_why(None), CAUSE_OTHER)

    def test_replan_why_with_no_cause_word_is_other(self):
        self.assertEqual(event_cause.cause_of_why("replan: the architect rewrites the task file"), CAUSE_OTHER)

    def test_retried_test_run_keeps_its_cause(self):
        self.assertEqual(event_cause.cause_of_why(f"{TEST_RUN_WHY}, retried after a red run"), CAUSE_TEST_RUN)


class ExtraRound(unittest.TestCase):
    def test_extra_round_joined_to_an_e1_why_gives_both_facts(self):
        why = f"{E1_WHY['b']}; {EXTRA_ROUND_WHY}"
        e = dispatch("d1", why)
        self.assertEqual(event_cause.cause(e), CAUSE_E1B)
        self.assertTrue(event_cause.extra_round(e))

    def test_extra_round_field_beats_a_why_without_the_text(self):
        self.assertTrue(event_cause.extra_round(dispatch("d1", REWORDED_WHY, extra_round=True)))

    def test_field_false_beats_the_why_text(self):
        self.assertFalse(event_cause.extra_round(dispatch("d1", EXTRA_ROUND_WHY, extra_round=False)))

    def test_non_bool_field_falls_back_to_the_why(self):
        self.assertTrue(event_cause.extra_round(dispatch("d1", EXTRA_ROUND_WHY, extra_round="yes")))
        self.assertFalse(event_cause.extra_round(dispatch("d1", E1_WHY["c"], extra_round="yes")))

    def test_writer_fields_hold_cause_and_extra_round(self):
        fields = event_cause.dispatch_fields(f"{E1_WHY['a']}; {EXTRA_ROUND_WHY}")
        self.assertEqual(fields, {"cause": CAUSE_E1A, "extra_round": True})


class ReasonCode(unittest.TestCase):
    def test_each_unclear_reason_gives_its_code(self):
        cases = (
            (NO_VERDICT_REASON, CODE_NO_VERDICT),
            (NO_REPORT_REASON, CODE_NO_REPORT),
            (STUB_REASON, CODE_STUB),
            (CHECK_ERROR_REASON, CODE_CHECK_ERROR),
            (f"wave: claude {KILLED_RC}-9", CODE_KILLED),
        )
        for reason, code in cases:
            with self.subTest(code=code):
                self.assertEqual(event_cause.code_of_reason(reason), code)

    def test_other_and_missing_reasons_are_other(self):
        self.assertEqual(event_cause.code_of_reason("DONE"), CODE_OTHER)
        self.assertEqual(event_cause.code_of_reason(None), CODE_OTHER)

    def test_field_beats_reworded_reason(self):
        e = {"ev": "report", "reason": "reworded", "reason_code": CODE_STUB}
        self.assertEqual(event_cause.reason_code(e), CODE_STUB)
        self.assertFalse(event_cause.is_unclear({"ev": "report", "reason": "reworded", "reason_code": CODE_OTHER}))

    def test_unrecognised_field_falls_back_to_the_reason(self):
        e = {"ev": "report", "reason": NO_REPORT_REASON, "reason_code": ["list"]}
        self.assertEqual(event_cause.reason_code(e), CODE_NO_REPORT)
        self.assertTrue(event_cause.is_unclear(e))

    def test_is_unclear_is_true_for_the_five_codes_only(self):
        self.assertTrue(event_cause.is_unclear({"reason": STUB_REASON}))
        self.assertFalse(event_cause.is_unclear({"reason": "DONE"}))

    def test_report_fields_hold_the_reason_code(self):
        self.assertEqual(event_cause.report_fields(KILLED_RC), {"reason_code": CODE_KILLED})


class ScriptIdsAndRoutes(unittest.TestCase):
    def test_script_ids_match_the_cause_of_this_tasks_script_dispatches(self):
        mine = [
            dispatch("s1", TEST_RUN_WHY),
            dispatch("s2", REWORDED_WHY, cause=CAUSE_TEST_RUN),
            dispatch("s3", QUALITY_RUN_WHY),
            dispatch("d1", TEST_RUN_WHY, role="dev"),
        ]
        self.assertEqual(event_cause.script_ids(mine, CAUSE_TEST_RUN), {"s1", "s2"})

    def test_reordered_events_of_a_wave_give_the_same_ids(self):
        mine = [dispatch("s1", TEST_RUN_WHY, task="t1"), dispatch("s9", TEST_RUN_WHY, task="t2")]
        other_first = [dispatch("s9", TEST_RUN_WHY, task="t2"), dispatch("s1", TEST_RUN_WHY, task="t1")]
        self.assertEqual(event_cause.script_ids([e for e in mine if e["task"] == "t1"], CAUSE_TEST_RUN), {"s1"})
        self.assertEqual(event_cause.script_ids([e for e in other_first if e["task"] == "t1"], CAUSE_TEST_RUN), {"s1"})

    def test_route_logged_for_e1_and_route_causes_only(self):
        self.assertTrue(event_cause.route_logged(dispatch("d1", E1_WHY["d"])))
        self.assertTrue(event_cause.route_logged(dispatch("d1", f"{ROUTE_PREFIX} something")))
        self.assertFalse(event_cause.route_logged(dispatch("d1", PREREVIEW_WHY)))

    def test_ask_task_is_the_text_before_the_first_colon_space(self):
        self.assertEqual(event_cause.ask_task({"message": "t1: retry the dev: again"}), "t1")
        self.assertEqual(event_cause.ask_task({"message": "no colon here"}), "no colon here")

    def test_same_ask_compares_the_text_before_the_colon(self):
        asked = {"ev": "ask", "message": "t1: first detail"}
        self.assertTrue(event_cause.same_ask(asked, "t1: second detail"))
        self.assertFalse(event_cause.same_ask(asked, "t2: first detail"))
        self.assertFalse(event_cause.same_ask({"ev": EV_DISPATCH, "message": "t1: x"}, "t1: x"))


if __name__ == "__main__":
    unittest.main()
