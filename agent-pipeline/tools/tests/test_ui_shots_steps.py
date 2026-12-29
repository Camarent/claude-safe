"""The screenshot step of a stage that changed UI files: ui-shots runs before the ux-reviewer, the ux-reviewer brief names the
picture folder and the changed UI files, and without `ui_shots_cmd` or a changed UI file the audit steps are as before."""

import argparse
import os
import shlex
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_format, audit_phases
from pipeline.audit_web_phases import UI_SHOTS_FLAG, ui_shots_info
from pipeline.configuration import UI_SHOTS_CMD_KEY, UI_SHOTS_DIR_KEY, UX_SKIP_STEP
from tests.support.tmpdirs import tracked_mkdtemp

UI = {"ui": True, "effort": None, "why": ""}
PLAIN = {"ui": False, "effort": None, "why": ""}
UI_FILE = "src/app.tsx"
CFG = {
    "audit_file": "AUDIT.md",
    "branch_release": "master",
    "branch_work": "dev",
    "docs_dir": "docs",
    "ui_paths": ["*.tsx", "*.css"],
    UI_SHOTS_CMD_KEY: "shot-tool --out {out}",
}
NO_SHOTS_CFG = {k: v for k, v in CFG.items() if k != UI_SHOTS_CMD_KEY}
PASSES = "audit-passes-marker"


class UiShotsStepsTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.a = argparse.Namespace(dir=self.d, stage="f", branch=None)

    def rounds(self, cfg, changed, flags=UI):
        """The batches audit_rounds yields for a stage that changed `changed`; the audit passes are stubbed to one marker batch."""
        with (
            mock.patch.object(audit_phases, "audit_dir_of", return_value=self.d),
            mock.patch.object(audit_phases, "stage_changed_names", return_value=changed),
            mock.patch.object(audit_phases, "_audit_tool_phases", return_value=iter(())),
            mock.patch.object(audit_phases, "_scans_phase", return_value=iter(())),
            mock.patch.object(audit_phases, "_pr_alerts_phase", return_value=iter(())),
            mock.patch.object(audit_phases, "_audit_passes", return_value=iter([[{"id": PASSES}]])) as passes,
        ):
            batches = list(audit_phases.audit_rounds(self.a, cfg, flags, [], []))
        return batches, passes.call_args.args[6]

    def ids(self, batches):
        return [[s["id"] for s in batch] for batch in batches]

    def test_ui_shots_step_runs_before_ux_reviewer_without_ux_block(self):
        batches, first = self.rounds(CFG, [UI_FILE])
        ids = self.ids(batches)
        self.assertIn(["ui-shots"], ids)
        self.assertLess(ids.index(["ui-shots"]), ids.index([PASSES]))
        self.assertIn(("audit-ux", "ux-reviewer"), first)

    def test_ui_shots_step_is_a_script_step_running_the_tool(self):
        batches, _ = self.rounds(CFG, [UI_FILE])
        step = next(s for batch in batches for s in batch if s["id"] == "ui-shots")
        self.assertEqual(step["agent"], "script")
        self.assertIn("ui_shots.py", step["prompt"])
        self.assertIn("--stage f", step["prompt"])
        self.assertIn(f"--repo {shlex.quote(self.d)}", step["prompt"])  # the audit repo is the command's working folder

    def test_no_skip_step_when_ui_shots_runs(self):
        batches, _ = self.rounds(CFG, [UI_FILE])
        self.assertFalse(any(s["id"] == UX_SKIP_STEP for batch in batches for s in batch))

    def test_ux_reviewer_brief_names_folder_and_changed_files(self):
        info = ui_shots_info(self.a, CFG, [UI_FILE, "README.md"], False)
        assert info is not None
        prompt = audit_format.audit_prompt(self.a, CFG, {**UI, UI_SHOTS_FLAG: info}, False, audit_format.PromptSpec("audit-ux", "ux-reviewer", "", "medium"))
        self.assertIn(".work/f/ui-shots", prompt)
        self.assertIn(f"`{UI_FILE}`", prompt)
        self.assertNotIn("README.md", prompt)
        self.assertIn("the changed screens", prompt)
        self.assertNotIn("ux-shots/SUMMARY.md", prompt)

    def test_shared_styling_gives_every_screen(self):
        info = ui_shots_info(self.a, CFG, ["src/theme.css"], False)
        assert info is not None
        self.assertTrue(info["shared"])
        prompt = audit_format.audit_prompt(self.a, CFG, {**UI, UI_SHOTS_FLAG: info}, False, audit_format.PromptSpec("audit-ux", "ux-reviewer", "", "medium"))
        self.assertIn("every screen", prompt)

    def test_ui_shots_dir_setting_names_the_folder(self):
        cfg = {**CFG, UI_SHOTS_DIR_KEY: "docs/shots"}
        info = ui_shots_info(self.a, cfg, [UI_FILE], False)
        assert info is not None
        self.assertEqual(info["folder"], "docs/shots")

    def test_ux_block_also_mentions_ux_shots(self):
        info = ui_shots_info(self.a, CFG, [UI_FILE], True)
        prompt = audit_format.audit_prompt(self.a, CFG, {**UI, UI_SHOTS_FLAG: info}, False, audit_format.PromptSpec("audit-ux", "ux-reviewer", "", "medium"))
        self.assertIn(".work/f/ux-shots/", prompt)

    def test_ux_block_with_flows_keeps_the_flows_file(self):
        cfg = {**CFG, "ux_flows": "flows.json"}
        info = ui_shots_info(self.a, cfg, [UI_FILE], True)
        prompt = audit_format.audit_prompt(self.a, cfg, {**UI, UI_SHOTS_FLAG: info}, False, audit_format.PromptSpec("audit-ux", "ux-reviewer", "", "medium"))
        self.assertIn("`flows.json`", prompt)
        self.assertIn(".work/f/ux-shots/", prompt)
        self.assertIn("`UNVERIFIED: <screen>: <flow to add>`", prompt)

    def fix_round(self, audit_md):
        """The batches _fix_phases yields for a ui stage whose ux-auditor asked for fixes; the step builders are stubbed."""
        with open(os.path.join(self.d, "AUDIT.md"), "w") as f:
            f.write(audit_md)
        info = ui_shots_info(self.a, CFG, [UI_FILE], False)
        with (
            mock.patch.object(audit_phases, "fix_step", return_value={"id": "fix-plan-1"}),
            mock.patch.object(audit_phases, "reaudit_context_steps", return_value=[]),
            mock.patch.object(audit_phases, "_audit_step", return_value={"id": "re-audit"}),
        ):
            batches = list(
                audit_phases._fix_phases(
                    self.a, CFG, audit_phases.AuditRun({**UI, UI_SHOTS_FLAG: info}, False, False), [], self.d, [("audit-ux", "ux-reviewer")]
                )
            )
        return self.ids(batches)

    def test_fix_round_ux_shots_step_needs_ux_block(self):
        ids = self.fix_round("# no ux block here\n")
        self.assertNotIn(["ux-shots-2"], ids)

    def test_fix_round_ux_shots_step_runs_with_ux_block(self):
        ids = self.fix_round("```ux\nflows\n```\n")
        self.assertLess(ids.index(["fix-plan-1"]), ids.index(["ux-shots-2"]))

    def test_re_audit_brief_names_round_folder(self):
        info = ui_shots_info(self.a, CFG, [UI_FILE], True)
        prompt = audit_format.audit_prompt(self.a, CFG, {**UI, UI_SHOTS_FLAG: info}, False, audit_format.PromptSpec("audit-ux", "ux-reviewer", "-2", "medium"))
        self.assertIn(".work/f/ux-shots-2/", prompt)
        self.assertNotIn(".work/f/ux-shots/", prompt)

    def test_fix_round_runs_ui_shots_into_round_folder(self):
        with open(os.path.join(self.d, "AUDIT.md"), "w") as f:
            f.write("# no ux block here\n")
        info = ui_shots_info(self.a, CFG, [UI_FILE], False)
        with (
            mock.patch.object(audit_phases, "fix_step", return_value={"id": "fix-plan-1"}),
            mock.patch.object(audit_phases, "reaudit_context_steps", return_value=[]),
            mock.patch.object(audit_phases, "_audit_step", return_value={"id": "re-audit"}),
        ):
            batches = list(
                audit_phases._fix_phases(
                    self.a, CFG, audit_phases.AuditRun({**UI, UI_SHOTS_FLAG: info}, False, False), [], self.d, [("audit-ux", "ux-reviewer")]
                )
            )
        step = next(s for batch in batches for s in batch if s["id"] == "ui-shots-2")
        self.assertEqual(step["agent"], "script")
        self.assertIn("--out .work/f/ui-shots-2", step["prompt"])
        self.assertLess(self.ids(batches).index(["fix-plan-1"]), self.ids(batches).index(["ui-shots-2"]))

    def test_re_audit_brief_names_ui_shots_round_folder(self):
        info = ui_shots_info(self.a, CFG, [UI_FILE], False)
        prompt = audit_format.audit_prompt(self.a, CFG, {**UI, UI_SHOTS_FLAG: info}, False, audit_format.PromptSpec("audit-ux", "ux-reviewer", "-2", "medium"))
        self.assertIn(".work/f/ui-shots-2", prompt)
        self.assertNotIn("`.work/f/ui-shots`", prompt)

    def test_round_folder_follows_ui_shots_dir_in_step_and_brief(self):
        cfg = {**CFG, UI_SHOTS_DIR_KEY: "docs/shots/"}
        info = ui_shots_info(self.a, cfg, [UI_FILE], False)
        with open(os.path.join(self.d, "AUDIT.md"), "w") as f:
            f.write("# no ux block here\n")
        with (
            mock.patch.object(audit_phases, "fix_step", return_value={"id": "fix-plan-1"}),
            mock.patch.object(audit_phases, "reaudit_context_steps", return_value=[]),
            mock.patch.object(audit_phases, "_audit_step", return_value={"id": "re-audit"}),
        ):
            batches = list(
                audit_phases._fix_phases(
                    self.a, cfg, audit_phases.AuditRun({**UI, UI_SHOTS_FLAG: info}, False, False), [], self.d, [("audit-ux", "ux-reviewer")]
                )
            )
        step = next(s for batch in batches for s in batch if s["id"] == "ui-shots-2")
        prompt = audit_format.audit_prompt(self.a, cfg, {**UI, UI_SHOTS_FLAG: info}, False, audit_format.PromptSpec("audit-ux", "ux-reviewer", "-2", "medium"))
        self.assertIn("--out docs/shots-2", step["prompt"])
        self.assertIn("`docs/shots-2`", prompt)

    def test_no_ux_block_and_ui_shots_runs_ux_reviewer_no_skip(self):
        batches, first = self.rounds(CFG, [UI_FILE], flags=UI)
        self.assertIn(("audit-ux", "ux-reviewer"), first)
        self.assertFalse(any(s["id"] == UX_SKIP_STEP for batch in batches for s in batch))

    def test_without_ui_shots_cmd_steps_as_before(self):
        batches, first = self.rounds(NO_SHOTS_CFG, [UI_FILE])
        ids = self.ids(batches)
        self.assertNotIn(["ui-shots"], ids)
        self.assertIn([UX_SKIP_STEP], ids)
        self.assertNotIn(("audit-ux", "ux-reviewer"), first)
        self.assertIsNone(ui_shots_info(self.a, NO_SHOTS_CFG, [UI_FILE], False))

    def test_no_ui_file_changed_steps_as_before(self):
        batches, first = self.rounds(CFG, ["README.md"], flags=UI)
        ids = self.ids(batches)
        self.assertNotIn(["ui-shots"], ids)
        self.assertIn([UX_SKIP_STEP], ids)
        self.assertNotIn(("audit-ux", "ux-reviewer"), first)

    def test_non_ui_stage_with_shots_cmd_runs_no_shots(self):
        batches, _ = self.rounds(CFG, ["README.md"], flags=PLAIN)
        self.assertNotIn(["ui-shots"], self.ids(batches))
        self.assertIsNone(ui_shots_info(self.a, CFG, ["README.md"], False))


if __name__ == "__main__":
    unittest.main()
