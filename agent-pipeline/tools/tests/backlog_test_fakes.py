"""Shared fakes of the backlog.md loop tests: the project checkout, the outside world of a wake (commands, sessions, sends), and the helpers that build a temp project with its store, batch and landing."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from pipeline.backlog_batch import write_batch
from pipeline.backlog_file import BacklogStore, backlog_store
from pipeline.backlog_ports import LoopPorts
from pipeline.backlog_state import BatchState, LoopState
from pipeline.backlog_wake import WakeSettings
from pipeline.configuration import (
    BACKLOG_BATCH_PREFIX,
    BACKLOG_LOOP_CAP,
    BACKLOG_NOTES_PATH,
    BACKLOG_PLAN_CMD_NAME,
    BACKLOG_RETRO_DIR,
    BACKLOG_RETRO_NUMBERS_FILE,
    DONE,
    EV_REPORT,
    LANDING_STEPS,
    ORCH_LOG,
    WORK_DIR,
)

NOW = datetime(2026, 12, 25, 10, 0, 0, tzinfo=UTC)
BATCH = "backlog-auto-20261225-100000"
PROJECT = "proj"


@dataclass
class FakeGit:
    """The checkout of the project: its branch state and the finish steps, recorded."""

    dirty: bool = False
    current: str = "main"
    release: str = "main"
    parks: int = 0
    updates: int = 0
    unmerged: tuple[str, ...] = ()  # the work branches with work the release branch lacks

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

    def has_unmerged(self, work: str) -> bool:
        return work in self.unmerged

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
        with log_path.open("a", encoding="utf-8") as live_log:  # the real command port appends its output to the live log too
            live_log.write(f"ran {args[0]}\n")
        if BACKLOG_PLAN_CMD_NAME in args:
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


def _no_refusal() -> str:
    return ""


def _settings(
    git: FakeGit,
    *,
    resume_max: int = 3,
    retries: int = 0,
    batch_cap: int = BACKLOG_LOOP_CAP,
    gh_refusal: Callable[[], str] = _no_refusal,
) -> WakeSettings:
    return WakeSettings(
        git=git,
        launcher=None,
        replans=1,
        retries=retries,
        resume_max=resume_max,
        block_files=lambda _batch: (),
        retro_command=lambda _batch: ("never-run",),
        pause_command="cs-backlog pause",
        message_limit=4096,
        batch_cap=batch_cap,
        gh_refusal=gh_refusal,
        store=lambda folder: backlog_store(folder, {}),
    )


def _store(repo: Path, batch: str | None = None) -> BacklogStore:
    return BacklogStore(repo / BACKLOG_NOTES_PATH, PROJECT, batch)


def _project(tmp_path: Path) -> Path:
    repo = tmp_path / PROJECT
    (repo / ".notes").mkdir(parents=True)
    return repo


def _batch_dir(repo: Path) -> Path:
    return next(path for path in (repo / WORK_DIR).iterdir() if path.name.startswith(BACKLOG_BATCH_PREFIX))


def _land(repo: Path) -> None:
    """Write the landing step of the driver into the batch's orch log, the way a real driver run does."""
    stage = _batch_dir(repo)
    (stage / ORCH_LOG).write_text(json.dumps({"ev": EV_REPORT, "task": LANDING_STEPS[0], "verdict": DONE}) + "\n", encoding="utf-8")
    _write_numbers(stage)


def _write_numbers(stage: Path) -> None:
    """The retro numbers file with no signal line: the retro then runs no command and no session."""
    numbers = stage / BACKLOG_RETRO_DIR / BACKLOG_RETRO_NUMBERS_FILE
    numbers.parent.mkdir(parents=True, exist_ok=True)
    numbers.write_text("", encoding="utf-8")


def _open_batch(repo: Path, store: BacklogStore, phase: str, resumes: int = 0) -> None:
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


def _add(store: BacklogStore, problem: str) -> str:
    return store.add("bug", problem, "fixed").id
