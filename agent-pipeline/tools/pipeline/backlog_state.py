"""The state files of the backlog.md loop: the open batch, the pause flag, the loop lock, the history, the last skip reason and the outbox. They sit in the loop state folder under the work folder of a repo. Each action rewrites one file, so repeating it is safe."""

import json
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from . import cli_wave_lock
from .configuration import (
    BACKLOG_LOOP_BATCH_FILE,
    BACKLOG_LOOP_HISTORY_FILE,
    BACKLOG_LOOP_LAST_SKIP_FILE,
    BACKLOG_LOOP_LOCK_FILE,
    BACKLOG_LOOP_OUTBOX_FILE,
    BACKLOG_LOOP_PAUSE_FILE,
    BACKLOG_LOOP_STATE_DIR,
    BACKLOG_LOOP_STATE_VERSION,
    WORK_DIR,
)
from .util import write_text


class BacklogStateError(ValueError):
    """A loop state file is damaged or of another version. The message names the file."""


@dataclass(frozen=True, slots=True)
class BatchState:
    """The open batch: its id, phase and tasks, and the counters the loop checks against its limits."""

    batch: str
    ids: tuple[str, ...]
    origins: tuple[str, ...]
    titles: tuple[str, ...]
    phase: str
    replans: int
    retries: int
    resumes: int
    started: str
    note: str


@dataclass(frozen=True, slots=True)
class HistoryRow:
    """One finished batch: its result, the ids it closed and its cost."""

    batch: str
    result: str
    ids: tuple[str, ...]
    self_fed: int
    cost: float
    chain_cost: float


def _load_object(path: Path, text: str) -> dict[str, Any]:
    """-> the JSON object in `text`; a damaged or non-object text raises BacklogStateError naming `path`."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError as err:
        raise BacklogStateError(f"{path}: damaged loop state, fix or remove the file by hand: {err}") from err
    if not isinstance(data, dict):
        raise BacklogStateError(f"{path}: loop state is not a JSON object, fix or remove the file by hand")
    return data


def _read_object(path: Path) -> dict[str, Any]:
    """-> the version-checked JSON object of the single-object state file `path`."""
    data = _load_object(path, path.read_text(encoding="utf-8"))
    version = data.get("version")
    if version != BACKLOG_LOOP_STATE_VERSION:
        raise BacklogStateError(f"{path}: loop state version {version!r} is not {BACKLOG_LOOP_STATE_VERSION}, fix or remove the file by hand")
    return data


def _write_object(path: Path, payload: dict[str, Any]) -> None:
    """Write `payload` as one JSON object, stamped with the state version. The write is atomic: a cut write leaves the old file."""
    write_text(path, json.dumps({"version": BACKLOG_LOOP_STATE_VERSION, **payload}) + "\n")


@dataclass(frozen=True, slots=True)
class LoopState:
    """The loop's state files of the repo at `repo`. Every method touches only its own file."""

    repo: Path

    @property
    def folder(self) -> Path:
        return self.repo / WORK_DIR / BACKLOG_LOOP_STATE_DIR

    def _file(self, name: str) -> Path:
        return self.folder / name

    def _make_folder(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)

    def save_batch(self, state: BatchState) -> None:
        self._make_folder()
        _write_object(self._file(BACKLOG_LOOP_BATCH_FILE), asdict(state))

    def load_batch(self) -> BatchState | None:
        """-> the open batch, or None when no batch is open."""
        path = self._file(BACKLOG_LOOP_BATCH_FILE)
        if not path.exists():
            return None
        data = _read_object(path)
        try:
            return BatchState(
                batch=data["batch"],
                ids=tuple(data["ids"]),
                origins=tuple(data["origins"]),
                titles=tuple(data["titles"]),
                phase=data["phase"],
                replans=data["replans"],
                retries=data["retries"],
                resumes=data["resumes"],
                started=data["started"],
                note=data["note"],
            )
        except (KeyError, TypeError) as err:
            raise BacklogStateError(f"{path}: batch state misses or mistypes a field, fix or remove the file by hand: {err}") from err

    def drop_batch(self) -> None:
        self._file(BACKLOG_LOOP_BATCH_FILE).unlink(missing_ok=True)

    def pause(self) -> None:
        self._make_folder()
        self._file(BACKLOG_LOOP_PAUSE_FILE).touch()

    def resume(self) -> None:
        self._file(BACKLOG_LOOP_PAUSE_FILE).unlink(missing_ok=True)

    def is_paused(self) -> bool:
        return self._file(BACKLOG_LOOP_PAUSE_FILE).exists()

    def take_lock(self) -> bool:
        """-> True when this process holds the loop lock. False when another holder has it."""
        self._make_folder()
        return cli_wave_lock.take_lock(str(self._file(BACKLOG_LOOP_LOCK_FILE)))

    def give_lock(self) -> None:
        cli_wave_lock.release_lock(str(self._file(BACKLOG_LOOP_LOCK_FILE)))

    def append_history(self, row: HistoryRow) -> None:
        self._make_folder()
        with self._file(BACKLOG_LOOP_HISTORY_FILE).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(row)) + "\n")

    def read_history(self) -> list[HistoryRow]:
        """-> the history rows, oldest first."""
        path = self._file(BACKLOG_LOOP_HISTORY_FILE)
        if not path.exists():
            return []
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line:
                continue
            data = _load_object(path, line)
            try:
                rows.append(
                    HistoryRow(
                        batch=data["batch"],
                        result=data["result"],
                        ids=tuple(data["ids"]),
                        self_fed=data["self_fed"],
                        cost=data["cost"],
                        chain_cost=data["chain_cost"],
                    )
                )
            except (KeyError, TypeError) as err:
                raise BacklogStateError(f"{path}: history row misses or mistypes a field, fix the file by hand: {err}") from err
        return rows

    def save_last_skip(self, reason: str) -> None:
        self._make_folder()
        _write_object(self._file(BACKLOG_LOOP_LAST_SKIP_FILE), {"reason": reason})

    def read_last_skip(self) -> str | None:
        """-> the reason the last wake skipped its run, or None when none is saved."""
        path = self._file(BACKLOG_LOOP_LAST_SKIP_FILE)
        if not path.exists():
            return None
        data = _read_object(path)
        if not isinstance(data.get("reason"), str):
            raise BacklogStateError(f"{path}: last skip misses its reason, fix or remove the file by hand")
        return data["reason"]

    def clear_last_skip(self) -> None:
        self._file(BACKLOG_LOOP_LAST_SKIP_FILE).unlink(missing_ok=True)

    def save_outbox(self, texts: Sequence[str]) -> None:
        """Replace the outbox with `texts`, oldest first."""
        self._make_folder()
        lines = "".join(json.dumps({"text": text}) + "\n" for text in texts)
        write_text(self._file(BACKLOG_LOOP_OUTBOX_FILE), lines)

    def read_outbox(self) -> list[str]:
        """-> the unsent texts, oldest first."""
        path = self._file(BACKLOG_LOOP_OUTBOX_FILE)
        if not path.exists():
            return []
        texts = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line:
                continue
            data = _load_object(path, line)
            try:
                texts.append(data["text"])
            except KeyError as err:
                raise BacklogStateError(f"{path}: outbox line misses its text, fix the file by hand: {err}") from err
        return texts

    def clear_outbox(self) -> None:
        self._file(BACKLOG_LOOP_OUTBOX_FILE).unlink(missing_ok=True)
