"""The wake of the backlog.md loop run end to end on a temp project with fake ports: the checks, the batch start, resume, finish, notification and the locks."""

import fcntl
import os
import sys
import tempfile
import unittest
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline import backlog_wake, fixer_metrics, nits_store, plan_run_lock
from pipeline.backlog_state import HistoryRow, LoopState
from pipeline.backlog_wake import wake
from pipeline.configuration import (
    BACKLOG_BATCH_ENTRIES_FILE,
    BACKLOG_BATCH_FEEDBACK_DIR,
    BACKLOG_LOOP_LOG_FILE,
    BACKLOG_MANUAL_BLOCK,
    BACKLOG_PHASE_GIVING_UP,
    BACKLOG_PHASE_LANDED,
    BACKLOG_PHASE_PLANNED,
    BACKLOG_PHASE_PREPARED,
    BACKLOG_PHASE_SYNCED,
    BACKLOG_PLAN_CMD_NAME,
    BACKLOG_RETRO_DIR,
    BACKLOG_RETRO_NUMBERS_FILE,
    BACKLOG_TAIL_COMMAND,
    BLOCKED_FILE,
    ENV_BACKLOG_BATCH,
    EV_RETRO_RUN,
    EXIT_BLOCKED,
    FIXER_FALLBACK_ASK,
    PHASES_DIR,
    PLAN_FILE,
    TASKS_FILE,
    WORK_DIR,
)
from pipeline.configuration.blocked_notice import BACKLOG_OPEN_NOTE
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
    _write_numbers,
)

DIVERGED = "release branch diverged"


class _FlakyGit(FakeGit):
    """A checkout whose release update fails for the first `failures` finishes, then succeeds."""

    def __init__(self, failures: int):
        super().__init__()
        self.failures = failures

    def update_release(self) -> str:
        self.updates += 1
        if self.failures > 0:
            self.failures -= 1
            return DIVERGED
        return ""


class BacklogWakeTest(unittest.TestCase):
    def setUp(self):
        self.tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_paused_wake_runs_nothing_and_sends_nothing(self):
        repo = _project(self.tmp_path)
        _add(_store(repo), "a bug")
        LoopState(repo).pause()
        ports = FakePorts()

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        self.assertEqual((ports.commands, ports.sessions, ports.sent), ([], [], []))

    def test_unmerged_work_of_a_given_up_batch_holds_the_next_one_with_one_message(self):
        repo = _project(self.tmp_path)
        _add(_store(repo), "a bug")
        old, branch = "backlog-auto-20261224-000000", "stage/backlog-auto-20261224-000000"
        LoopState(repo).append_history(HistoryRow(batch=old, result=BACKLOG_PHASE_GIVING_UP, ids=("L1",), self_fed=0, cost=0.0, chain_cost=0.0))
        git, ports = FakeGit(unmerged=(branch,)), FakePorts(on_driver=lambda cwd: _land(repo))

        for _ in range(2):
            wake(repo, ports.as_ports(), _settings(git))

        self.assertEqual((ports.commands, len(ports.sent), git.updates), ([], 1, 2))  # the release branch is updated before each verdict
        self.assertIn(old, ports.sent[0])
        self.assertIn(branch, ports.sent[0])

        git.unmerged = ()  # the branch was merged or deleted
        wake(repo, ports.as_ports(), _settings(git))
        self.assertEqual(LoopState(repo).read_history()[-1].result, BACKLOG_PHASE_SYNCED)

    def test_held_loop_lock_wake_runs_nothing_and_sends_nothing(self):
        repo = _project(self.tmp_path)
        _add(_store(repo), "a bug")
        self.assertTrue(LoopState(repo).take_lock())
        ports = FakePorts()

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        self.assertEqual((ports.commands, ports.sent), ([], []))

    def test_plan_run_lock_held_wake_runs_nothing_and_sends_nothing(self):
        repo = _project(self.tmp_path)
        _add(_store(repo), "a bug")
        lock = Path(plan_run_lock.lock_path(str(repo)))
        lock.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock, os.O_CREAT | os.O_RDWR)
        fcntl.flock(fd, fcntl.LOCK_EX)
        try:
            ports = FakePorts()
            wake(repo, ports.as_ports(), _settings(FakeGit()))
        finally:
            os.close(fd)

        self.assertEqual((ports.commands, ports.sent), ([], []))

    def test_no_open_entry_wake_runs_nothing_and_sends_nothing(self):
        repo = _project(self.tmp_path)
        ports = FakePorts()

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        self.assertEqual((ports.commands, ports.sessions, ports.sent), ([], [], []))

    def test_open_entries_start_one_batch_that_lands_and_closes_its_ids(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        first = _add(store, "first bug")
        second = _add(store, "second bug")
        ports = FakePorts(on_driver=lambda cwd: _land(repo))

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        folder = _batch_dir(repo)
        self.assertTrue((folder / BACKLOG_BATCH_FEEDBACK_DIR / BACKLOG_BATCH_ENTRIES_FILE).is_file())
        self.assertEqual(len(ports.commands), 2)
        self.assertEqual(ports.commands[0][0], BACKLOG_PLAN_CMD_NAME)
        self.assertEqual(store.entries(include_blocked=True), [])
        self.assertIsNone(LoopState(repo).load_batch())
        history = LoopState(repo).read_history()
        self.assertEqual([(row.batch, row.result, row.ids) for row in history], [(folder.name, BACKLOG_PHASE_SYNCED, (first, second))])
        self.assertEqual(len(ports.sent), 2)
        self.assertIn("started", ports.sent[0])
        self.assertIn("Landed", ports.sent[1])

    def test_failed_sync_of_a_landed_batch_sends_one_open_notice_then_stays_silent(self):
        repo = _project(self.tmp_path)
        _add(_store(repo), "first bug")
        ports = FakePorts(on_driver=lambda cwd: _land(repo))
        git = _FlakyGit(failures=2)

        wake(repo, ports.as_ports(), _settings(git))
        self.assertEqual(len(ports.sent), 2)
        notice = ports.sent[1]
        self.assertIn(_batch_dir(repo).name, notice)
        self.assertIn(f"Reason: sync failed: update: {DIVERGED}", notice)
        self.assertNotIn("Decision needed", notice)  # the loop retries the sync alone
        self.assertIn("No decision needed", notice)
        batch = LoopState(repo).load_batch()
        self.assertEqual((batch and batch.phase, batch and batch.note), (BACKLOG_PHASE_LANDED, BACKLOG_OPEN_NOTE))

        wake(repo, ports.as_ports(), _settings(git))

        self.assertEqual(len(ports.sent), 2)
        batch = LoopState(repo).load_batch()
        self.assertEqual(batch and batch.phase, BACKLOG_PHASE_LANDED)

    def test_good_sync_after_an_open_notice_ends_the_batch_with_its_end_message(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        entry_id = _add(store, "first bug")
        ports = FakePorts(on_driver=lambda cwd: _land(repo))
        git = _FlakyGit(failures=1)

        wake(repo, ports.as_ports(), _settings(git))
        wake(repo, ports.as_ports(), _settings(git))

        self.assertEqual(len(ports.sent), 3)
        self.assertIn("Landed", ports.sent[2])
        self.assertIsNone(LoopState(repo).load_batch())
        history = LoopState(repo).read_history()
        self.assertEqual([(row.result, row.ids) for row in history], [(BACKLOG_PHASE_SYNCED, (entry_id,))])

    def test_loop_batch_start_message_ends_with_the_tail_of_the_batch_live_log(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        _add(store, "first bug")
        _add(store, "second bug")
        ports = FakePorts(on_driver=lambda cwd: _land(repo))

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        live_log = _batch_dir(repo) / BACKLOG_LOOP_LOG_FILE
        self.assertEqual(ports.sent[0].splitlines()[-1], f"{BACKLOG_TAIL_COMMAND} {live_log}")

    def test_live_log_exists_when_the_loop_batch_start_message_is_sent(self):
        repo = _project(self.tmp_path)
        _add(_store(repo), "first bug")
        ports = FakePorts(on_driver=lambda cwd: _land(repo))
        exists_at_send = []

        def send(text):
            exists_at_send.append((_batch_dir(repo) / BACKLOG_LOOP_LOG_FILE).is_file())
            return ports.send(text)

        wake(repo, replace(ports.as_ports(), send=send), _settings(FakeGit()))

        self.assertEqual(exists_at_send, [True, True])

    def test_feature_batch_start_message_ends_with_the_tail_of_the_batch_live_log(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        (repo / "briefs").mkdir()
        (repo / "briefs" / "feature.md").write_text("Build the feature.\n", encoding="utf-8")
        store.add_feature("Feature", "runs", "briefs/feature.md", repo)
        ports = FakePorts(on_driver=lambda cwd: _land(repo))

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        live_log = _batch_dir(repo) / BACKLOG_LOOP_LOG_FILE
        self.assertEqual(ports.sent[0].splitlines()[-1], f"{BACKLOG_TAIL_COMMAND} {live_log}")

    def test_live_log_named_in_the_start_message_grows_with_each_command_of_the_batch(self):
        repo = _project(self.tmp_path)
        _add(_store(repo), "first bug")
        ports = FakePorts(on_driver=lambda cwd: _land(repo))

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        live_log = _batch_dir(repo) / BACKLOG_LOOP_LOG_FILE
        self.assertEqual(live_log.read_text(encoding="utf-8").splitlines(), [f"ran {name[0]}" for name in ports.commands])
        self.assertEqual(ports.commands[0][0], BACKLOG_PLAN_CMD_NAME)

    def test_closed_entry_message_names_the_task_title_of_its_batch(self):
        repo = _project(self.tmp_path)
        entry_id = _add(_store(repo), "first bug")

        def land_with_tasks(cwd):
            _land(repo)
            (_batch_dir(repo) / TASKS_FILE).write_text(
                f"- task-1 Fix the first gate for {entry_id} - review: task - covers: L9\n- task-2 Unrelated work - review: task - covers: {entry_id}\n",
                encoding="utf-8",
            )

        ports = FakePorts(on_driver=land_with_tasks)

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        self.assertEqual(len(ports.sent), 2)
        self.assertIn(f"\n- Fix the first gate for {entry_id}\n", ports.sent[1])
        self.assertNotIn("Unrelated work", ports.sent[1])

    def test_phased_batch_closed_entry_names_the_titles_of_its_phase_lists(self):
        repo = _project(self.tmp_path)
        entry_id = _add(_store(repo), "first bug")

        def land_with_phase_tasks(cwd):
            _land(repo)
            phase = _batch_dir(repo) / PHASES_DIR / "p1"
            phase.mkdir(parents=True)
            (phase / TASKS_FILE).write_text(f"- task-1 Fix the phased gate for {entry_id} - review: task\n", encoding="utf-8")

        ports = FakePorts(on_driver=land_with_phase_tasks)

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        self.assertEqual(len(ports.sent), 2)
        self.assertIn(f"\n- Fix the phased gate for {entry_id}\n", ports.sent[1])

    def test_closed_entry_without_a_naming_task_line_states_its_done_sentence(self):
        repo = _project(self.tmp_path)
        _add(_store(repo), "first bug")
        ports = FakePorts(on_driver=lambda cwd: _land(repo))

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        self.assertEqual(len(ports.sent), 2)
        self.assertIn("\n- fixed\n", ports.sent[1])
        self.assertNotIn("no task title recorded", ports.sent[1])

    def test_feature_with_non_utf8_brief_is_blocked_with_one_message(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        (repo / "briefs").mkdir()
        (repo / "briefs" / "bad.md").write_bytes(b"ok brief\n")
        entry = store.add_feature("Bad brief", "runs", "briefs/bad.md", repo)
        (repo / "briefs" / "bad.md").write_bytes(b"\xff\xfe x")
        ports = FakePorts()

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        blocked = store.entries(include_blocked=True)
        self.assertEqual([(e.id, e.blocked is not None) for e in blocked], [(entry.id, True)])
        self.assertEqual(ports.commands, [])
        self.assertEqual(len(ports.sent), 1)

    def test_batch_that_gives_up_blocks_its_ids_and_the_next_wake_starts_nothing(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        entry_id = _add(store, "a bug")
        ports = FakePorts(driver_code=1)
        git = FakeGit()

        wake(repo, ports.as_ports(), _settings(git))
        sent_after_first = len(ports.sent)
        commands_after_first = len(ports.commands)
        wake(repo, ports.as_ports(), _settings(git))

        blocked = store.entries(include_blocked=True)
        self.assertEqual([(e.id, e.blocked is not None) for e in blocked], [(entry_id, True)])
        self.assertEqual(LoopState(repo).read_history()[0].result, BACKLOG_PHASE_GIVING_UP)
        self.assertEqual(git.parks, 1)
        self.assertEqual(sent_after_first, 2)
        self.assertEqual(len(ports.sent), 2)
        self.assertEqual(len(ports.commands), commands_after_first)

    def test_give_up_end_message_names_the_step_root_cause_and_built_phases(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        _add(store, "a bug")

        def write_batch_files(_cwd: Path) -> None:
            folder = _batch_dir(repo)
            (folder / BLOCKED_FILE).write_text("driver exit 1 in the stage\nmore detail\n", encoding="utf-8")
            (folder / PLAN_FILE).write_text(
                "| phase | goal | done_when | depends | paths | status | tasks |\n"
                "|---|---|---|---|---|---|---|\n"
                "| 01-pipeline | goal | done | | paths | done | 2 |\n"
                "| 02-speed | goal | done | | paths | todo | 0 |\n",
                encoding="utf-8",
            )
            phase = folder / PHASES_DIR / "01-pipeline"
            phase.mkdir(parents=True)
            (phase / TASKS_FILE).write_text("- task-1 first\n- task-2 second\n", encoding="utf-8")

        ports = FakePorts(driver_code=1, on_driver=write_batch_files)

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        lines = ports.sent[-1].split("\n")
        self.assertIn("Step: driver", lines)
        self.assertIn("Root cause: driver exit 1 in the stage.", lines)
        self.assertIn("Built: 01-pipeline (2 landed)", lines)

    def test_give_up_on_a_manual_driver_block_names_the_driver_step(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        _add(store, "a bug")

        def write_manual_block(_cwd: Path) -> None:
            (_batch_dir(repo) / BLOCKED_FILE).write_text(f"phase p1: {BACKLOG_MANUAL_BLOCK} `make x`\n", encoding="utf-8")

        ports = FakePorts(driver_code=EXIT_BLOCKED, on_driver=write_manual_block)

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        lines = ports.sent[-1].split("\n")
        self.assertIn("Step: driver", lines)
        self.assertNotIn("Step: unknown", lines)
        self.assertIn(f"Decision needed: phase p1: {BACKLOG_MANUAL_BLOCK} make x", lines)  # the question itself, not "retry or park"

    def test_resume_runs_the_open_batch_from_each_saved_phase(self):
        cases = [
            (BACKLOG_PHASE_PREPARED, [BACKLOG_PLAN_CMD_NAME], True),
            (BACKLOG_PHASE_PLANNED, [], True),
            (BACKLOG_PHASE_LANDED, [], False),
            (BACKLOG_PHASE_SYNCED, [], False),
            (BACKLOG_PHASE_GIVING_UP, [], False),
        ]
        for phase, plan_calls, lands in cases:
            with self.subTest(phase):
                repo = _project(self.tmp_path / phase)
                store = _store(repo)
                _add(store, "a bug")
                _open_batch(repo, store, phase)
                on_driver: Callable[[Path], None] | None = (lambda cwd, r=repo: _land(r)) if lands else None
                ports = FakePorts(on_driver=on_driver)

                wake(repo, ports.as_ports(), _settings(FakeGit()))

                self.assertEqual([c[0] for c in ports.commands if BACKLOG_PLAN_CMD_NAME in c], plan_calls)
                self.assertIsNone(LoopState(repo).load_batch())
                self.assertEqual(len(ports.sent), 1)
                self.assertFalse(any("started" in text for text in ports.sent))
                self.assertEqual([row.batch for row in LoopState(repo).read_history()], [BATCH])
                self.assertEqual(store.entries(), [])

    def test_resume_past_resume_max_gives_up_a_batch_before_landed(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        entry_id = _add(store, "a bug")
        _open_batch(repo, store, BACKLOG_PHASE_PREPARED, resumes=1)
        ports = FakePorts()

        wake(repo, ports.as_ports(), _settings(FakeGit(), resume_max=1))

        self.assertEqual(ports.commands, [["never-run"]])  # the retro's numbers command, through the command port; no batch command
        self.assertEqual([(e.id, e.blocked is not None) for e in store.entries(include_blocked=True)], [(entry_id, True)])
        self.assertEqual(LoopState(repo).read_history()[0].result, BACKLOG_PHASE_GIVING_UP)

    def test_a_batch_that_gives_up_files_its_review_notes(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        _add(store, "a bug")
        _open_batch(repo, store, BACKLOG_PHASE_PREPARED, resumes=1)
        batch = LoopState(repo).load_batch()
        assert batch is not None  # narrows the type for mypy
        nits_store.write_nits(str(repo), batch.batch, "r1", [{"severity": "nit", "file": "a.py", "line": 1, "text": "odd name. Fix: the name says it"}])

        wake(repo, FakePorts().as_ports(), _settings(FakeGit(), resume_max=1))

        (notes,) = [e for e in store.entries() if e.kind == "nit"]
        self.assertEqual((notes.detail, notes.origin), ("a.py: the name says it", f"{repo.name}@{batch.batch}"))

    def test_skip_message_is_sent_once_for_the_same_reason(self):
        for name, git in (("dirty", FakeGit(dirty=True)), ("wrong_branch", FakeGit(current="feature"))):
            with self.subTest(name):
                repo = _project(self.tmp_path / name)
                _add(_store(repo), "a bug")
                ports = FakePorts()

                wake(repo, ports.as_ports(), _settings(git))
                wake(repo, ports.as_ports(), _settings(git))

                self.assertEqual(len(ports.sent), 1)
                self.assertEqual(ports.commands, [])

    def test_open_batch_on_foreign_branch_is_skipped_and_notified_once_without_a_resume(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        _add(store, "a bug")
        _open_batch(repo, store, BACKLOG_PHASE_PREPARED)
        ports = FakePorts()

        wake(repo, ports.as_ports(), _settings(FakeGit(current="other")))
        wake(repo, ports.as_ports(), _settings(FakeGit(current="other")))

        self.assertEqual(len(ports.sent), 1)
        self.assertEqual(ports.commands, [])
        batch = LoopState(repo).load_batch()
        assert batch is not None
        self.assertEqual(batch.resumes, 0)

    def test_changed_skip_reason_sends_one_more_message(self):
        repo = _project(self.tmp_path)
        _add(_store(repo), "a bug")
        ports = FakePorts()

        wake(repo, ports.as_ports(), _settings(FakeGit(dirty=True)))
        wake(repo, ports.as_ports(), _settings(FakeGit(current="feature")))

        self.assertEqual(len(ports.sent), 2)

    def test_entry_added_during_a_batch_stays_open_and_starts_the_next_batch_self_fed(self):
        repo = _project(self.tmp_path)
        _add(_store(repo), "first bug")

        def file_during_batch(cwd):
            _store(repo, BATCH).add("bug", "a follow-up", "fixed")
            _land(repo)

        wake(repo, FakePorts(on_driver=file_during_batch).as_ports(), _settings(FakeGit()))
        open_after_first = [e.problem for e in _store(repo).entries()]

        wake(repo, FakePorts(on_driver=lambda cwd: _land(repo)).as_ports(), _settings(FakeGit()))

        history = LoopState(repo).read_history()
        self.assertEqual(open_after_first, ["a follow-up"])
        self.assertEqual([row.self_fed for row in history], [0, 1])
        self.assertEqual(_store(repo).entries(), [])

    def test_failed_send_keeps_the_text_in_the_outbox_for_the_next_wake(self):
        repo = _project(self.tmp_path)
        _add(_store(repo), "a bug")
        ports = FakePorts(send_ok=False)

        wake(repo, ports.as_ports(), _settings(FakeGit(dirty=True)))

        self.assertEqual(len(LoopState(repo).read_outbox()), 1)

    def test_exception_keeps_the_batch_state_and_releases_the_loop_lock(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        _add(store, "a bug")

        def crash(cwd):
            raise RuntimeError("driver crashed")

        with self.assertRaisesRegex(RuntimeError, "driver crashed"):
            wake(repo, FakePorts(driver_code=0, on_driver=crash).as_ports(), _settings(FakeGit()))

        self.assertIsNotNone(LoopState(repo).load_batch())
        self.assertTrue(LoopState(repo).take_lock())
        LoopState(repo).give_lock()

    def test_wave_lock_held_wake_runs_nothing_and_sends_nothing(self):
        repo = _project(self.tmp_path)
        _add(_store(repo), "a bug")
        ports = FakePorts()

        with mock.patch.object(backlog_wake, "wave_held", autospec=True, return_value=True):
            wake(repo, ports.as_ports(), _settings(FakeGit()))

        self.assertEqual((ports.commands, ports.sessions, ports.sent), ([], [], []))

    def test_resume_of_a_partly_closed_synced_batch_reports_every_id(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        first = _add(store, "first bug")
        second = _add(store, "second bug")
        _open_batch(repo, store, BACKLOG_PHASE_SYNCED)
        store.close(first)

        wake(repo, FakePorts().as_ports(), _settings(FakeGit()))

        self.assertEqual(store.entries(), [])
        self.assertEqual(LoopState(repo).read_history()[0].ids, (first, second))

    def test_retry_and_retro_sessions_carry_the_batch_and_are_recorded(self):
        repo = _project(self.tmp_path)
        _add(_store(repo), "a bug")

        def signal(cwd):
            numbers = _batch_dir(repo) / BACKLOG_RETRO_DIR / BACKLOG_RETRO_NUMBERS_FILE
            numbers.parent.mkdir(parents=True, exist_ok=True)
            numbers.write_text("RETRO blocked: one block\n", encoding="utf-8")

        ports = FakePorts(driver_code=1, on_driver=signal)

        wake(repo, ports.as_ports(), _settings(FakeGit(), retries=1))

        folder = _batch_dir(repo)
        self.assertEqual(ports.session_envs, [{ENV_BACKLOG_BATCH: folder.name}] * 2)
        self.assertEqual([r["ask_ids"] for r in fixer_metrics.read_runs(folder)], [[FIXER_FALLBACK_ASK]])  # the retry alone is a fixer run
        retro = fixer_metrics.read_runs(folder, (EV_RETRO_RUN,))
        self.assertEqual([r["status"] for r in retro], [fixer_metrics.RETRO_RAN])

    def test_wake_behind_a_running_driver_does_not_repeat_the_skip_message(self):
        repo = _project(self.tmp_path)
        _add(_store(repo), "a bug")
        ports = FakePorts()

        wake(repo, ports.as_ports(), _settings(FakeGit(dirty=True)))
        with mock.patch.object(backlog_wake, "wave_held", autospec=True, return_value=True):
            wake(repo, ports.as_ports(), _settings(FakeGit(dirty=True)))
        wake(repo, ports.as_ports(), _settings(FakeGit(dirty=True)))

        self.assertEqual(len(ports.sent), 1)

    def test_resume_of_a_landed_batch_reports_an_id_closed_earlier_as_closed(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        first = _add(store, "first bug")
        second = _add(store, "second bug")
        _open_batch(repo, store, BACKLOG_PHASE_LANDED)
        _write_numbers(repo / WORK_DIR / BATCH)
        store.close(first)
        ports = FakePorts()

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        self.assertEqual(LoopState(repo).read_history()[0].ids, (first, second))
        self.assertIn("Closed: 2, blocked: 0, left open: 0", ports.sent[0])

    def test_resume_past_resume_max_gives_up_only_before_landed(self):
        cases = [
            ("planned_gives_up", BACKLOG_PHASE_PLANNED, BACKLOG_PHASE_GIVING_UP),
            ("landed_finishes", BACKLOG_PHASE_LANDED, BACKLOG_PHASE_SYNCED),
        ]
        for name, phase, result in cases:
            with self.subTest(name):
                repo = _project(self.tmp_path / name)
                store = _store(repo)
                _add(store, "a bug")
                _open_batch(repo, store, phase, resumes=1)
                _write_numbers(repo / WORK_DIR / BATCH)

                wake(repo, FakePorts().as_ports(), _settings(FakeGit(), resume_max=1))

                self.assertEqual(LoopState(repo).read_history()[0].result, result)

    def test_open_batch_resumes_before_a_new_batch_starts(self):
        repo = _project(self.tmp_path)
        store = _store(repo)
        first = _add(store, "first bug")
        _open_batch(repo, store, BACKLOG_PHASE_SYNCED)
        second = _add(store, "second bug")

        wake(repo, FakePorts().as_ports(), _settings(FakeGit()))

        self.assertEqual([(row.batch, row.ids) for row in LoopState(repo).read_history()], [(BATCH, (first,))])
        self.assertEqual([entry.id for entry in store.entries()], [second])


if __name__ == "__main__":
    unittest.main()
