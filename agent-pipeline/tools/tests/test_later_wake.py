"""The wake of the later.md loop run end to end on a temp project with fake ports: the checks, the batch start, resume, finish, notification and the locks."""

import fcntl
import json
import os
import tempfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

import pytest
from pipeline import fixer_metrics, later_wake, plan_run_lock
from pipeline.configuration import (
    DONE,
    ENV_LATER_BATCH,
    EV_REPORT,
    LANDING_STEPS,
    LATER_BATCH_ENTRIES_FILE,
    LATER_BATCH_FEEDBACK_DIR,
    LATER_BATCH_PREFIX,
    LATER_NOTES_PATH,
    LATER_PHASE_GIVING_UP,
    LATER_PHASE_LANDED,
    LATER_PHASE_PLANNED,
    LATER_PHASE_PREPARED,
    LATER_PHASE_SYNCED,
    LATER_PLAN_CMD_NAME,
    LATER_RETRO_DIR,
    LATER_RETRO_NUMBERS_FILE,
    ORCH_LOG,
    WORK_DIR,
)
from pipeline.later_batch import write_batch
from pipeline.later_file import LaterStore
from pipeline.later_ports import LoopPorts
from pipeline.later_state import BatchState, LoopState
from pipeline.later_wake import WakeSettings, wake

NOW = datetime(2026, 12, 25, 10, 0, 0, tzinfo=UTC)
BATCH = "later-auto-20261225-100000"
PROJECT = "proj"


@pytest.fixture
def tmp_path() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


@dataclass
class FakeGit:
    """The checkout of the project: its branch state and the finish steps, recorded."""

    dirty: bool = False
    current: str = "main"
    release: str = "main"
    parks: int = 0
    updates: int = 0

    def release_branch(self) -> str:
        return self.release

    def branch(self) -> str:
        return self.current

    def is_dirty(self) -> bool:
        return self.dirty

    def update_release(self) -> str:
        self.updates += 1
        return ""

    def work_branch(self, batch: str) -> str:
        return f"stage/{batch}"

    def park(self, work: str) -> str:
        self.parks += 1
        return ""


@dataclass
class FakePorts:
    """The outside world of a wake: the commands and sessions it runs and the texts it sends, recorded. The driver lands the batch unless `driver_code` says otherwise."""

    driver_code: int = 0
    plan_code: int = 0
    on_driver: Callable[[Path], None] | None = None
    send_ok: bool = True
    commands: list = field(default_factory=list)
    sessions: list = field(default_factory=list)
    session_envs: list = field(default_factory=list)
    sent: list = field(default_factory=list)

    def command(self, args, cwd, env, log_path) -> int:
        self.commands.append(list(args))
        if LATER_PLAN_CMD_NAME in args:
            return self.plan_code
        if self.on_driver is not None:
            self.on_driver(cwd)
        return self.driver_code

    def session(self, prompt, cwd, env) -> dict[str, float]:
        self.sessions.append(prompt)
        self.session_envs.append(dict(env))
        return {}

    def send(self, text) -> bool:
        if self.send_ok:
            self.sent.append(text)
        return self.send_ok

    def now(self) -> datetime:
        return NOW

    def as_ports(self) -> LoopPorts:
        return LoopPorts(command=self.command, session=self.session, send=self.send, now=self.now)


def _settings(git: FakeGit, *, resume_max: int = 3, retries: int = 0) -> WakeSettings:
    return WakeSettings(
        git=git,
        launcher=None,
        replans=1,
        retries=retries,
        resume_max=resume_max,
        block_files=lambda _batch: (),
        retro_command=lambda _batch: ("never-run",),
        pause_command="cs-later pause",
        message_limit=4096,
    )


def _store(repo: Path, batch: str | None = None) -> LaterStore:
    return LaterStore(repo / LATER_NOTES_PATH, PROJECT, batch)


def _project(tmp_path: Path) -> Path:
    repo = tmp_path / PROJECT
    (repo / ".notes").mkdir(parents=True)
    return repo


def _batch_dir(repo: Path) -> Path:
    return next(path for path in (repo / WORK_DIR).iterdir() if path.name.startswith(LATER_BATCH_PREFIX))


def _land(repo: Path) -> None:
    """Write the landing step of the driver into the batch's orch log, the way a real driver run does."""
    stage = _batch_dir(repo)
    (stage / ORCH_LOG).write_text(json.dumps({"ev": EV_REPORT, "task": LANDING_STEPS[0], "verdict": DONE}) + "\n", encoding="utf-8")
    _write_numbers(stage)


def _write_numbers(stage: Path) -> None:
    """The retro numbers file with no signal line: the retro then runs no command and no session."""
    numbers = stage / LATER_RETRO_DIR / LATER_RETRO_NUMBERS_FILE
    numbers.parent.mkdir(parents=True, exist_ok=True)
    numbers.write_text("", encoding="utf-8")


def _open_batch(repo: Path, store: LaterStore, phase: str, resumes: int = 0) -> None:
    """An open batch saved in `phase` with the open entries of `store`, its folder written as a start writes it."""
    folder = repo / WORK_DIR / BATCH
    folder.mkdir(parents=True)
    entries = store.entries()
    write_batch(folder, store.entries(include_blocked=True))
    LoopState(repo).save_batch(
        BatchState(
            batch=BATCH,
            ids=tuple(entry.id for entry in entries),
            origins=tuple(entry.origin for entry in entries),
            titles=tuple(entry.problem for entry in entries),
            phase=phase,
            replans=0,
            retries=0,
            resumes=resumes,
            started=NOW.isoformat(),
            note="",
        )
    )


def _add(store: LaterStore, problem: str) -> str:
    return store.add("bug", problem, "fixed").id


def test_paused_wake_runs_nothing_and_sends_nothing(tmp_path):
    repo = _project(tmp_path)
    _add(_store(repo), "a bug")
    LoopState(repo).pause()
    ports = FakePorts()

    wake(repo, ports.as_ports(), _settings(FakeGit()))

    assert ports.commands == [] and ports.sessions == [] and ports.sent == []


def test_held_loop_lock_wake_runs_nothing_and_sends_nothing(tmp_path):
    repo = _project(tmp_path)
    _add(_store(repo), "a bug")
    assert LoopState(repo).take_lock()
    ports = FakePorts()

    wake(repo, ports.as_ports(), _settings(FakeGit()))

    assert ports.commands == [] and ports.sent == []


def test_plan_run_lock_held_wake_runs_nothing_and_sends_nothing(tmp_path):
    repo = _project(tmp_path)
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

    assert ports.commands == [] and ports.sent == []


def test_no_open_entry_wake_runs_nothing_and_sends_nothing(tmp_path):
    repo = _project(tmp_path)
    ports = FakePorts()

    wake(repo, ports.as_ports(), _settings(FakeGit()))

    assert ports.commands == [] and ports.sessions == [] and ports.sent == []


def test_open_entries_start_one_batch_that_lands_and_closes_its_ids(tmp_path):
    repo = _project(tmp_path)
    store = _store(repo)
    first = _add(store, "first bug")
    second = _add(store, "second bug")
    ports = FakePorts(on_driver=lambda cwd: _land(repo))

    wake(repo, ports.as_ports(), _settings(FakeGit()))

    folder = _batch_dir(repo)
    assert (folder / LATER_BATCH_FEEDBACK_DIR / LATER_BATCH_ENTRIES_FILE).is_file()
    assert len(ports.commands) == 2 and ports.commands[0][0] == LATER_PLAN_CMD_NAME
    assert store.entries(include_blocked=True) == []
    assert LoopState(repo).load_batch() is None
    history = LoopState(repo).read_history()
    assert [(row.batch, row.result, row.ids) for row in history] == [(folder.name, LATER_PHASE_SYNCED, (first, second))]
    assert len(ports.sent) == 1


def test_batch_that_gives_up_blocks_its_ids_and_the_next_wake_starts_nothing(tmp_path):
    repo = _project(tmp_path)
    store = _store(repo)
    entry_id = _add(store, "a bug")
    ports = FakePorts(driver_code=1)
    git = FakeGit()

    wake(repo, ports.as_ports(), _settings(git))
    sent_after_first = len(ports.sent)
    commands_after_first = len(ports.commands)
    wake(repo, ports.as_ports(), _settings(git))

    blocked = store.entries(include_blocked=True)
    assert [(e.id, e.blocked is not None) for e in blocked] == [(entry_id, True)]
    assert LoopState(repo).read_history()[0].result == LATER_PHASE_GIVING_UP
    assert git.parks == 1
    assert sent_after_first == 1
    assert len(ports.sent) == 1
    assert len(ports.commands) == commands_after_first


def test_resume_runs_the_open_batch_from_each_saved_phase(tmp_path):
    cases = [
        (LATER_PHASE_PREPARED, [LATER_PLAN_CMD_NAME], True),
        (LATER_PHASE_PLANNED, [], True),
        (LATER_PHASE_LANDED, [], False),
        (LATER_PHASE_SYNCED, [], False),
        (LATER_PHASE_GIVING_UP, [], False),
    ]
    for phase, plan_calls, lands in cases:
        repo = _project(tmp_path / phase)
        store = _store(repo)
        _add(store, "a bug")
        _open_batch(repo, store, phase)
        on_driver: Callable[[Path], None] | None = (lambda cwd, r=repo: _land(r)) if lands else None
        ports = FakePorts(on_driver=on_driver)

        wake(repo, ports.as_ports(), _settings(FakeGit()))

        assert [c[0] for c in ports.commands if LATER_PLAN_CMD_NAME in c] == plan_calls, phase
        assert LoopState(repo).load_batch() is None, phase
        assert len(ports.sent) == 1, phase
        assert [row.batch for row in LoopState(repo).read_history()] == [BATCH], phase
        assert store.entries() == [], phase


def test_resume_past_resume_max_gives_up_a_batch_before_landed(tmp_path):
    repo = _project(tmp_path)
    store = _store(repo)
    entry_id = _add(store, "a bug")
    _open_batch(repo, store, LATER_PHASE_PREPARED, resumes=1)
    ports = FakePorts()

    wake(repo, ports.as_ports(), _settings(FakeGit(), resume_max=1))

    assert ports.commands == [["never-run"]]  # the retro's numbers command, through the command port; no batch command
    assert [(e.id, e.blocked is not None) for e in store.entries(include_blocked=True)] == [(entry_id, True)]
    assert LoopState(repo).read_history()[0].result == LATER_PHASE_GIVING_UP


@pytest.mark.parametrize(
    "git",
    [FakeGit(dirty=True), FakeGit(current="feature")],
    ids=["dirty", "wrong_branch"],
)
def test_skip_message_is_sent_once_for_the_same_reason(tmp_path, git):
    repo = _project(tmp_path)
    _add(_store(repo), "a bug")
    ports = FakePorts()

    wake(repo, ports.as_ports(), _settings(git))
    wake(repo, ports.as_ports(), _settings(git))

    assert len(ports.sent) == 1
    assert ports.commands == []


def test_open_batch_on_foreign_branch_is_skipped_and_notified_once_without_a_resume(tmp_path):
    repo = _project(tmp_path)
    store = _store(repo)
    _add(store, "a bug")
    _open_batch(repo, store, LATER_PHASE_PREPARED)
    ports = FakePorts()

    wake(repo, ports.as_ports(), _settings(FakeGit(current="other")))
    wake(repo, ports.as_ports(), _settings(FakeGit(current="other")))

    assert len(ports.sent) == 1
    assert ports.commands == []
    batch = LoopState(repo).load_batch()
    assert batch is not None
    assert batch.resumes == 0


def test_changed_skip_reason_sends_one_more_message(tmp_path):
    repo = _project(tmp_path)
    _add(_store(repo), "a bug")
    ports = FakePorts()

    wake(repo, ports.as_ports(), _settings(FakeGit(dirty=True)))
    wake(repo, ports.as_ports(), _settings(FakeGit(current="feature")))

    assert len(ports.sent) == 2


def test_entry_added_during_a_batch_stays_open_and_starts_the_next_batch_self_fed(tmp_path):
    repo = _project(tmp_path)
    _add(_store(repo), "first bug")

    def file_during_batch(cwd):
        _store(repo, BATCH).add("bug", "a follow-up", "fixed")
        _land(repo)

    wake(repo, FakePorts(on_driver=file_during_batch).as_ports(), _settings(FakeGit()))
    open_after_first = [e.problem for e in _store(repo).entries()]

    wake(repo, FakePorts(on_driver=lambda cwd: _land(repo)).as_ports(), _settings(FakeGit()))

    history = LoopState(repo).read_history()
    assert open_after_first == ["a follow-up"]
    assert [row.self_fed for row in history] == [0, 1]
    assert _store(repo).entries() == []


def test_failed_send_keeps_the_text_in_the_outbox_for_the_next_wake(tmp_path):
    repo = _project(tmp_path)
    _add(_store(repo), "a bug")
    ports = FakePorts(send_ok=False)

    wake(repo, ports.as_ports(), _settings(FakeGit(dirty=True)))

    assert len(LoopState(repo).read_outbox()) == 1


def test_exception_keeps_the_batch_state_and_releases_the_loop_lock(tmp_path):
    repo = _project(tmp_path)
    store = _store(repo)
    _add(store, "a bug")

    def crash(cwd):
        raise RuntimeError("driver crashed")

    with pytest.raises(RuntimeError, match="driver crashed"):
        wake(repo, FakePorts(driver_code=0, on_driver=crash).as_ports(), _settings(FakeGit()))

    assert LoopState(repo).load_batch() is not None
    assert LoopState(repo).take_lock()
    LoopState(repo).give_lock()


def test_wave_lock_held_wake_runs_nothing_and_sends_nothing(tmp_path):
    repo = _project(tmp_path)
    _add(_store(repo), "a bug")
    ports = FakePorts()

    with mock.patch.object(later_wake, "wave_held", autospec=True, return_value=True):
        wake(repo, ports.as_ports(), _settings(FakeGit()))

    assert ports.commands == [] and ports.sessions == [] and ports.sent == []


def test_resume_of_a_partly_closed_synced_batch_reports_every_id(tmp_path):
    repo = _project(tmp_path)
    store = _store(repo)
    first = _add(store, "first bug")
    second = _add(store, "second bug")
    _open_batch(repo, store, LATER_PHASE_SYNCED)
    store.close(first)

    wake(repo, FakePorts().as_ports(), _settings(FakeGit()))

    assert store.entries() == []
    assert LoopState(repo).read_history()[0].ids == (first, second)


def test_retry_and_retro_sessions_carry_the_batch_and_are_recorded(tmp_path):
    repo = _project(tmp_path)
    _add(_store(repo), "a bug")

    def signal(cwd):
        numbers = _batch_dir(repo) / LATER_RETRO_DIR / LATER_RETRO_NUMBERS_FILE
        numbers.parent.mkdir(parents=True, exist_ok=True)
        numbers.write_text("RETRO blocked: one block\n", encoding="utf-8")

    ports = FakePorts(driver_code=1, on_driver=signal)

    wake(repo, ports.as_ports(), _settings(FakeGit(), retries=1))

    folder = _batch_dir(repo)
    assert ports.session_envs == [{ENV_LATER_BATCH: folder.name}] * 2
    assert len(fixer_metrics.read_runs(folder)) == 2


def test_wake_behind_a_running_driver_does_not_repeat_the_skip_message(tmp_path):
    repo = _project(tmp_path)
    _add(_store(repo), "a bug")
    ports = FakePorts()

    wake(repo, ports.as_ports(), _settings(FakeGit(dirty=True)))
    with mock.patch.object(later_wake, "wave_held", autospec=True, return_value=True):
        wake(repo, ports.as_ports(), _settings(FakeGit(dirty=True)))
    wake(repo, ports.as_ports(), _settings(FakeGit(dirty=True)))

    assert len(ports.sent) == 1


def test_resume_of_a_landed_batch_reports_an_id_closed_earlier_as_closed(tmp_path):
    repo = _project(tmp_path)
    store = _store(repo)
    first = _add(store, "first bug")
    second = _add(store, "second bug")
    _open_batch(repo, store, LATER_PHASE_LANDED)
    _write_numbers(repo / WORK_DIR / BATCH)
    store.close(first)
    ports = FakePorts()

    wake(repo, ports.as_ports(), _settings(FakeGit()))

    assert LoopState(repo).read_history()[0].ids == (first, second)
    assert "Closed: 2, blocked: 0, left open: 0" in ports.sent[0]


@pytest.mark.parametrize(
    ("phase", "result"),
    [(LATER_PHASE_PLANNED, LATER_PHASE_GIVING_UP), (LATER_PHASE_LANDED, LATER_PHASE_SYNCED)],
    ids=["planned_gives_up", "landed_finishes"],
)
def test_resume_past_resume_max_gives_up_only_before_landed(tmp_path, phase, result):
    repo = _project(tmp_path)
    store = _store(repo)
    _add(store, "a bug")
    _open_batch(repo, store, phase, resumes=1)
    _write_numbers(repo / WORK_DIR / BATCH)

    wake(repo, FakePorts().as_ports(), _settings(FakeGit(), resume_max=1))

    assert LoopState(repo).read_history()[0].result == result


def test_open_batch_resumes_before_a_new_batch_starts(tmp_path):
    repo = _project(tmp_path)
    store = _store(repo)
    first = _add(store, "first bug")
    _open_batch(repo, store, LATER_PHASE_SYNCED)
    second = _add(store, "second bug")

    wake(repo, FakePorts().as_ports(), _settings(FakeGit()))

    assert [(row.batch, row.ids) for row in LoopState(repo).read_history()] == [(BATCH, (first,))]
    assert [entry.id for entry in store.entries()] == [second]
