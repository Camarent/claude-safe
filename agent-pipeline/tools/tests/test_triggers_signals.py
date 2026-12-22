"""Characterization tests for triggers.retro_signals: one case per signal."""

import json
import os
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import triggers
from pipeline.configuration import EVENT_KIND_KEY, EVENT_KNOWN_KEY
from tests.support.tmpdirs import tracked_mkdtemp

T1 = "task-1"  # task id; asserts use this name, not the literal (path-dependent check)
# a fix-plan dispatch that carries the known key: a log with it reads the Origin header
KNOWN_FIX_DISPATCH = {"ev": "dispatch", "id": "d0", "task": "fix-plan-1", "role": "architect", EVENT_KIND_KEY: "fix-plan", EVENT_KNOWN_KEY: []}


def table(n):
    rows = "".join(f"| task-{i} | a | dev | 1 | wave 1, haiku |\n" for i in range(1, n + 1))
    return (
        "| task | what | owner | price | review |\n|---|---|---|---|---|\n"
        + rows
        + "\n## Graph\nwave 1: "
        + ", ".join(f"task-{i}" for i in range(1, n + 1))
        + "\n"
    )


def rep(task, verdict, role="dev"):
    return {"ev": "report", "task": task, "role": role, "verdict": verdict}


class RetroSignalsTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp(prefix="synthetic-project-")
        self.w = os.path.join(self.d, ".work", "s")
        os.makedirs(self.w)
        self.a = SimpleNamespace(dir=self.d, stage="s")
        env = mock.patch.dict(os.environ, {"ORCH_MAX_DISPATCH": "20"})
        env.start()
        self.addCleanup(env.stop)

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def go(self, tasks=4, evs=(), trig=()):
        self.write(os.path.join(self.w, "TASKS.md"), table(tasks))
        self.write(os.path.join(self.w, "orch.jsonl"), "".join(json.dumps(e) + "\n" for e in evs))
        self.write(os.path.join(self.d, ".work", "triggers.jsonl"), "".join(json.dumps(e) + "\n" for e in trig))
        return triggers.retro_signals(self.a)

    def test_quiet_stage(self):
        self.assertEqual(self.go(), [])

    def test_high_effort(self):
        trig = [
            {"ev": "trigger", "stage": "s", "effort": "high", "id": "a1", "agent": "sec-auditor"},
            {"ev": "trigger", "stage": "other", "effort": "high", "id": "a2", "agent": "x"},
        ]
        self.assertEqual(self.go(trig=trig), [("high-effort", "1 call(s) at effort high: a1 sec-auditor")])

    def test_review_rounds(self):
        evs = [rep("task-1", "FAIL", "reviewer"), rep("task-1", "FAIL", "reviewer"), rep("task-2", "FAIL", "reviewer")]
        self.assertEqual(self.go(evs=evs), [("review-rounds", f"tasks with 2+ failed review rounds: {T1}")])

    def test_escalations(self):
        evs = [rep("task-1", "ESCALATE"), rep("task-2", "ESCALATE")]
        self.assertEqual(self.go(evs=evs), [("escalations", "2 of 4 tasks escalated to Sonnet (>25%)")])

    def test_useless_escalation(self):
        def disp(i, task, model):
            return {"ev": "dispatch", "id": i, "task": task, "role": "dev", "model": model}

        def dev(i, task, verdict):
            return {"ev": "report", "id": i, "task": task, "role": "dev", "verdict": verdict}

        evs = [disp("a1", "task-1", "haiku"), dev("a1", "task-1", "ESCALATE"), disp("a2", "task-1", "sonnet"), dev("a2", "task-1", "BLOCKED")]
        evs += [disp("a3", "task-2", "haiku"), dev("a3", "task-2", "ESCALATE"), disp("a4", "task-2", "sonnet"), dev("a4", "task-2", "DONE")]
        got = [x for x in self.go(evs=evs) if x[0] == "useless-escalations"]
        self.assertEqual(got, [("useless-escalations", f"Haiku ESCALATE then Sonnet not DONE, investigate: {T1}: haiku ESCALATE > sonnet BLOCKED")])

    def test_audit_fixes(self):
        evs = [rep("audit-sec", "FIXES"), rep("audit-arch", "CLEAN"), rep("audit-ux", "FIXES")]
        self.assertEqual(self.go(evs=evs), [("audit-fixes", "sec/arch audits asked for fixes: audit-sec")])

    def test_fix_share(self):
        evs = [rep("fix-plan-1", "DONE"), {"ev": "dispatch", "task": "task-4", "role": "dev"}, {"ev": "dispatch", "task": "task-3", "role": "dev"}]
        self.assertEqual(self.go(evs=evs), [("fix-share", "2 fix task(s) vs 2 base task(s) (>20%)")])

    def test_audit_fix_asks_are_not_stuck(self):
        evs = [rep("audit-sec", "FIXES", "sec-auditor")] + [{"ev": "ask", "message": "audit-sec: sec-auditor verdict FIXES"}] * 3
        self.assertEqual(self.go(evs=evs), [("audit-fixes", "sec/arch audits asked for fixes: audit-sec")])

    def test_non_audit_asks_still_stuck(self):
        evs = [rep("audit-sec", "FIXES", "sec-auditor"), {"ev": "ask", "message": "audit-sec: sec-auditor verdict FIXES"}]
        evs += [{"ev": "ask", "message": f"task-{i}: Test lines still red"} for i in range(1, 4)]
        self.assertEqual(
            self.go(evs=evs),
            [("audit-fixes", "sec/arch audits asked for fixes: audit-sec"), ("stuck", "3 ask_main stop(s), 0 retry/skip")],
        )

    def test_stuck_by_asks_and_by_manual_retry(self):
        self.assertEqual(self.go(evs=[{"ev": "ask"}] * 3), [("stuck", "3 ask_main stop(s), 0 retry/skip")])
        evs = [{"ev": "retry", "task": "task-1"}, {"ev": "skip", "task": "master-merged"}, {"ev": "skip", "task": "task-2", "auto": True}]
        self.assertEqual(self.go(evs=evs), [("stuck", "0 ask_main stop(s), 1 retry/skip")])

    def test_dispatches_over_three_quarters_of_the_limit(self):
        evs = [{"ev": "dispatch", "agent": "dev", "model": "sonnet", "task": f"x{i}"} for i in range(4)]
        with mock.patch.dict(os.environ, {"ORCH_MAX_DISPATCH": "5"}):
            self.assertEqual(self.go(evs=evs), [("dispatches", "4 Sonnet/Opus dispatches (limit 5)")])

    def test_missing_harness_escalate_matches_whole_phrases_only(self):
        self.write(os.path.join(self.d, "r1.md"), "VERDICT: ESCALATE\nESCALATE: the test harness is missing for the parser fixture\n")
        self.write(os.path.join(self.d, "r2.md"), "VERDICT: ESCALATE\nESCALATE: no harness changes needed, the spec contradicts itself\n")
        self.write(os.path.join(self.d, "r3.md"), "VERDICT: ESCALATE\nESCALATE: the spec contradicts itself\n")
        hit = triggers.missing_harness_escalate({"file": os.path.join(self.d, "r1.md")})
        self.assertEqual(hit, "the test harness is missing for the parser fixture")
        self.assertIsNone(triggers.missing_harness_escalate({"file": os.path.join(self.d, "r2.md")}))
        self.assertIsNone(triggers.missing_harness_escalate({"file": os.path.join(self.d, "r3.md")}))

    def fix_ids(self, evs, headed=("task-1",)):
        tasks = [{"id": "task-1"}, {"id": "task-2"}]
        for tid in headed:
            self.write(os.path.join(self.w, tid + ".md"), "Origin: fix-plan\nDone: x\n")
        return triggers.fix_task_ids(evs, tasks, self.w)

    def test_header_marks_fix_task_dispatched_before_its_report(self):
        evs = [
            KNOWN_FIX_DISPATCH,
            {"ev": "dispatch", "id": "d1", "task": "task-1", "role": "dev", "kind": "other"},
            {"ev": "report", "task": "fix-plan-1", "role": "architect", "kind": "fix-plan", "verdict": "DONE"},
            {"ev": "dispatch", "id": "d2", "task": "task-2", "role": "dev", "kind": "other"},
        ]
        self.assertEqual(self.fix_ids(evs), {"task-1"})

    def test_header_ignores_base_task_dispatched_after_report(self):
        evs = [
            KNOWN_FIX_DISPATCH,
            {"ev": "report", "task": "fix-plan-1", "role": "architect", "kind": "fix-plan", "verdict": "DONE"},
            {"ev": "dispatch", "id": "d2", "task": "task-2", "role": "dev", "kind": "other"},
        ]
        self.assertEqual(self.fix_ids(evs, headed=()), set())

    def test_header_survives_replan_retry_and_reordered_wave(self):
        evs = [
            KNOWN_FIX_DISPATCH,
            {"ev": "report", "task": "fix-plan-1", "role": "architect", "kind": "fix-plan", "verdict": "DONE"},
            {"ev": "dispatch", "id": "d1", "task": "task-1", "role": "dev", "kind": "other"},
            {"ev": "dispatch", "id": "d2", "task": "task-1", "role": "dev", "kind": "other"},
            {"ev": "dispatch", "id": "d3", "task": "task-2", "role": "dev", "kind": "other"},
        ]
        self.assertEqual(self.fix_ids(evs), {"task-1"})

    def test_header_with_missing_task_file_is_not_a_fix_task(self):
        evs = [KNOWN_FIX_DISPATCH, {"ev": "dispatch", "id": "d1", "task": "task-1", "role": "dev", "kind": "other"}]
        self.assertEqual(self.fix_ids(evs, headed=()), set())

    def test_audit_fix_header_alone_is_not_a_fix_task(self):
        self.write(os.path.join(self.w, "task-1.md"), "Audit-fix: yes\nDone: x\n")
        evs = [KNOWN_FIX_DISPATCH, {"ev": "dispatch", "id": "d1", "task": "task-1", "role": "dev", "kind": "other"}]
        self.assertEqual(triggers.fix_task_ids(evs, [{"id": "task-1"}], self.w), set())

    def test_mixed_log_with_kind_but_no_known_keeps_the_order_reading(self):
        # events carry kind, none carries known: the header on task-1 must not decide; the order reading gives task-2
        evs = [
            {"ev": "dispatch", "id": "d0", "task": "task-1", "role": "dev", EVENT_KIND_KEY: "other"},
            {"ev": "report", "task": "fix-plan-1", "role": "architect", EVENT_KIND_KEY: "fix-plan", "verdict": "DONE"},
            {"ev": "dispatch", "id": "d1", "task": "task-2", "role": "dev", EVENT_KIND_KEY: "other"},
        ]
        self.assertEqual(self.fix_ids(evs), {"task-2"})

    def test_log_without_known_key_keeps_the_order_reading(self):
        evs = [
            {"ev": "dispatch", "id": "d0", "task": "task-1", "role": "dev"},
            {"ev": "report", "task": "fix-plan-1", "role": "architect", "verdict": "DONE"},
            {"ev": "dispatch", "id": "d1", "task": "task-2", "role": "dev"},
        ]
        self.assertEqual(self.fix_ids(evs), {"task-2"})

    def test_retro_numbers_lines_are_passed_through(self):
        self.write(os.path.join(self.w, "retro", "retro-numbers.md"), "text\nRETRO context: agent a hit 150k\nRETRO cost-x: 12 usd\n")
        self.assertEqual(self.go(), [("context", "agent a hit 150k"), ("cost-x", "12 usd")])


if __name__ == "__main__":
    unittest.main()
