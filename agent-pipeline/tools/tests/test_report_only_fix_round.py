"""A stage whose tasks are all `Type: report` gets one fix round after its audits; a code stage keeps its two rounds."""

import argparse
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_phases
from pipeline.audit_shape import Shape

FLAGS = {"effort": None, "why": "", "ui": False}
CFG = {"branch_release": "master", "branch_work": "dev", "docs_dir": "docs", "audit_file": "AUDIT.md"}


def rep(task, v):
    return {"ev": "report", "task": task, "verdict": v}


class ReportOnlyFixRoundTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = t.name
        self.a = argparse.Namespace(dir=self.d, stage="f", branch=None)

    def _task(self, tid, kind):
        path = os.path.join(self.d, ".work", "f", tid + ".md")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"# {tid}\n\nType: {kind}\n")
        return {"id": tid, "wave": 1, "owner_sonnet": False, "review_sonnet": False}

    def _fix_rounds(self, tasks, evs):
        """Run audit_rounds with the audit steps stubbed; return the round number of each fix round it yields."""
        with (
            mock.patch.object(audit_phases, "audit_dir_of", return_value=self.d),
            mock.patch.object(audit_phases, "shape_of", return_value=Shape(False, False)),
            mock.patch.object(audit_phases, "_audit_tool_phases", return_value=iter(())),
            mock.patch.object(audit_phases, "_audit_passes", return_value=iter(())),
            mock.patch.object(audit_phases, "_fix_phases", return_value=iter(())) as fix,
        ):
            list(audit_phases.audit_rounds(self.a, CFG, FLAGS, tasks, evs))
        return [c.args[5] if len(c.args) > 5 else 1 for c in fix.call_args_list]

    def test_report_only_stage_ends_after_round_one(self):
        tasks = [self._task("task-1", "report"), self._task("task-2", "report")]
        evs = [rep("audit-arch", "FIXES"), rep("audit-arch-2", "FIXES")]
        self.assertEqual(self._fix_rounds(tasks, evs), [1])

    def test_code_stage_keeps_second_fix_round(self):
        tasks = [self._task("task-1", "code"), self._task("task-2", "report")]
        evs = [rep("audit-arch", "FIXES"), rep("audit-arch-2", "FIXES")]
        self.assertEqual(self._fix_rounds(tasks, evs), [1, 2])

    def test_report_only_stage_clean_reaudit_has_no_round(self):
        tasks = [self._task("task-1", "report")]
        evs = [rep("audit-arch", "FIXES"), rep("audit-arch-2", "CLEAN")]
        self.assertEqual(self._fix_rounds(tasks, evs), [1])


if __name__ == "__main__":
    unittest.main()
