"""A hand-started driver is refused while a backlog batch holds the loop lock; the batch's own driver, and any run with no lock held, is not."""

import argparse
import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline import cli_feature, cli_wave
from pipeline.backlog_checks import loop_lock_refusal
from pipeline.backlog_state import BatchState, LoopState
from pipeline.configuration import EXIT_BLOCKED, repo_path
from tests.support.tmpdirs import tracked_mkdtemp

BATCH = "backlog-auto-20260101-000000"
OTHER = "backlog-auto-20260102-000000"


def _batch(name: str = BATCH) -> BatchState:
    return BatchState(
        batch=name,
        ids=("a",),
        origins=("o",),
        titles=("t",),
        phase="planned",
        replans=0,
        retries=0,
        resumes=0,
        started="20260101-000000",
        note="",
    )


class _Loop(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()
        self.repo = repo_path(self.root)
        self.state = LoopState(Path(self.repo))

    def hold(self, batch: BatchState | None = None) -> None:
        """Take the loop lock of the repo the way a running loop does; save BATCH first when given."""
        if batch is not None:
            self.state.save_batch(batch)
        self.assertTrue(self.state.take_lock())
        self.addCleanup(self.state.give_lock)


class LoopLockProbeTest(_Loop):
    def test_held_lock_refuses_hand_started_run_without_variable(self):  # C5
        self.hold(_batch())
        self.assertIsNotNone(loop_lock_refusal(self.repo, None))

    def test_held_lock_refuses_run_under_another_batch_name(self):
        self.hold(_batch())
        self.assertIsNotNone(loop_lock_refusal(self.repo, OTHER))

    def test_batch_own_driver_is_not_refused(self):  # C3
        self.hold(_batch())
        self.assertIsNone(loop_lock_refusal(self.repo, BATCH))

    def test_free_lock_refuses_nothing_even_with_leftover_batch_state(self):  # C4
        self.state.save_batch(_batch())
        self.assertIsNone(loop_lock_refusal(self.repo, None))

    def test_free_lock_refuses_nothing_when_no_state_folder_exists(self):  # C4
        self.assertIsNone(loop_lock_refusal(self.repo, None))
        self.assertFalse(self.state.folder.exists())

    def test_held_lock_without_batch_state_refuses(self):  # C4 counterpart: a holder with no batch still refuses
        self.hold()
        self.assertIsNotNone(loop_lock_refusal(self.repo, BATCH))

    def test_unreadable_batch_state_with_holder_refuses(self):
        self.hold()
        self.state.folder.mkdir(parents=True, exist_ok=True)
        (self.state.folder / "batch.json").write_text("{not json", encoding="utf-8")
        self.assertIsNotNone(loop_lock_refusal(self.repo, BATCH))


class StageRunRefusalTest(_Loop):
    def test_hand_started_stage_run_is_refused_and_runs_no_step(self):  # C1
        self.hold(_batch())
        out = io.StringIO()
        with mock.patch.object(cli_wave, "_run_locked") as run_locked, contextlib.redirect_stdout(out):
            rc = cli_wave.main(["run", "--stage", "S", "--dir", self.root])
        self.assertEqual(rc, EXIT_BLOCKED)
        self.assertIn("backlog loop holds", out.getvalue())
        run_locked.assert_not_called()


class FeatureRunRefusalTest(_Loop):
    def test_hand_started_feature_run_is_refused(self):  # C2
        self.hold(_batch())
        a = argparse.Namespace(feature="F", dir=self.root, dry_run=False)
        out = io.StringIO()
        with mock.patch.object(cli_feature, "_feature") as feature, contextlib.redirect_stdout(out):
            rc = cli_feature.cmd_feature(a)
        self.assertEqual(rc, EXIT_BLOCKED)
        self.assertIn("backlog loop holds", out.getvalue())
        feature.assert_not_called()


class RepoSettingRefusalTest(unittest.TestCase):
    """With `repo` set to a subfolder, the loop keeps its lock under the project folder: a run refuses there, not under the subfolder."""

    def setUp(self):
        self.root = tracked_mkdtemp()
        Path(self.root, "sub").mkdir()
        Path(self.root, "pipeline.local.json").write_text(json.dumps({"repo": "sub"}), encoding="utf-8")
        self.state = LoopState(Path(self.root))
        self.assertTrue(self.state.take_lock())
        self.addCleanup(self.state.give_lock)
        self.state.save_batch(_batch())

    def test_held_project_lock_refuses_hand_started_stage_run(self):
        out = io.StringIO()
        with mock.patch.object(cli_wave, "_run_locked") as run_locked, contextlib.redirect_stdout(out):
            rc = cli_wave.main(["run", "--stage", "S", "--dir", self.root])
        self.assertEqual(rc, EXIT_BLOCKED)
        self.assertIn("backlog loop holds", out.getvalue())
        run_locked.assert_not_called()

    def test_held_project_lock_refuses_hand_started_feature_run(self):
        a = argparse.Namespace(feature="F", dir=self.root, dry_run=False)
        out = io.StringIO()
        with mock.patch.object(cli_feature, "_feature") as feature, contextlib.redirect_stdout(out):
            rc = cli_feature.cmd_feature(a)
        self.assertEqual(rc, EXIT_BLOCKED)
        self.assertIn("backlog loop holds", out.getvalue())
        feature.assert_not_called()


if __name__ == "__main__":
    unittest.main()
