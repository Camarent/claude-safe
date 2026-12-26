"""The wake and cs-backlog run take their batches from the queue picker: one FIFO queue, the batch cap, a feature alone with its brief as the prompt, a blocked feature that holds the later features, and hand-given ids that the cap does not cut."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline.backlog_state import LoopState
from pipeline.backlog_wake import RunRefusedError, run_chosen, wake
from pipeline.configuration import (
    BACKLOG_BATCH_PREFIX,
    BACKLOG_BATCH_PROMPT_FILE,
    BACKLOG_PHASE_SYNCED,
    DONE,
    EV_REPORT,
    LANDING_STEPS,
    ORCH_LOG,
    WORK_DIR,
)
from tests.backlog_test_fakes import FakeGit, FakePorts, _add, _project, _settings, _store, _write_numbers

BRIEF_TEXT = "# Big job\n\nBuild the big thing in three steps.\n"


def _land_current(repo: Path) -> None:
    """Write the landing step of the batch that is open now into its orch log, the way a real driver run does."""
    batch = LoopState(repo).load_batch()
    if batch is None:
        raise AssertionError("no open batch to land")
    stage = repo / WORK_DIR / batch.batch
    (stage / ORCH_LOG).write_text(json.dumps({"ev": EV_REPORT, "task": LANDING_STEPS[0], "verdict": DONE}) + "\n", encoding="utf-8")
    _write_numbers(stage)


def _feature(repo: Path, problem: str, brief_name: str = "job.md") -> str:
    """Add a feature whose brief is a new file under briefs/ of the project -> the entry id."""
    brief = repo / "briefs" / brief_name
    brief.parent.mkdir(parents=True, exist_ok=True)
    brief.write_text(BRIEF_TEXT, encoding="utf-8")
    return _store(repo).add_feature(problem, "the job is done", f"briefs/{brief_name}", repo).id


def _batch_ids(repo: Path) -> list[tuple[str, ...]]:
    return [row.ids for row in LoopState(repo).read_history()]


def _batch_folders(repo: Path) -> list[Path]:
    work_root = repo / WORK_DIR
    return [path for path in work_root.iterdir() if path.name.startswith(BACKLOG_BATCH_PREFIX)] if work_root.is_dir() else []


class BacklogQueueWakeTest(unittest.TestCase):
    def setUp(self):
        self.tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_small_feature_small_run_in_queue_order_one_batch_per_wake(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        first = _add(store, "first bug")
        feature = _feature(repo, "big job")
        last = _add(store, "last bug")
        ports = FakePorts(on_driver=lambda cwd: _land_current(repo))

        for _ in range(3):
            wake(repo, ports.as_ports(), _settings(FakeGit()))

        self.assertEqual(_batch_ids(repo), [(first,), (feature,), (last,)])

    def test_cap_gives_a_batch_the_two_oldest_and_leaves_the_third_open(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        first = _add(store, "first bug")
        second = _add(store, "second bug")
        third = _add(store, "third bug")
        ports = FakePorts(on_driver=lambda cwd: _land_current(repo))

        wake(repo, ports.as_ports(), _settings(FakeGit(), batch_cap=2))

        self.assertEqual(_batch_ids(repo), [(first, second)])
        self.assertEqual([entry.id for entry in store.entries()], [third])

    def test_feature_runs_alone_with_its_brief_as_prompt_and_closes_after_landing(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        feature = _feature(repo, "big job")
        small = _add(store, "a bug")
        ports = FakePorts(on_driver=lambda cwd: _land_current(repo))

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        row = LoopState(repo).read_history()[0]
        prompt = (repo / WORK_DIR / row.batch / BACKLOG_BATCH_PROMPT_FILE).read_text(encoding="utf-8")
        self.assertEqual(row.ids, (feature,))
        self.assertEqual(row.result, BACKLOG_PHASE_SYNCED)
        self.assertEqual(prompt, BRIEF_TEXT)
        self.assertEqual([entry.id for entry in store.entries()], [small])
        self.assertNotIn(feature, [entry.id for entry in store.entries(include_blocked=True)])

    def test_batch_that_gives_up_blocks_its_feature_and_names_the_held_features_once(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        blocking = _feature(repo, "first job", "one.md")
        held = _feature(repo, "second job", "two.md")
        small = _add(store, "a bug")
        ports = FakePorts(driver_code=1)
        git = FakeGit()

        wake(repo, ports.as_ports(), _settings(git))

        blocked = {entry.id: entry.blocked is not None for entry in store.entries(include_blocked=True)}
        self.assertEqual(blocked, {blocking: True, held: False, small: False})
        self.assertEqual(len(ports.sent), 2)
        self.assertIn(f"Held back: {held}", ports.sent[-1])

        ports.driver_code = 0
        ports.on_driver = lambda cwd: _land_current(repo)
        wake(repo, ports.as_ports(), _settings(git))

        self.assertEqual(_batch_ids(repo)[1:], [(small,)])

    def test_wake_with_only_held_features_starts_nothing_and_sends_nothing(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        blocking = _feature(repo, "first job", "one.md")
        _feature(repo, "second job", "two.md")
        store.block(blocking, "waits for a person")
        ports = FakePorts()

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        self.assertEqual((ports.commands, ports.sessions, ports.sent), ([], [], []))
        self.assertEqual(_batch_folders(repo), [])

    def test_released_blocked_feature_starts_before_the_later_features(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        blocking = _feature(repo, "first job", "one.md")
        _feature(repo, "second job", "two.md")
        store.block(blocking, "waits for a person")
        store.unblock(blocking)
        ports = FakePorts(on_driver=lambda cwd: _land_current(repo))

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        self.assertEqual(_batch_ids(repo), [(blocking,)])

    def test_feature_with_missing_brief_is_blocked_with_its_path_and_one_message_is_sent(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        feature = _feature(repo, "big job", "gone.md")
        (repo / "briefs" / "gone.md").unlink()
        ports = FakePorts()

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        blocked = {entry.id: entry.blocked for entry in store.entries(include_blocked=True)}
        self.assertIn("gone.md", blocked[feature] or "")
        self.assertEqual(len(ports.sent), 1)
        self.assertEqual(ports.commands, [])
        self.assertIsNone(LoopState(repo).load_batch())
        self.assertEqual(_batch_folders(repo), [])

    def test_feature_whose_write_fails_with_oserror_leaves_no_folder_and_raises(self):
        repo = _project(self.tmp_path)
        _feature(repo, "big job")
        ports = FakePorts()

        with (
            mock.patch("pipeline.backlog_wake.write_feature_batch", side_effect=OSError("disk full")),
            self.assertRaises(OSError),
        ):
            wake(repo, ports.as_ports(), _settings(FakeGit()))

        self.assertEqual(_batch_folders(repo), [])
        self.assertIsNone(LoopState(repo).load_batch())

    def test_run_chosen_runs_one_feature_alone(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        feature = _feature(repo, "big job")
        small = _add(store, "a bug")
        ports = FakePorts(on_driver=lambda cwd: _land_current(repo))

        run_chosen(repo, [feature], ports.as_ports(), _settings(FakeGit()))

        self.assertEqual(_batch_ids(repo), [(feature,)])
        self.assertEqual([entry.id for entry in store.entries()], [small])

    def test_run_chosen_refuses_a_feature_given_with_other_ids_before_any_folder(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        feature = _feature(repo, "big job")
        small = _add(store, "a bug")
        ports = FakePorts()

        with self.assertRaisesRegex(RunRefusedError, feature):
            run_chosen(repo, [feature, small], ports.as_ports(), _settings(FakeGit()))

        self.assertEqual((ports.commands, ports.sent), ([], []))
        self.assertEqual(_batch_folders(repo), [])

    def test_run_chosen_refuses_a_held_feature_and_names_the_blocking_id(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        blocking = _feature(repo, "first job", "one.md")
        held = _feature(repo, "second job", "two.md")
        store.block(blocking, "waits for a person")
        ports = FakePorts()

        with self.assertRaisesRegex(RunRefusedError, blocking):
            run_chosen(repo, [held], ports.as_ports(), _settings(FakeGit()))

        self.assertEqual(ports.commands, [])
        self.assertEqual(_batch_folders(repo), [])

    def test_run_chosen_refuses_a_feature_with_a_missing_brief_before_any_folder(self):
        repo = _project(self.tmp_path)
        feature = _feature(repo, "big job", "gone.md")
        (repo / "briefs" / "gone.md").unlink()
        ports = FakePorts()

        with self.assertRaisesRegex(RunRefusedError, "gone.md"):
            run_chosen(repo, [feature], ports.as_ports(), _settings(FakeGit()))

        self.assertEqual(ports.commands, [])
        self.assertEqual(_batch_folders(repo), [])

    def test_run_chosen_is_not_cut_by_the_batch_cap(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        first = _add(store, "first bug")
        second = _add(store, "second bug")
        third = _add(store, "third bug")
        ports = FakePorts(on_driver=lambda cwd: _land_current(repo))

        run_chosen(repo, [first, second, third], ports.as_ports(), _settings(FakeGit(), batch_cap=2))

        self.assertEqual(_batch_ids(repo), [(first, second, third)])
