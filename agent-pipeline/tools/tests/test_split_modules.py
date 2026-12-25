"""One shared check for the split modules named by the test_split_* line-limit and importable tests: every listed module imports
from its package and stays under LINE_LIMIT lines. The table lists the modules those tests checked, relative to the tools dir."""

import importlib
import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

LINE_LIMIT = 500

# split modules, relative to agent-pipeline/tools (one entry per file a test_split_* module checks against the line limit)
SPLIT_MODULES = [
    "localmodel/agent_files.py",
    "localmodel/agent_files_rules.py",
    "pipeline/audit_phases.py",
    "pipeline/audit_sec.py",
    "pipeline/audit_web_phases.py",
    "pipeline/briefs.py",
    "pipeline/briefs_leads.py",
    "pipeline/briefs_notes.py",
    "pipeline/claude.py",
    "pipeline/claude_proc.py",
    "pipeline/cli_orch.py",
    "pipeline/cli_orch_cmds.py",
    "pipeline/cli_plan.py",
    "pipeline/cli_plan_batch.py",
    "pipeline/cli_wave.py",
    "pipeline/cli_wave_ask.py",
    "pipeline/cli_wave_dry.py",
    "pipeline/cli_wave_lock.py",
    "pipeline/cli_wave_status.py",
    "localmodel/localdev.py",
    "localmodel/localdev_prompt.py",
    "localmodel/localdev_pack.py",
    "pipeline/phases.py",
    "pipeline/phases_publish.py",
    "pipeline/phases_test.py",
    "pipeline/plan_check.py",
    "pipeline/plan_check_feature.py",
    "pipeline/plan_check_notes.py",
    "pipeline/plan_check_publish.py",
    "pipeline/plan_check_stage.py",
    "pipeline/plan_check_task.py",
    "pipeline/plan_check_task_rules.py",
    "localmodel/plan_context.py",
    "localmodel/plan_context_parts.py",
    "pipeline/plan_files.py",
    "pipeline/plan_marks.py",
    "pipeline/plan_phases.py",
    "pipeline/plan_rules.py",
    "pipeline/plan_rules_done.py",
    "pipeline/plan_rules_gates.py",
    "pipeline/pr_ops.py",
    "pipeline/pr_checks.py",
    "pipeline/pr_land.py",
    "pipeline/graph.py",
    "pipeline/graph_retro.py",
    "qrun.py",
    "qrun_parts.py",
    "pipeline/worktree.py",
    "pipeline/worktree_refresh.py",
    "pipeline/worktree_setup.py",
    "pipeline/worktree_merge.py",
    "pipeline/worktree_marks.py",
    "pipeline/vibe_confine.py",
    "pipeline/vibe_confine_rules.py",
    "pipeline/steps.py",
    "pipeline/steps_dispatch.py",
    "pipeline/steps_docfix.py",
    "pipeline/steps_env.py",
    "pipeline/steps_fields.py",
    "pipeline/steps_finaltest.py",
    "pipeline/steps_gate.py",
    "pipeline/steps_history.py",
    "pipeline/steps_phase.py",
    "pipeline/steps_research.py",
    "pipeline/steps_review.py",
    "pipeline/steps_verify.py",
    "search/ask_code.py",
    "search/ask_index.py",
    "retro/retro_numbers.py",
    "retro/retro_waves.py",
    "retro/retro_gate_lines.py",
    "retro/decision_replay.py",
    "retro/replay_old.py",
    "cmd_guard.py",
    "cmd_guard_rules.py",
    "review_guard.py",
    "review_guard_rules.py",
]


def _module_name(rel: str) -> str:
    return rel[: -len(".py")].replace("/", ".")


class SplitModulesTest(unittest.TestCase):
    def test_split_modules_import_and_stay_under_limit(self) -> None:
        for rel in SPLIT_MODULES:
            with self.subTest(module=rel):
                importlib.import_module(_module_name(rel))
                with open(os.path.join(TOOLS, rel), encoding="utf-8") as fh:
                    lines = fh.read().count("\n")
                self.assertLess(lines, LINE_LIMIT, f"{rel} has {lines} lines, limit is {LINE_LIMIT}")
