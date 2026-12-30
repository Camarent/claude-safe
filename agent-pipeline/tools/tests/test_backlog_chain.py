"""The chain of the backlog.md loop in cs-backlog-loop main: one wake after another while batches end synced, the stops, the re-exec on a tools change, the self-filed limit, run_chosen outside the limit, and each project's chain in turn."""

import json
import os
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))  # -I drops the script dir; the tests import the tool modules by name

import cs_backlog_loop  # needs the sys.path insert above
from pipeline.backlog_state import HistoryRow, LoopState
from pipeline.backlog_wake import run_chosen, wake
from pipeline.configuration import (
    BACKLOG_PHASE_GIVING_UP,
    BACKLOG_PHASE_LANDED,
    BACKLOG_PHASE_SYNCED,
    DONE,
    EV_REPORT,
    LANDING_STEPS,
    ORCH_LOG,
    WORK_DIR,
)
from tests.backlog_test_fakes import FakeGit, FakePorts, _add, _open_batch, _project, _settings, _store, _write_numbers


class _FlakyGit(FakeGit):
    """A checkout whose release update fails for the first `failures` finishes, then succeeds."""

    def __init__(self, failures: int):
        super().__init__()
        self.failures = failures

    def update_release(self) -> str:
        self.updates += 1
        if self.failures > 0:
            self.failures -= 1
            return "release branch diverged"
        return ""


def _land_open(repo: Path) -> None:
    """Land the open batch of REPO as the driver does: its orch log gets the landing step and its retro numbers file is written."""
    open_batch = LoopState(repo).load_batch()
    assert open_batch is not None  # the driver runs only inside an open batch
    stage = repo / WORK_DIR / open_batch.batch
    (stage / ORCH_LOG).write_text(json.dumps({"ev": EV_REPORT, "task": LANDING_STEPS[0], "verdict": DONE}) + "\n", encoding="utf-8")
    _write_numbers(stage)


def _build(made: dict, cap: int = 1, limit: int = 2):
    """-> the build function of main: a fake driver that lands each batch, the batch cap CAP and the self-filed LIMIT. The fake ports of each project go to MADE by name."""

    def build(repo: Path):
        fake = made.setdefault(str(repo), FakePorts(on_driver=lambda cwd: _land_open(repo)))  # one fake per project: its sent texts persist across wakes
        return fake.as_ports(), replace(_settings(FakeGit(), batch_cap=cap), self_filed_limit=limit)

    return build


def _rows(repo: Path) -> list[HistoryRow]:
    return LoopState(repo).read_history()


class ChainTest(unittest.TestCase):
    def setUp(self):
        self.tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"HOME": str(self.tmp_path)}))  # no real secrets are read
        self.repo = _project(self.tmp_path / "one")
        self.made: dict = {}

    def test_synced_batch_starts_the_next_at_once_until_no_entry_is_open(self):  # C1
        first = _add(_store(self.repo), "first bug")
        second = _add(_store(self.repo), "second bug")

        code = cs_backlog_loop.main(["run", "--project", str(self.repo)], _build(self.made), fingerprint=lambda: "same")

        self.assertEqual(code, 0)
        rows = _rows(self.repo)
        self.assertEqual([row.result for row in rows], ["synced", "synced"])
        self.assertEqual(rows[0].ids, (first,))
        self.assertEqual(rows[1].ids, (second,))

    def test_chain_stops_on_pause_and_starts_no_batch(self):  # C2
        LoopState(self.repo).pause()
        _add(_store(self.repo), "first bug")
        _add(_store(self.repo), "second bug")

        code = cs_backlog_loop.main(["run", "--project", str(self.repo)], _build(self.made), fingerprint=lambda: "same")

        self.assertEqual(code, 0)
        self.assertEqual(_rows(self.repo), [])

    def test_wake_of_a_gave_up_batch_returns_false(self):  # C2
        _add(_store(self.repo), "first bug")

        self.assertFalse(wake(self.repo, FakePorts(driver_code=1).as_ports(), _settings(FakeGit())))
        self.assertEqual([row.result for row in _rows(self.repo)], [BACKLOG_PHASE_GIVING_UP])

    def test_wake_of_a_landed_batch_left_open_returns_false(self):  # C2
        _add(_store(self.repo), "first bug")
        ports = FakePorts(on_driver=lambda cwd: _land_open(self.repo))

        self.assertFalse(wake(self.repo, ports.as_ports(), _settings(_FlakyGit(failures=1))))
        batch = LoopState(self.repo).load_batch()
        assert batch is not None  # the batch stays open
        self.assertEqual(batch.phase, BACKLOG_PHASE_LANDED)
        self.assertEqual(_rows(self.repo), [])

    def test_wake_of_a_synced_batch_with_a_sync_failure_reason_returns_false(self):  # C2
        _add(_store(self.repo), "first bug")
        _open_batch(self.repo, _store(self.repo), BACKLOG_PHASE_LANDED, resumes=4)  # past resume_max: synced with the failure reason

        self.assertFalse(wake(self.repo, FakePorts().as_ports(), _settings(_FlakyGit(failures=1), resume_max=3)))
        self.assertEqual([row.result for row in _rows(self.repo)], [BACKLOG_PHASE_SYNCED])

    def test_wake_skipped_on_a_dirty_checkout_returns_false(self):  # C2
        _add(_store(self.repo), "first bug")
        ports = FakePorts()

        self.assertFalse(wake(self.repo, ports.as_ports(), _settings(FakeGit(dirty=True))))
        self.assertEqual(ports.commands, [])

    def test_chain_stops_when_a_batch_is_left_open_by_a_sync_failure(self):  # C2
        _add(_store(self.repo), "first bug")
        _add(_store(self.repo), "second bug")
        fake = FakePorts(on_driver=lambda cwd: _land_open(self.repo))

        def build(repo: Path):
            return fake.as_ports(), _settings(_FlakyGit(failures=1))  # the second wake would sync and end the batch

        code = cs_backlog_loop.main(["run", "--project", str(self.repo)], build, fingerprint=lambda: "same")

        self.assertEqual(code, 0)
        self.assertEqual(_rows(self.repo), [])  # no second wake ran: a batch that ended would have a row

    def test_chain_stops_on_an_exception_and_exits_1(self):  # C2
        with (
            mock.patch.object(cs_backlog_loop, "wake", side_effect=[RuntimeError("boom"), True]) as wake,
            self.assertLogs(cs_backlog_loop.logger, level="ERROR"),
        ):
            code = cs_backlog_loop.main(["run", "--project", str(self.repo)], _build(self.made), fingerprint=lambda: "same")
        self.assertEqual(wake.call_count, 1)
        self.assertEqual(code, 1)

    def test_tools_change_reexecs_with_the_current_and_remaining_projects_and_no_second_batch(self):  # C3
        other = _project(self.tmp_path / "two")
        _add(_store(self.repo), "first bug")
        _add(_store(self.repo), "second bug")
        _add(_store(other), "other bug")
        fingerprints = iter(["old", "new"])
        reexec = mock.Mock()

        code = cs_backlog_loop.main(
            ["run", "--project", str(self.repo), "--project", str(other)],
            _build(self.made),
            fingerprint=lambda: next(fingerprints),
            reexec=reexec,
        )

        self.assertEqual(code, 0)
        reexec.assert_called_once_with(argv=[sys.argv[0], "run", "--project", str(self.repo.resolve()), "--project", str(other.resolve())])
        self.assertEqual([row.result for row in _rows(self.repo)], ["synced"])  # old code: no second batch ran
        self.assertEqual(_rows(other), [])

    def test_tools_change_without_reexec_stops_that_chain_only(self):  # C3
        other = _project(self.tmp_path / "two")
        _add(_store(self.repo), "first bug")
        _add(_store(self.repo), "second bug")
        _add(_store(other), "other bug")
        fingerprints = iter(["old", "new", "new"])

        cs_backlog_loop.main(
            ["run", "--project", str(self.repo), "--project", str(other)],
            _build(self.made),
            fingerprint=lambda: next(fingerprints),
        )

        self.assertEqual([row.result for row in _rows(self.repo)], ["synced"])
        self.assertEqual([row.result for row in _rows(other)], ["synced"])

    def test_tools_change_after_an_unsynced_wake_reexecs_the_remaining_projects_only(self):  # C3
        other = _project(self.tmp_path / "two")
        _add(_store(self.repo), "first bug")
        _add(_store(other), "other bug")
        fingerprints = iter(["old", "new"])
        reexec = mock.Mock()
        fake = FakePorts(driver_code=1)  # the first project's batch gives up

        code = cs_backlog_loop.main(
            ["run", "--project", str(self.repo), "--project", str(other)],
            lambda repo: (fake.as_ports(), _settings(FakeGit())),
            fingerprint=lambda: next(fingerprints),
            reexec=reexec,
        )

        self.assertEqual(code, 0)
        reexec.assert_called_once_with(argv=[sys.argv[0], "run", "--project", str(other.resolve())])
        self.assertEqual(_rows(other), [])  # old code: the second project got no batch

    def _self_filed_history(self) -> None:
        """A finished loop batch that was self-fed twice, and one open entry the loop filed itself in it."""
        LoopState(self.repo).append_history(HistoryRow(batch="old-batch", result="synced", ids=(), self_fed=2, cost=0.0, chain_cost=0.0))
        self.self_filed = _add(_store(self.repo, "old-batch"), "loop bug")

    def test_self_filed_batch_does_not_start_at_the_limit_and_skip_is_sent_once(self):  # C4
        self._self_filed_history()

        for _ in range(2):
            cs_backlog_loop.main(["run", "--project", str(self.repo)], _build(self.made), fingerprint=lambda: "same")

        self.assertEqual(len(_rows(self.repo)), 1)
        self.assertEqual(len(self.made[str(self.repo.resolve())].sent), 1)
        self.assertIsNone(LoopState(self.repo).load_batch())

    def test_at_the_limit_a_person_entry_starts_its_batch_and_self_fed_resets(self):  # C5
        self._self_filed_history()
        person = _add(_store(self.repo), "person bug")

        cs_backlog_loop.main(["run", "--project", str(self.repo)], _build(self.made), fingerprint=lambda: "same")

        rows = _rows(self.repo)
        self.assertEqual(rows[1].ids, (person,))
        self.assertEqual(rows[1].self_fed, 0)
        self.assertIn(self.self_filed, rows[2].ids)  # the next chain step: the self-filed entry runs again, now fed once

    def test_run_chosen_is_not_limited_by_self_fed(self):  # C6
        self._self_filed_history()
        settings = replace(_settings(FakeGit()), self_filed_limit=2)

        run_chosen(self.repo, [self.self_filed], FakePorts(on_driver=lambda cwd: _land_open(self.repo)).as_ports(), settings)

        rows = _rows(self.repo)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1].self_fed, 3)

    def test_two_projects_each_chain_runs_to_its_end_in_turn(self):  # C7
        other = _project(self.tmp_path / "two")
        _add(_store(self.repo), "first bug")
        _add(_store(self.repo), "second bug")
        _add(_store(other), "other first")
        _add(_store(other), "other second")

        code = cs_backlog_loop.main(["run", "--project", str(self.repo), "--project", str(other)], _build(self.made), fingerprint=lambda: "same")

        self.assertEqual(code, 0)
        self.assertEqual([row.result for row in _rows(self.repo)], ["synced", "synced"])
        self.assertEqual([row.result for row in _rows(other)], ["synced", "synced"])

    def test_a_wake_that_raises_in_one_project_does_not_stop_the_other(self):  # C7
        other = _project(self.tmp_path / "two")
        _add(_store(self.repo), "first bug")
        _add(_store(other), "other first")
        _add(_store(other), "other second")
        real_wake = cs_backlog_loop.wake

        def wake_first_raises(repo: Path, ports, settings) -> bool:
            if repo == self.repo.resolve():
                raise RuntimeError("boom")
            return real_wake(repo, ports, settings)

        with (
            mock.patch.object(cs_backlog_loop, "wake", side_effect=wake_first_raises),
            self.assertLogs(cs_backlog_loop.logger, level="ERROR"),
        ):
            code = cs_backlog_loop.main(["run", "--project", str(self.repo), "--project", str(other)], _build(self.made), fingerprint=lambda: "same")

        self.assertEqual(code, 1)
        self.assertEqual(_rows(self.repo), [])
        self.assertEqual([row.result for row in _rows(other)], ["synced", "synced"])
