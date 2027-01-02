"""pr-ready: the push goes first, the local gates run beside the CI wait, and the PR is marked ready only after green gates. No network, no sleep: the boundaries are fakes."""

import os
import subprocess
import sys
import threading
import unittest
from unittest import mock

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS_DIR)
from pipeline import pr_base, pr_checks, pr_ops, pr_ready

REPO = "/nonexistent/stage-repo"
BR = "stage/x"
CFG: dict[str, object] = {}
GREEN = subprocess.CompletedProcess(["gh", "run", "list", "--commit", "sha-b"], 0, "", "")
RED = subprocess.CompletedProcess(["gh", "run", "list", "--commit", "sha-b"], 1, "job failed", "")
WAIT_S = 2  # bound of the overlap wait: only a serial run reaches it


class ReadyFlowCase(unittest.TestCase):
    def setUp(self):
        self.order = []
        self.calls = []
        self.gates_overlap_ok = None
        self.ci_overlap_ok = None
        self.gates_started = threading.Event()
        self.ci_started = threading.Event()

    def enter(self, patcher):
        started = patcher.start()
        self.addCleanup(patcher.stop)
        return started

    def fake_gates(self, outcome=None):
        """A gates fake: records its order, waits for the CI wait to start (a serial run times out), then returns or raises OUTCOME."""

        def gates(repo, cfg, br, runner=None, log=""):
            self.order.append("gates")
            self.gates_started.set()
            self.gates_overlap_ok = self.ci_started.wait(WAIT_S)
            if outcome is not None:
                raise outcome
            return "gates green"

        return gates

    def fake_checks(self, result):
        """A checks fake: records the CI wait start, waits for the gates to start (a serial run times out), then returns RESULT."""

        def checks(repo, cfg, br, limit=None, clock=None, sha=None):
            self.order.append("checks")
            self.ci_started.set()
            self.ci_overlap_ok = self.gates_started.wait(WAIT_S)
            return result

        return checks

    def open_and_note(self):
        self.order.append("open")
        return "opened"

    def mark_ready(self):
        self.order.append("ready")
        return "marked ready"

    def ready(self, checks=GREEN, gate_outcome=None, findings=""):
        self.enter(mock.patch.object(pr_ready, "gates_gate", side_effect=self.fake_gates(gate_outcome)))
        self.enter(mock.patch.object(pr_ready, "pr_checks", side_effect=self.fake_checks(checks)))
        self.enter(mock.patch.object(pr_ready, "failing", return_value=["ci-job"]))
        self.enter(mock.patch.object(pr_ready, "findings_gate", side_effect=lambda *a: self.calls.append("findings") or findings))
        return pr_ready.ready_text(pr_checks.FindingsRun(REPO, REPO, CFG, "s", BR, False, 1), open_and_note=self.open_and_note, mark_ready=self.mark_ready)


class OverlapAndOrder(ReadyFlowCase):
    def test_gates_and_ci_wait_run_at_once(self):
        text = self.ready()
        self.assertTrue(self.gates_overlap_ok, "the gates must start while the CI wait runs")
        self.assertTrue(self.ci_overlap_ok, "the CI wait must start while the gates run")
        self.assertIn("checks green", text)

    def test_ready_is_marked_after_green_gates(self):
        self.ready()
        self.assertEqual(self.order.index("ready"), len(self.order) - 1)
        self.assertLess(self.order.index("gates"), self.order.index("ready"))

    def test_checks_that_report_nothing_are_read_again_after_ready(self):
        no_checks = subprocess.CompletedProcess(["gh"], 1, "no checks reported", "")
        checks_read = []

        def checks(repo, cfg, br, limit=None, clock=None, sha=None):
            checks_read.append(self.order[:])
            self.ci_started.set()
            return no_checks if len(checks_read) == 1 else GREEN

        self.enter(mock.patch.object(pr_ready, "gates_gate", side_effect=self.fake_gates()))
        self.enter(mock.patch.object(pr_ready, "pr_checks", side_effect=checks))
        self.enter(mock.patch.object(pr_ready, "findings_gate", return_value=""))
        text = pr_ready.ready_text(pr_checks.FindingsRun(REPO, REPO, CFG, "s", BR, False, 1), open_and_note=self.open_and_note, mark_ready=self.mark_ready)
        self.assertEqual(len(checks_read), 2)
        self.assertIn("ready", checks_read[1])
        self.assertIn("checks green", text)


class Outcomes(ReadyFlowCase):
    def test_red_gate_green_ci_blocks_with_gate_text_and_marks_nothing_ready(self):
        with self.assertRaisesRegex(pr_base.BlockedError, "gate red"):
            self.ready(gate_outcome=pr_base.BlockedError("gate red"))
        self.assertNotIn("ready", self.order)

    def test_green_gates_red_ci_blocks_after_marking_ready(self):
        with self.assertRaisesRegex(pr_checks.CiRedError, "CI red on stage/x at sha-b: ci-job"):
            self.ready(checks=RED)
        self.assertEqual(self.order[-1], "ready")
        self.assertEqual(self.calls, ["findings"])

    def test_red_gate_and_red_ci_block_with_both_texts(self):
        with self.assertRaises(pr_base.BlockedError) as caught:
            self.ready(checks=RED, gate_outcome=pr_base.BlockedError("gate red"))
        self.assertIn("CI red on stage/x at sha-b: ci-job", str(caught.exception))
        self.assertIn("gate red", str(caught.exception))
        self.assertNotIn("ready", self.order)
        self.assertEqual(self.calls, ["findings"])

    def test_both_green_is_done_with_findings_note(self):
        text = self.ready(findings="1 new alert")
        self.assertIn("checks green", text)
        self.assertTrue(text.endswith("1 new alert"))


class PrReadyStep(unittest.TestCase):
    """_pr_step: the push runs before the first gate, and the report names the push first."""

    def setUp(self):
        self.order = []

    def enter(self, patcher):
        started = patcher.start()
        self.addCleanup(patcher.stop)
        return started

    def test_push_runs_before_the_first_gate(self):
        self.enter(mock.patch.object(pr_ops, "_no_push_note", return_value=""))
        self.enter(mock.patch.object(pr_ops, "_pushed", side_effect=lambda repo, br: self.order.append("push")))
        self.enter(mock.patch.object(pr_ready, "gates_gate", side_effect=lambda *a, **k: self.order.append("gates") or "gates green"))
        self.enter(mock.patch.object(pr_ops, "_open_and_note", side_effect=lambda *a: self.order.append("open") or "opened"))
        self.enter(mock.patch.object(pr_ops, "_ready", side_effect=lambda *a, **k: self.order.append("ready") or "marked ready"))
        self.enter(mock.patch.object(pr_ready, "pr_checks", return_value=GREEN))
        self.enter(mock.patch.object(pr_ready, "findings_gate", return_value=""))
        text = pr_ops._pr_step("ready", REPO, REPO, CFG, "s", BR)
        self.assertEqual(self.order[0], "push")
        self.assertIn("gates", self.order)
        self.assertTrue(text.startswith(f"pushed {BR}; "))

    def test_no_origin_pushes_nothing(self):
        self.enter(mock.patch.object(pr_ops, "_no_push_note", return_value="no origin: PR step skipped"))
        pushed = self.enter(mock.patch.object(pr_ops, "_pushed"))
        gates = self.enter(mock.patch.object(pr_ready, "gates_gate"))
        self.assertEqual(pr_ops._pr_step("ready", REPO, REPO, CFG, "s", BR), "no origin: PR step skipped")
        pushed.assert_not_called()
        gates.assert_not_called()


if __name__ == "__main__":
    unittest.main()
