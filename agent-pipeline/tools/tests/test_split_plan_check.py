"""plan_check split into feature, publish and notes groups: every name stays importable from pipeline.plan_check, the moved names are the same objects, and the touched modules stay small."""

import ast
import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PKG = os.path.join(TOOLS, "pipeline")
sys.path.insert(0, TOOLS)
from pipeline import plan_check, plan_check_feature, plan_check_notes, plan_check_publish, plan_check_stage
from tests.support.tmpdirs import tracked_mkdtemp

NEW_MODULES = ("plan_check_feature", "plan_check_publish", "plan_check_notes", "plan_check_stage")

FEATURE_NAMES = [
    "check_feature",
    "_done_when_files",
    "_done_when_commands",
    "_gate_command_problems",
    "_bump_phase_problems",
    "_done_when_shape_problems",
    "_phase_link_problems",
    "_phase_problems",
    "_plan_head_problems",
    "phase_size_problems",
    "ci_drift_warnings",
    "GATE_RE",
    "MIN_PHASE",
    "MAX_COMBINED",
    "BUMP_PHASE",
    "request_problems",
    "is_shell",
]
PUBLISH_NAMES = [
    "PUBLISH_PROBLEM_PREFIX",
    "PUBLISH_RECIPE_PREFIX",
    "_publish_scope",
    "_feature_paths",
    "publish_problems",
    "publish_recipe_problems",
    "publish_urls",
    "publish_problems_in",
    "UX_FLOWS_WARN_PREFIX",
    "ux_flows_findings",
    "_uncovered_ui_warning",
    "ui_e2e_problems",
    "ui_flag_problems",
    "registry_problems",
    "shared_warnings",
    "_overlap_problems",
    "_listings",
    "_stage_produced",
    "feature_root",
    "tasks_files",
]
NOTES_NAMES = [
    "_carried_problems",
    "_carried_ok",
    "_backlog_notes_problems",
    "_notes_naming_paths",
    "_limit_problems",
    "limit_problem",
]
STAGE_NAMES = [
    "_preflight_denied",
    "_task_file_problems",
    "check_stage",
]
KEPT_NAMES = ["errors_of"]
MOVED_BY_MODULE = {
    plan_check_feature: FEATURE_NAMES,
    plan_check_publish: PUBLISH_NAMES,
    plan_check_notes: NOTES_NAMES,
    plan_check_stage: STAGE_NAMES,
}


def _module_source(name):
    with open(os.path.join(PKG, name + ".py"), encoding="utf-8") as fh:
        return fh.read()


class ReExportTest(unittest.TestCase):
    def test_every_moved_and_kept_name_importable_from_plan_check(self):
        for name in FEATURE_NAMES + PUBLISH_NAMES + NOTES_NAMES + STAGE_NAMES + KEPT_NAMES:
            with self.subTest(name=name):
                self.assertTrue(hasattr(plan_check, name), f"pipeline.plan_check lost {name}")

    def test_moved_names_are_the_same_objects_in_their_group(self):
        for module, names in MOVED_BY_MODULE.items():
            for name in names:
                with self.subTest(module=module.__name__, name=name):
                    self.assertIs(getattr(plan_check, name), getattr(module, name))

    def test_new_modules_do_not_import_plan_check(self):
        for name in NEW_MODULES:
            tree = ast.parse(_module_source(name))
            imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
            with self.subTest(module=name):
                self.assertNotIn("plan_check", imported)
                self.assertNotIn("pipeline.plan_check", imported)

    def test_touched_modules_stay_under_500_lines(self):
        for name in ("plan_check", *NEW_MODULES):
            with self.subTest(module=name):
                self.assertLess(len(_module_source(name).splitlines()), 500)


class PinnedBehaviourTest(unittest.TestCase):
    def test_phase_size_one_phase_is_an_error_and_small_phase_needs_gate(self):
        probs = plan_check.phase_size_problems([{"dir": "p1", "tasks": 3, "goal": "build it"}])
        self.assertEqual(
            probs,
            [
                "Plan.md has one phase: this should be a stage, use stage-init",
                "p1: estimate 3 tasks (< 10) and the goal has no valid `gate: <reason>` line (uncertainty gate | owner step or real-data run | separate repo | 30-task cap)",
            ],
        )

    def test_phase_size_gated_phase_has_no_problem(self):
        phases = [
            {"dir": "p1", "tasks": 3, "goal": "gate: uncertainty gate on the parser"},
            {"dir": "p2", "tasks": 4, "goal": "gate: separate repo"},
        ]
        self.assertEqual(plan_check.phase_size_problems(phases), [])

    def test_phase_size_adjacent_ungated_phases_under_max_combine(self):
        phases = [
            {"dir": "p1", "tasks": 12, "goal": "a"},
            {"dir": "p2", "tasks": 13, "goal": "b"},
        ]
        probs = plan_check.phase_size_problems(phases)
        self.assertEqual(
            probs,
            ["combine: p1 and p2 have no gate and 25 estimated tasks together (<= 25): make them one phase"],
        )

    def test_is_shell_accepts_a_command_and_rejects_a_sentence(self):
        self.assertTrue(plan_check.is_shell("echo hi"))
        self.assertFalse(plan_check.is_shell("echo ("))

    def test_publish_urls_collects_every_url_on_publish_lines(self):
        text = "intro\nPUBLISH: https://a.example/x, https://b.example/y\nno url here\n"
        self.assertEqual(plan_check.publish_urls(text), {"https://a.example/x", "https://b.example/y"})

    def test_publish_urls_empty_without_publish_line(self):
        self.assertEqual(plan_check.publish_urls("https://a.example/x"), set())

    def test_limit_problem_names_count_and_max_tasks_only_above_the_limit(self):
        root = tracked_mkdtemp()
        with open(os.path.join(root, "pipeline.json"), "w", encoding="utf-8") as fh:
            fh.write('{"max_tasks": 2}')
        stage = os.path.join(root, ".work", "S")
        self.assertEqual(plan_check.limit_problem(stage, 2), "")
        self.assertEqual(
            plan_check.limit_problem(stage, 3),
            "3 tasks not yet started in one stage, the limit is 2 (max_tasks): merge tasks, or split the work into phases (Plan.md) or two stages; a stage outside phases/ may plan at most 20 tasks not yet started (phase_size); a phase may plan at most 2 (max_tasks)",
        )

    def test_errors_of_keeps_unknown_kind_and_drops_warning_kinds(self):
        probs = ["combine: p1 and p2 have no gate", "size: p1 is big", "bogus-kind: x"]
        self.assertEqual(plan_check.errors_of(probs), ["bogus-kind: x"])


if __name__ == "__main__":
    unittest.main()
