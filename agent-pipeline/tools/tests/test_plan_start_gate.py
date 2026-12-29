"""cs-wave run refuses to start a stage whose plan check fails a start-blocking kind (the `e2e:` error of a `flags: ui` stage). The gate runs in the real cli_wave entry, before any guard, dispatch or session; other kinds and audit fix tasks do not block."""

import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, cli_wave, driver, plan_start_gate, pr_ops
from pipeline.configuration import E2E_PREFIX, EXIT_BLOCKED, ORCH_LOG, START_DONE_WORDING
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp

E2E_DONE = "Done: an end-to-end flow runs in a browser against the running server and passes"
DECOY_DONE = "Done: the mock and unit tests pass"


class PlanStartGateTest(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        smoke = mock.patch.object(cli_wave, "GATE_SMOKE_MODULES", ())  # no real gate-env (uv) import in these wave-flow tests
        smoke.start()
        self.addCleanup(smoke.stop)
        unmerged = mock.patch.object(pr_ops, "stage_pr_merged", return_value=False)  # the real read runs gh
        unmerged.start()
        self.addCleanup(unmerged.stop)
        self.d = tracked_mkdtemp()
        self.w = f"{self.d}/.work/s"
        os.makedirs(self.w)
        self.orch_calls = []
        orch, orch_inproc, run_claude = driver.orch, driver.orch_inproc, claude.run_claude
        self.addCleanup(self._restore, orch, orch_inproc, run_claude)
        driver.orch = driver.orch_inproc = self.fake_orch
        claude.run_claude = self.fake_claude

    def _restore(self, orch, orch_inproc, run_claude):
        driver.orch, driver.orch_inproc, claude.run_claude = orch, orch_inproc, run_claude

    def fake_orch(self, cmd, stage, stage_dir, *extra):
        self.orch_calls.append(cmd)
        return {"action": "done", "message": "must not run"}

    def fake_claude(self, args, cwd, timeout, done_file=None, env_extra=None, pgid_file=None):
        raise AssertionError("a session started for a stage the plan check blocks")

    def write_stage(self, flags, last_done, first_done=DECOY_DONE, ui_task=True):
        Path(self.w, "TASKS.md").write_text(
            f"# Stage\n\nflags: {flags}\n\n## Tasks\n"
            "- task-1 build the page - review: wave W1\n"
            "- task-2 final check - review: wave W2\n\n"
            "## Graph\nwave 1: task-1 | wave 2: task-2\n",
            encoding="utf-8",
        )
        ui_lines = "UI: yes\nPredicted paths: web/app.tsx\n" if ui_task else ""
        Path(self.w, "task-1.md").write_text(f"Goal: build\n{ui_lines}{first_done}\n", encoding="utf-8")
        Path(self.w, "task-2.md").write_text(f"Goal: check\n{last_done}\n", encoding="utf-8")

    def run_w(self):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = cli_wave.main(["run", "--stage", "s", "--dir", self.d])
        return rc, out.getvalue()

    def test_ui_stage_without_an_e2e_done_line_exits_blocked_and_starts_no_session(self):
        self.write_stage("ui", DECOY_DONE)
        with mock.patch.object(cli_wave, "run_loop", side_effect=AssertionError("loop ran")) as loop:
            rc, out = self.run_w()
        self.assertEqual(rc, EXIT_BLOCKED)
        self.assertIn(E2E_PREFIX, out)
        self.assertIn(START_DONE_WORDING["e2e"], out)
        self.assertEqual(self.orch_calls, [])
        loop.assert_not_called()

    def test_ui_stage_with_an_e2e_done_line_starts_as_before(self):
        self.write_stage("ui", E2E_DONE)
        with mock.patch.object(cli_wave, "run_loop", return_value=0) as loop:
            rc, out = self.run_w()
        self.assertEqual(rc, 0)
        self.assertNotIn(E2E_PREFIX, out)
        loop.assert_called_once()

    def test_other_plan_check_kind_does_not_block_the_start(self):
        self.write_stage("ui", DECOY_DONE, ui_task=False)  # ui-flag: error only, no e2e error
        with mock.patch.object(cli_wave, "run_loop", return_value=0) as loop:
            rc, out = self.run_w()
        self.assertEqual(rc, 0)
        self.assertNotIn(E2E_PREFIX, out)
        loop.assert_called_once()

    def test_other_kind_does_not_block_a_resumed_stage(self):
        self.write_stage("ui", DECOY_DONE, ui_task=False)
        Path(self.w, ORCH_LOG).write_text('{"ev": "skip", "task": "task-1"}\n', encoding="utf-8")  # a resume: the stage has work logged

        def other_rule(d, ents, fix_plan=False):  # a start-blocking filter must drop this line
            return ["other-kind: x"]

        with (
            mock.patch.object(plan_start_gate, "START_RULES", (other_rule,)),
            mock.patch.object(cli_wave, "run_loop", return_value=0) as loop,
        ):
            rc, out = self.run_w()
        self.assertEqual(rc, 0)
        self.assertNotIn("other-kind", out)
        loop.assert_called_once()

    def test_e2e_done_only_in_an_audit_fix_task_still_blocks_the_start(self):
        self.write_stage("ui", f"Audit-fix: yes\n{E2E_DONE}")
        with mock.patch.object(cli_wave, "run_loop", side_effect=AssertionError("loop ran")):
            rc, out = self.run_w()
        self.assertEqual(rc, EXIT_BLOCKED)
        self.assertIn(E2E_PREFIX, out)


if __name__ == "__main__":
    unittest.main()
