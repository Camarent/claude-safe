"""audit-sec gets the open alerts of the changed files: a best-effort pr-alerts script step before the audits, only when the stage has a PR."""

import argparse
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_format, audit_phases, audit_scan_phases
from pipeline.audit_shape import Shape
from pipeline.configuration import ENV_NO_LEADS


def _ids(rounds):
    return [s["id"] for b in rounds for s in b]


class PrAlertsStepTest(unittest.TestCase):
    def setUp(self):
        self.a = argparse.Namespace(dir="/x", stage="s")

    def test_step_when_pr_active(self):
        with mock.patch.object(audit_scan_phases.pr_mode, "pr_active", return_value=True):
            rounds = list(audit_scan_phases.pr_alerts_phase(self.a))
        self.assertEqual(_ids(rounds), ["pr-alerts"])
        cmd = rounds[0][0]["prompt"]
        self.assertIn("pr_findings_audit.py", cmd)
        self.assertIn(".work/s/audits/pr-alerts.md", cmd)

    def test_no_step_without_pr(self):
        with mock.patch.object(audit_scan_phases.pr_mode, "pr_active", return_value=False):
            self.assertEqual(list(audit_scan_phases.pr_alerts_phase(self.a)), [])


class AuditOrderTest(unittest.TestCase):
    def rounds(self, pr):
        a = argparse.Namespace(dir="/x", stage="s")
        tasks = [{"id": "task-1", "wave": 1, "owner_sonnet": False, "review_sonnet": False}]

        def passes(*_args, **_kwargs):
            yield [{"id": "audit-sec"}]

        with (
            tempfile.TemporaryDirectory() as d,
            mock.patch.object(audit_phases, "audit_dir_of", return_value=d),
            mock.patch.object(audit_phases, "read_text", return_value=""),
            mock.patch.object(audit_phases, "shape_of", return_value=Shape(False, True)),
            mock.patch.object(audit_phases, "_audit_tool_phases", return_value=iter([])),
            mock.patch.object(audit_phases, "scans_phase", return_value=iter([])),
            mock.patch.object(audit_phases, "_audit_passes", side_effect=passes),
            mock.patch.object(audit_scan_phases.pr_mode, "pr_active", return_value=pr),
        ):
            return _ids(audit_phases.audit_rounds(a, {"audit_file": "AUDIT.md"}, {"ui": False, "effort": "low"}, tasks, []))

    def test_pr_alerts_before_audit_sec(self):
        ids = self.rounds(True)
        self.assertEqual(ids, ["pr-alerts", "audit-sec"])

    def test_no_pr_alerts_without_pr(self):
        self.assertEqual(self.rounds(False), ["audit-sec"])


class SecBriefTest(unittest.TestCase):
    def prompt(self, ag):
        a = argparse.Namespace(dir="/x", stage="s")
        return audit_format.audit_prompt(a, {}, {"why": "", "ui": False}, False, audit_format.PromptSpec("audit-sec", ag, "", "low"))

    def test_no_code_search_runs_for_an_audit_brief(self):
        with mock.patch.dict(os.environ), mock.patch("pipeline.code_pack.lp", return_value="a.py:1-2\n") as search:
            os.environ.pop(ENV_NO_LEADS, None)
            self.assertNotIn("a.py:1-2", self.prompt("sec-auditor"))
        search.assert_not_called()

    def test_sec_brief_names_alert_file(self):
        self.assertIn(".work/s/audits/pr-alerts.md", self.prompt("sec-auditor"))

    def test_arch_brief_names_alert_file(self):
        self.assertIn(".work/s/audits/pr-alerts.md", self.prompt("arch-auditor"))

    def test_other_brief_does_not(self):
        self.assertNotIn("pr-alerts.md", self.prompt("ux-reviewer"))


if __name__ == "__main__":
    unittest.main()
