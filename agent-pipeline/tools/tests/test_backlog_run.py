"""cs-backlog run: the chosen entries run as one batch under the loop lock. The refusals come before any batch, state or model call; a timer wake started inside a run starts nothing; a cut run resumes on the next wake."""

import contextlib
import dataclasses
import fcntl
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the tool lives one folder up
import cs_backlog
from cmd_guard_rules import backlog_why
from pipeline import plan_run_lock
from pipeline.backlog_file import parse_line
from pipeline.backlog_ports import LoopPorts
from pipeline.backlog_state import LoopState
from pipeline.backlog_wake import RunRefusedError, run_chosen, wake
from pipeline.configuration import (
    BACKLOG_BATCH_ENTRIES_FILE,
    BACKLOG_BATCH_FEEDBACK_DIR,
    BACKLOG_BATCH_PREFIX,
    BACKLOG_PHASE_PREPARED,
    BACKLOG_PLAN_CMD_NAME,
    STAGE_LOCK,
    WORK_DIR,
)
from pipeline.configuration.backlog import BACKLOG_AGENT_SUBCOMMANDS, BACKLOG_WRAPPER
from tests.backlog_test_fakes import (
    BATCH,
    FakeGit,
    FakePorts,
    _add,
    _batch_dir,
    _land,
    _open_batch,
    _project,
    _settings,
    _store,
)


def _batch_folders(repo: Path) -> list[str]:
    """-> the names of the batch folders under the work folder of REPO."""
    work = repo / WORK_DIR
    if not work.is_dir():
        return []
    return sorted(path.name for path in work.iterdir() if path.name.startswith(BACKLOG_BATCH_PREFIX))


def _feedback_ids(repo: Path) -> list[str]:
    """-> the ids of the entries in the feedback file of the one batch folder of REPO."""
    feedback = _batch_dir(repo) / BACKLOG_BATCH_FEEDBACK_DIR / BACKLOG_BATCH_ENTRIES_FILE
    return [entry.id for line in feedback.read_text(encoding="utf-8").splitlines() if (entry := parse_line(line)) is not None]


def _calling_wake(repo: Path, at: str, inner: FakePorts) -> tuple[LoopPorts, FakePorts]:
    """-> the outer ports of a run and the outer fake, and a timer wake of the same repo is called at AT: 'plan' inside the plan command, 'driver' inside the driver command, 'between' right after the plan command exits. The wake gets INNER as its ports."""
    outer = FakePorts(on_driver=lambda _cwd: _land(repo))
    base = outer.as_ports()

    def command(args, cwd, env, log_path) -> int:
        is_plan = BACKLOG_PLAN_CMD_NAME in args
        if at == ("plan" if is_plan else "driver"):
            wake(repo, inner.as_ports(), _settings(FakeGit()))
        code = base.command(args, cwd, env, log_path)
        if at == "between" and is_plan:
            wake(repo, inner.as_ports(), _settings(FakeGit()))
        return code

    return dataclasses.replace(base, command=command), outer


def _main(argv: list[str], cwd: Path, build=None) -> tuple[int, str]:
    """Run one cs-backlog command line with the given port builder. -> (exit code, stderr text)."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
        code = cs_backlog.main(argv, {}, cwd, build=build)
    return code, err.getvalue()


class RunChosenTest(unittest.TestCase):
    def setUp(self):
        self.tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.repo = _project(self.tmp_path)
        self.store = _store(self.repo)
        self.first = _add(self.store, "first bug")
        self.second = _add(self.store, "second bug")

    def _refused(self, ids: list[str], ports: FakePorts, git: FakeGit | None = None) -> str:
        """-> the reason of the refusal of a run of IDS; asserts that nothing new ran: no command, no message, no new batch folder."""
        folders_before = _batch_folders(self.repo)
        with self.assertRaises(RunRefusedError) as caught:
            run_chosen(self.repo, ids, ports.as_ports(), _settings(git or FakeGit()))
        self.assertEqual((ports.commands, ports.sent, _batch_folders(self.repo)), ([], [], folders_before))
        return str(caught.exception)

    def test_held_loop_lock_refuses_the_run(self):
        state = LoopState(self.repo)
        self.assertTrue(state.take_lock())
        self.addCleanup(state.give_lock)

        reason = self._refused([self.first], FakePorts())

        self.assertIn("loop lock is held", reason)

    def test_open_batch_refuses_the_run_and_names_the_resume(self):
        _open_batch(self.repo, self.store, BACKLOG_PHASE_PREPARED)

        reason = self._refused([self.first], FakePorts())

        self.assertIn(f"batch {BATCH} is open", reason)
        self.assertIn("resumes", reason)
        self.assertEqual(_batch_folders(self.repo), [BATCH])

    def test_held_plan_run_lock_refuses_the_run(self):
        lock = Path(plan_run_lock.lock_path(str(self.repo)))
        lock.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock, os.O_CREAT | os.O_RDWR)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.addCleanup(fcntl.flock, fd, fcntl.LOCK_UN)

        reason = self._refused([self.first], FakePorts())

        self.assertIn("plan run lock", reason)

    def test_held_wave_lock_refuses_the_run(self):
        lock = self.repo / WORK_DIR / "some-stage" / STAGE_LOCK
        lock.parent.mkdir(parents=True)
        fd = os.open(lock, os.O_CREAT | os.O_RDWR)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        self.addCleanup(fcntl.flock, fd, fcntl.LOCK_UN)

        reason = self._refused([self.first], FakePorts())

        self.assertIn("wave driver runs", reason)

    def test_dirty_checkout_refuses_the_run(self):
        reason = self._refused([self.first], FakePorts(), FakeGit(dirty=True))

        self.assertIn("dirty", reason)

    def test_checkout_off_the_release_branch_refuses_the_run(self):
        reason = self._refused([self.first], FakePorts(), FakeGit(current="feature-x"))

        self.assertIn("not the release branch main", reason)

    def test_unknown_id_refuses_the_run(self):
        reason = self._refused([self.first, "L99"], FakePorts())

        self.assertIn("L99 in the backlog", reason)

    def test_blocked_id_refuses_the_run(self):
        self.store.block(self.second, "waits for the owner")

        reason = self._refused([self.second], FakePorts())

        self.assertIn(f"entry {self.second} is blocked", reason)

    def test_id_given_twice_refuses_the_run(self):
        reason = self._refused([self.first, self.first], FakePorts())

        self.assertIn(f"entry {self.first} is given twice", reason)

    def test_only_chosen_entries_run_and_the_others_stay_open(self):
        third = _add(self.store, "third bug")
        ports = FakePorts(on_driver=lambda _cwd: _land(self.repo))

        run_chosen(self.repo, [third, self.first], ports.as_ports(), _settings(FakeGit()))

        self.assertEqual(_feedback_ids(self.repo), [third, self.first])
        self.assertEqual([entry.id for entry in self.store.entries()], [self.second])
        history = LoopState(self.repo).read_history()
        self.assertEqual([set(row.ids) for row in history], [{third, self.first}])
        self.assertEqual(len(ports.sent), 2)
        self.assertIn("started", ports.sent[0])
        self.assertIn("Closed", ports.sent[-1])

    def test_pause_flag_does_not_stop_a_chosen_run(self):
        LoopState(self.repo).pause()
        ports = FakePorts(on_driver=lambda _cwd: _land(self.repo))

        run_chosen(self.repo, [self.first], ports.as_ports(), _settings(FakeGit()))

        self.assertEqual(len(LoopState(self.repo).read_history()), 1)

    def test_timer_wake_inside_the_plan_command_starts_nothing(self):
        inner = FakePorts()
        ports, outer = _calling_wake(self.repo, "plan", inner)

        run_chosen(self.repo, [self.first], ports, _settings(FakeGit()))

        self.assertEqual((inner.commands, inner.sent), ([], []))
        self.assertEqual(len(outer.commands), 2)

    def test_timer_wake_inside_the_driver_command_starts_nothing(self):
        inner = FakePorts()
        ports, outer = _calling_wake(self.repo, "driver", inner)

        run_chosen(self.repo, [self.first], ports, _settings(FakeGit()))

        self.assertEqual((inner.commands, inner.sent), ([], []))
        self.assertEqual(len(outer.commands), 2)

    def test_timer_wake_between_plan_and_driver_starts_nothing(self):
        inner = FakePorts()
        ports, outer = _calling_wake(self.repo, "between", inner)

        run_chosen(self.repo, [self.first], ports, _settings(FakeGit()))

        self.assertEqual((inner.commands, inner.sent), ([], []))
        self.assertEqual(len(outer.commands), 2)

    def test_cut_run_resumes_its_batch_on_the_next_wake(self):
        def cut(_cwd) -> None:
            raise RuntimeError("driver cut short")

        with self.assertRaises(RuntimeError):
            run_chosen(self.repo, [self.first, self.second], FakePorts(on_driver=cut).as_ports(), _settings(FakeGit()))
        resumed = FakePorts(on_driver=lambda _cwd: _land(self.repo))

        wake(self.repo, resumed.as_ports(), _settings(FakeGit()))

        self.assertEqual(_batch_folders(self.repo), [BATCH])
        self.assertEqual(len(resumed.commands), 1)
        self.assertNotIn(BACKLOG_PLAN_CMD_NAME, resumed.commands[0])
        history = LoopState(self.repo).read_history()
        self.assertEqual([(row.batch, set(row.ids)) for row in history], [(BATCH, {self.first, self.second})])

    def test_run_without_a_port_builder_refuses_and_runs_nothing(self):
        code, err = _main(["run", "--repo", str(self.repo), self.first], self.tmp_path)

        self.assertEqual(code, 1)
        self.assertIn("no ports to run with", err)
        self.assertEqual(_batch_folders(self.repo), [])
        self.assertEqual(len(self.store.entries()), 2)

    def test_run_with_a_port_builder_runs_the_chosen_entry(self):
        ports = FakePorts(on_driver=lambda _cwd: _land(self.repo))

        code, err = _main(["run", "--repo", str(self.repo), self.first], self.tmp_path, build=lambda _repo: (ports.as_ports(), _settings(FakeGit())))

        self.assertEqual((code, err), (0, ""))
        self.assertEqual([entry.id for entry in self.store.entries()], [self.second])

    def test_agent_run_is_denied_and_no_allow_entry_is_added(self):
        self.assertNotEqual(backlog_why([f"{BACKLOG_WRAPPER} run {self.first}"]), "")
        self.assertEqual(BACKLOG_AGENT_SUBCOMMANDS, ("add", "list", "seen"))


if __name__ == "__main__":
    unittest.main()
