"""sec-auditor starts on Sonnet; its ESCALATE reruns it once on Opus with the larger turn cap."""

import argparse
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_phases
from pipeline.audit_shape import Shape
from pipeline.configuration import AUDIT_ESCALATE_SUFFIX, AUDITOR_ESCALATE_MAX_TURNS, AUDITOR_MAX_TURNS, project
from pipeline.ctx import Ctx
from pipeline.run import Run
from pipeline.turn_caps import cap_of
from pipeline.verdicts import verdict

FLAGS = {"effort": None, "why": "", "ui": False}


def rep(task, v):
    return {"ev": "report", "task": task, "verdict": v}


class EscalateTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name
        self.a = argparse.Namespace(dir=self.d, stage="f", branch=None)

    def test_first_pass_models(self):
        self.assertEqual(audit_phases._audit_effort_model(FLAGS, "sec-auditor", "", False)[1], "sonnet")
        self.assertEqual(audit_phases._audit_effort_model(dict(FLAGS, effort="high"), "sec-auditor", "", False)[1], "opus")

    def test_verdict_escalate_only_for_escalating_auditors(self):
        self.assertEqual(verdict("sec-auditor", "VERDICT: ESCALATE\nUNKNOWN: x")[0], "ESCALATE")
        self.assertEqual(verdict("ux-reviewer", "VERDICT: ESCALATE")[0], "BLOCKED")

    def test_audit_verdict_prefers_the_opus_rerun(self):
        evs = [rep("audit-sec", "ESCALATE"), rep("audit-sec" + AUDIT_ESCALATE_SUFFIX, "FIXES")]
        self.assertEqual(audit_phases.audit_verdict(evs, "audit-sec"), "FIXES")
        self.assertEqual(audit_phases.audit_verdict(evs[:1], "audit-sec"), "ESCALATE")

    def test_skipped_audit_with_fixes_yields_no_fix_round(self):
        skip = {"ev": "skip", "task": "audit-arch"}
        evs = [rep("audit-arch", "FIXES"), skip]
        self.assertIsNone(audit_phases.audit_verdict(evs, "audit-arch"))
        self.assertEqual(audit_phases.audit_verdict([rep("audit-arch", "FIXES")], "audit-arch"), "FIXES")

    def _fix_call_bad(self, evs):
        """Run audit_rounds with the audit steps stubbed; return the `bad` list given to _fix_phases (None if not called)."""
        tasks = [{"id": "task-1", "wave": 1, "owner_sonnet": False, "review_sonnet": False}]
        cfg = {"branch_release": "master", "branch_work": "dev", "docs_dir": "docs", "audit_file": "AUDIT.md"}
        with (
            mock.patch.object(audit_phases, "audit_dir_of", return_value=self.d),
            mock.patch.object(audit_phases, "shape_of", return_value=Shape(False, False)),
            mock.patch.object(audit_phases, "_audit_tool_phases", return_value=iter(())),
            mock.patch.object(audit_phases, "_audit_passes", return_value=iter(())),
            mock.patch.object(audit_phases, "_fix_phases", return_value=iter(())) as fix,
        ):
            list(audit_phases.audit_rounds(self.a, cfg, FLAGS, tasks, evs))
        return fix.call_args.args[4] if fix.called else None

    def test_skipped_audit_with_fixes_starts_no_fix_round(self):
        fixes = rep("audit-arch", "FIXES")
        self.assertEqual(self._fix_call_bad([fixes]), [("audit-arch", "arch-auditor")])
        self.assertIsNone(self._fix_call_bad([fixes, {"ev": "skip", "task": "audit-arch"}]))

    def test_rerun_step_is_opus_once(self):
        kinds = [("audit-sec", "sec-auditor")]
        args = (self.a, project(self.d), FLAGS, False, False)
        steps = audit_phases._escalated_steps(*args, [rep("audit-sec", "ESCALATE")], kinds)
        self.assertEqual([(s["id"], s["model"]) for s in steps], [("audit-sec-opus", "opus")])
        self.assertEqual(audit_phases._escalated_steps(*args, [rep("audit-sec", "CLEAN")], kinds), [])

    def test_turn_cap_of_the_rerun(self):
        a = Ctx(Run(dir=self.d, stage="s"))
        self.assertEqual(cap_of(a, "sec-auditor", "audit-sec-opus").turns, AUDITOR_ESCALATE_MAX_TURNS)
        self.assertEqual(cap_of(a, "sec-auditor", "audit-sec").turns, AUDITOR_MAX_TURNS)
        with open(os.path.join(self.d, "pipeline.local.json"), "w", encoding="utf-8") as f:
            json.dump({"auditor_escalate_max_turns": 70}, f)
        self.assertEqual(cap_of(a, "sec-auditor", "audit-sec-opus").turns, 70)


if __name__ == "__main__":
    unittest.main()
