"""Pinned behaviour of plan_check after the split: phase sizing, shell check, publish URLs, task limit and error kinds, through the plan_check names."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_check_feature, plan_check_notes
from pipeline.configuration.publish import publish_words
from tests.support.tmpdirs import tracked_mkdtemp


class PinnedBehaviourTest(unittest.TestCase):
    def test_phase_size_advises_on_one_phase_and_on_a_small_phase_with_no_gate(self):
        probs = plan_check_feature.phase_size_problems([{"dir": "p1", "tasks": 3, "goal": "build it"}])
        self.assertEqual(
            probs,
            [
                "phase-shape: Plan.md has one phase: this should be a stage, use stage-init",
                "phase-shape: p1: estimate 3 tasks (< 10) and the goal has no valid `gate: <reason>` line (uncertainty gate | owner step or real-data run | separate repo | 30-task cap)",
            ],
        )
        self.assertEqual(plan_check.errors_of(probs), [])

    def test_phase_size_gated_phase_has_no_problem(self):
        phases = [
            {"dir": "p1", "tasks": 3, "goal": "gate: uncertainty gate on the parser"},
            {"dir": "p2", "tasks": 4, "goal": "gate: separate repo"},
        ]
        self.assertEqual(plan_check_feature.phase_size_problems(phases), [])

    def test_phase_size_adjacent_ungated_phases_under_max_combine(self):
        phases = [
            {"dir": "p1", "tasks": 12, "goal": "a"},
            {"dir": "p2", "tasks": 13, "goal": "b"},
        ]
        probs = plan_check_feature.phase_size_problems(phases)
        self.assertEqual(
            probs,
            ["combine: p1 and p2 have no gate and 25 estimated tasks together (<= 25): make them one phase"],
        )

    def test_is_shell_accepts_a_command_and_rejects_a_sentence(self):
        self.assertTrue(plan_check_feature.is_shell("echo hi"))
        self.assertFalse(plan_check_feature.is_shell("echo ("))

    def test_publish_words_collects_every_name_and_url_on_publish_lines(self):
        text = "intro\nPUBLISH: site, https://b.example/y\nhttps://a.example/x\n"
        self.assertEqual(publish_words(text), {"site", "https://b.example/y"})

    def test_limit_problem_names_count_and_max_tasks_only_above_the_limit(self):
        root = tracked_mkdtemp()
        with open(os.path.join(root, "pipeline.local.json"), "w", encoding="utf-8") as fh:
            fh.write('{"max_tasks": 2}')
        stage = os.path.join(root, ".work", "S")
        self.assertEqual(plan_check_notes.limit_problem(stage, 2), "")
        self.assertEqual(
            plan_check_notes.limit_problem(stage, 3),
            "task-limit: 3 tasks not yet started in one stage, the limit is 2 (max_tasks); a stage outside phases/ may plan at most 20 tasks not yet started (phase_size); a phase may plan at most 2 (max_tasks). A finished plan is kept: nothing to change for the number alone",
        )

    def test_errors_of_keeps_unknown_kind_and_drops_warning_kinds(self):
        probs = ["combine: p1 and p2 have no gate", "size: p1 is big", "bogus-kind: x"]
        self.assertEqual(plan_check.errors_of(probs), ["bogus-kind: x"])


if __name__ == "__main__":
    unittest.main()
