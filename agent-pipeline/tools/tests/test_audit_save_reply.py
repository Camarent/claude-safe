"""An auditor report is kept as audits/<report>.md; re-audit rebuilds its context."""

import os
import sys
import tempfile
import unittest
import unittest.mock
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from pipeline import audit_phases
from pipeline.audit_intake import keep_audit_report
from pipeline.audit_phases import audit_report_name, reaudit_context_steps
from pipeline.configuration import BLOCKED, CLEAN, FIXES


class KeepReport(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.w = td.name

    def path(self, name):
        return os.path.join(self.w, "audits", name)

    def test_names(self):
        self.assertEqual(audit_report_name("audit-sec"), "audit-sec.md")
        self.assertEqual(audit_report_name("audit-arch-2"), "audit-arch-2.md")
        self.assertEqual(audit_report_name("audit-arch-opus"), "audit-arch.md")
        self.assertIsNone(audit_report_name("final-test"))
        self.assertIsNone(audit_report_name(None))

    def keep(self, task, verdict, body, role="sec-auditor"):
        keep_audit_report(self.w, {"task": task, "role": role}, verdict, body)

    def kept(self, name="audit-sec.md"):
        with open(self.path(name), encoding="utf-8") as f:
            return f.read()

    def test_a_missing_file_gets_the_report(self):
        self.keep("audit-sec", CLEAN, "report")
        self.assertEqual(self.kept(), "report")

    def test_a_later_run_of_the_step_replaces_the_report(self):
        self.keep("audit-sec", FIXES, "first")
        self.keep("audit-sec-opus", CLEAN, "second")
        self.assertEqual(self.kept(), "second")

    def test_a_blocked_run_only_fills_a_missing_file(self):
        self.keep("audit-sec", BLOCKED, "cut")
        self.assertEqual(self.kept(), "cut")
        self.keep("audit-sec", FIXES, "whole")
        self.keep("audit-sec", BLOCKED, "cut again")
        self.assertEqual(self.kept(), "whole")

    def test_a_blank_report_and_other_roles_leave_no_file(self):
        self.keep("audit-sec", CLEAN, " ")
        self.keep("dev-1", CLEAN, "x")
        self.keep("audit-sec", CLEAN, "x", role="dev")
        self.assertFalse(os.path.exists(self.path("audit-sec.md")))


class ReauditContext(unittest.TestCase):
    def test_steps(self):
        a = SimpleNamespace(stage="S", dir="/p", feature=None)
        cfg = {"branch_release": "master", "repo": ""}
        with unittest.mock.patch.object(audit_phases, "audit_base", return_value="B"):
            sts = reaudit_context_steps(a, cfg, "/p", True, "-2")
            only = reaudit_context_steps(a, cfg, "/p", False, "-2")
        self.assertEqual([s["id"] for s in sts], ["audit-context-2", "plan-vs-changes-2"])
        self.assertEqual([s["id"] for s in only], ["plan-vs-changes-2"])
        self.assertIn("--out .work/S/audits/audit-context.md", sts[0]["prompt"])


if __name__ == "__main__":
    unittest.main()
