"""Finish a batch of the backlog.md loop. A landed batch: update the release branch, sync ~/.claude, list the stale files, then close the batch ids. A given-up batch: block its ids, then park the checkout. Both repeat safely: a second call after a reboot gives the same end state. Contract: docs/modules/backlog.md (C4, C6)."""

from collections.abc import Callable, Collection
from dataclasses import dataclass, replace
from pathlib import Path

from .audit_intake import file_open_nits
from .backlog_file import BacklogStore, fit_text
from .backlog_ports import LoopPorts
from .backlog_state import BatchState, LoopState
from .configuration import (
    BACKLOG_LIST_STALE_CMD,
    BACKLOG_LIST_STALE_EXIT,
    BACKLOG_LIST_STALE_LOG_FILE,
    BACKLOG_PHASE_LANDED,
    BACKLOG_PHASE_SYNCED,
    BACKLOG_PROBLEM_MAX,
    BACKLOG_SYNC_CMD,
    BACKLOG_SYNC_LOG_FILE,
    WORK_DIR,
)
from .webskip import unexamined, unmet

Update = Callable[[], str]  # fast-forwards the release branch; gives "" or the reason
Park = Callable[[], str]  # saves the leftover changes and leaves the checkout on the release branch; gives "" or the reason


@dataclass(frozen=True, slots=True)
class FinishResult:
    """The end of one finish call: the phase the batch is in, the reason it did not finish ("" when it did), the stale files a sync left, the ids it closed or blocked, a note on a skipped step,
    (id, reason) of each landed entry that stays blocked in the backlog, and the same of each that is not met and stays open."""

    phase: str
    reason: str
    stale: tuple[str, ...] = ()
    ids: tuple[str, ...] = ()
    note: str = ""
    kept: tuple[tuple[str, str], ...] = ()
    unmet: tuple[tuple[str, str], ...] = ()


def _present(store: BacklogStore, ids: Collection[str]) -> list[str]:
    """-> the ids of `ids` that the backlog file still holds, open or blocked, in their order. An id already gone is left out."""
    held = {entry.id for entry in store.entries(include_blocked=True)}
    return [entry_id for entry_id in ids if entry_id in held]


def _sync_and_list(ports: LoopPorts, state: LoopState, repo: Path, release: str) -> tuple[str, tuple[str, ...], str]:
    """Run the sync of ~/.claude from `release`, then list its stale files. -> (reason, stale files, note). The sync is skipped, with a note, when the project has no sync script."""
    sync_cmd = BACKLOG_SYNC_CMD.split()
    if not (repo / sync_cmd[0]).is_file():
        return "", (), f"no sync script {sync_cmd[0]} in {repo}: sync skipped"
    sync_log = state.folder / BACKLOG_SYNC_LOG_FILE
    code = ports.command([*sync_cmd, release], repo, None, sync_log)
    if code != 0:
        return f"sync failed: exit {code}, see {sync_log}", (), ""
    stale_log = state.folder / BACKLOG_LIST_STALE_LOG_FILE
    stale_log.unlink(missing_ok=True)  # the command log is appended to, and every line of this one is read as a stale file
    code = ports.command([*BACKLOG_LIST_STALE_CMD.split(), release], repo, None, stale_log)
    if code == 0:
        return "", (), ""
    if code != BACKLOG_LIST_STALE_EXIT:
        return f"sync failed: list-stale exit {code}, see {stale_log}", (), ""
    stale = tuple(line for line in stale_log.read_text(encoding="utf-8").splitlines() if line.strip())
    return "", stale, ""


def finish_landed(
    batch: BatchState,
    state: LoopState,
    store: BacklogStore,
    ports: LoopPorts,
    repo: Path,
    release: str,
    resume_max: int,
    update: Update,
) -> FinishResult:
    """Finish a landed batch: update the release branch, sync, list the stale files, save phase synced, close the batch ids.
    A failed update or sync keeps phase landed and gives the reason, so the next wake tries again. Past `resume_max` resumes the ids are closed anyway and the reason says the sync failed."""
    state.save_batch(batch)  # the phase and counters are saved before the action
    failure = update()
    stale: tuple[str, ...] = ()
    note = ""
    if failure:
        failure = f"sync failed: update: {failure}"  # the update is the first step of the sync, so its failure says so
    else:
        failure, stale, note = _sync_and_list(ports, state, repo, release)
    if failure and batch.resumes <= resume_max:
        return FinishResult(phase=BACKLOG_PHASE_LANDED, reason=failure)
    state.save_batch(replace(batch, phase=BACKLOG_PHASE_SYNCED))
    return replace(settle_ids(store, batch, repo), reason=failure, stale=stale, note=note)


def settle_ids(store: BacklogStore, batch: BatchState, repo: Path) -> FinishResult:
    """Close the ids of the synced `batch`, without those nobody could examine and those an examiner found not met. Repeats safely. -> its end."""
    kept, open_ones = kept_open(repo, batch), unmet_entries(repo, batch)
    present = _present(store, batch.ids)
    for entry_id in present:
        if entry_id in open_ones:
            store.note_unmet(entry_id, batch.batch, open_ones[entry_id])
        elif entry_id in kept:
            store.block(entry_id, kept[entry_id])
        else:
            store.close(entry_id)
    return FinishResult(phase=BACKLOG_PHASE_SYNCED, reason="", ids=tuple(present), kept=tuple(kept.items()), unmet=tuple(open_ones.items()))


def unmet_entries(repo: Path, batch: BatchState) -> dict[str, str]:
    """-> {id: its open findings} of the entries of the landed `batch` that the newest examiner found not met: they are never closed."""
    found = unmet(str(repo / WORK_DIR / batch.batch))
    return {entry_id: fit_text(found[entry_id], BACKLOG_PROBLEM_MAX) for entry_id in batch.ids if entry_id in found}


def kept_open(repo: Path, batch: BatchState) -> dict[str, str]:
    """-> {id: reason} of the entries of the landed `batch` nobody could examine: they stay in the backlog, blocked, for a person to
    check."""
    found = unexamined(str(repo / WORK_DIR / batch.batch))
    return {entry_id: fit_text(found[entry_id], BACKLOG_PROBLEM_MAX) for entry_id in batch.ids if entry_id in found}


def finish_given_up(batch: BatchState, state: LoopState, store: BacklogStore, repo: Path, park: Park) -> FinishResult:
    """Finish a batch that gave up: block every batch id with the note of the batch, then park the checkout (`park`). The ids stay blocked when park gives a reason, and the reason is in the result. The branch is kept."""
    state.save_batch(batch)  # the phase and counters are saved before the action
    reason = fit_text(batch.note or batch.phase, BACKLOG_PROBLEM_MAX)  # a check with a field separator must not raise when blocked
    blocked = _present(store, batch.ids)
    for entry_id in blocked:
        store.block(entry_id, reason)
    file_open_nits(str(repo), batch.batch, BacklogStore(store.path, repo.name, batch.batch))  # the driver files them only when it stops on a block
    failure = park()
    return FinishResult(phase=batch.phase, reason=failure, ids=tuple(blocked))
