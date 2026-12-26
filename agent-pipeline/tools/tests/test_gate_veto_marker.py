"""steps_gate._gate_veto marker: the judge report written by the REAL writer (escalation_gate.run) with the local model down carries LOCAL_MODEL_DOWN_MARKER, and _gate_veto then calls the Haiku fake. Mutation: change the marker text in the writer only and the test fails."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import escalation_gate, plan_context, plan_context_parts
from pipeline import phase_context, stage_recall, steps_gate
from pipeline.configuration import LOCAL_MODEL_DOWN_MARKER


def _down(_prompt):
    raise OSError("local model down")


class GateVetoMarkerTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        Path(self.d, ".work", "s").mkdir(parents=True)
        Path(self.d, ".work", "s", "task-1.md").write_text("Goal: demo\n", encoding="utf-8")
        self.fail_file = os.path.join(self.d, "f.md")
        Path(self.fail_file).write_text("VERDICT: FAIL\ntests red\n", encoding="utf-8")

    def _real_report(self):
        """The judge report as the real writer emits it with the local model down: run()'s verdict and text, main()'s print format."""
        with contextlib.redirect_stderr(io.StringIO()):
            v, text = escalation_gate.run("s", "task-1", self.d, self.fail_file, llm=_down)
        rep = Path(self.d, "gate-report.md")
        rep.write_text(f"VERDICT: {v}\n{text}\n", encoding="utf-8")
        return rep, text

    def test_writer_and_plan_context_share_the_marker(self):
        """escalation_gate.run and localmodel/plan_context.py use the same LOCAL_MODEL_DOWN_MARKER."""
        _rep, text = self._real_report()
        self.assertIn(LOCAL_MODEL_DOWN_MARKER, text)
        self.assertIn(f"({LOCAL_MODEL_DOWN_MARKER}", plan_context.DEGRADED_MARKERS[0])

    def test_gate_veto_calls_haiku_on_the_real_model_down_report(self):
        """_gate_veto reads the real writer's model-down report, sees the marker and calls the Haiku fake once."""
        rep, _text = self._real_report()
        calls: list[str] = []

        def fake_haiku(prompt):
            calls.append(prompt)
            return "haiku veto reason"

        a = SimpleNamespace(stage="s", dir=self.d, session=None)
        r = steps_gate._gate_veto(a, {"id": "task-1"}, {"file": self.fail_file}, {"file": str(rep)}, haiku=fake_haiku)
        self.assertEqual(len(calls), 1)
        self.assertIn(LOCAL_MODEL_DOWN_MARKER, calls[0])  # the fake saw the real writer's model-down report
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("haiku veto reason", r["message"])

    def test_gate_veto_without_marker_does_not_call_haiku(self):
        """A gate report without the marker: no Haiku call (the veto reason stays the judge's line)."""
        rep = Path(self.d, "gate-report.md")
        rep.write_text("VERDICT: FAIL\njudge FAIL: brief broken\n", encoding="utf-8")
        calls: list[str] = []
        a = SimpleNamespace(stage="s", dir=self.d, session=None)
        r = steps_gate._gate_veto(a, {"id": "task-1"}, {"file": self.fail_file}, {"file": str(rep)}, haiku=lambda p: calls.append(p) or "haiku veto reason")
        self.assertEqual(calls, [])
        self.assertIn("brief broken", r["message"])

    def _model_down_digest(self):
        """The file-digest lines as plan_context._model_digest writes them when model_files raises OSError (the local model is down)."""
        with mock.patch.object(plan_context_parts, "model_files", side_effect=OSError("local model down")):
            return plan_context._model_digest(self.d, [self.d], "goal\npath", {})

    def test_phase_digest_falls_back_on_the_real_model_down_digest(self):
        """localmodel plan_context._phase_digest sees the real model-down digest line from the section digest and calls the Haiku fallback once; the fill starts with HAIKU_FILL_LINE. (pipeline phase_context takes no fallback any more.)"""
        calls: list[str] = []

        def fallback(text):
            calls.append(text)
            return "haiku file digest"

        with (
            mock.patch.object(plan_context, "strata_up", return_value=True),
            mock.patch.object(plan_context, "pick_roots", return_value=[self.d]),
            mock.patch.object(plan_context_parts, "model_files", side_effect=OSError("local model down")),
        ):
            lines = plan_context._phase_digest(self.d, "goal\npath", {"mode": "section"}, fallback=fallback)
        self.assertEqual(len(calls), 1)
        self.assertEqual(lines, [phase_context.HAIKU_FILL_LINE, "haiku file digest"])

    def test_stage_context_reader_falls_back_on_the_real_model_down_digest(self):
        """pipeline.stage_recall.stage_context sees the model-down line in a plan-context file and calls the Haiku fallback once."""
        down = self._model_down_digest()
        cf = Path(self.d, "plan-context.md")
        cf.write_text("\n".join(down) + "\n", encoding="utf-8")
        calls: list[str] = []

        def fallback(text):
            calls.append(text)
            return "haiku recall"

        with (
            mock.patch.object(stage_recall, "changed_files", return_value=[]),
            mock.patch.object(stage_recall, "_stage_tasks", return_value=[]),
            mock.patch.object(stage_recall, "find_context_files", return_value=[str(cf)]),
            mock.patch.object(stage_recall, "_recall_lines", return_value=[]),
        ):
            text = stage_recall.stage_context(self.d, self.d, "base", "head", {}, fallback=fallback)
        self.assertEqual(len(calls), 1)
        self.assertIn("haiku recall", text)


if __name__ == "__main__":
    unittest.main()
