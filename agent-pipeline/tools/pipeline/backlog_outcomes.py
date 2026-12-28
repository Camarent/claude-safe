"""The per-entry outcomes of a finished batch, for its end message. Reads the batch folder only."""

import re
from pathlib import Path

from .backlog_file import parse_line
from .backlog_finish import FinishResult
from .backlog_message import BLOCKED, CLOSED, LEFT, Outcome
from .backlog_state import BatchState
from .configuration import BACKLOG_BATCH_ENTRIES_FILE, BACKLOG_BATCH_FEEDBACK_DIR, BACKLOG_PHASE_SYNCED, PHASES_DIR, TASKS_FILE

TASK_LINE = re.compile(r"^- (task-\S+) (.+?)(?: - |$)")  # a TASKS.md task line: its id, then its title up to the metadata


def _landed_titles(tasks: str, entry_id: str) -> tuple[str, ...]:
    """The titles of the TASKS.md task lines whose title names the entry id as a whole word, in file order. The metadata after the title does not count."""
    named = re.compile(rf"\b{re.escape(entry_id)}\b")
    return tuple(match.group(2) for line in tasks.splitlines() if (match := TASK_LINE.match(line)) and named.search(match.group(2)))


def _task_lists(folder: Path) -> str:
    """-> the text of the batch's TASKS.md, then of each phase's TASKS.md in phase name order; a phase-less batch has only the first."""
    files = [folder / TASKS_FILE, *sorted((folder / PHASES_DIR).glob(f"*/{TASKS_FILE}"))]
    return "\n".join(path.read_text(encoding="utf-8") for path in files if path.is_file())


def outcomes(folder: Path, batch: BatchState, finish: FinishResult) -> tuple[Outcome, ...]:
    """One outcome per entry of the batch, read from its feedback file: closed ids of a synced batch, blocked ids of a given-up one, the rest left. A closed entry gets the titles of the task lines that name it, or its done sentence when no line does."""
    feedback = folder / BACKLOG_BATCH_FEEDBACK_DIR / BACKLOG_BATCH_ENTRIES_FILE
    entries = [parsed for line in feedback.read_text(encoding="utf-8").splitlines() if (parsed := parse_line(line)) is not None]
    tasks = _task_lists(folder)
    found = []
    for entry in entries:
        if entry.id in finish.ids and finish.phase == BACKLOG_PHASE_SYNCED:
            found.append(Outcome(entry=entry, status=CLOSED, reason="", landed=_landed_titles(tasks, entry.id) or (entry.done,)))
        elif entry.id in finish.ids:
            found.append(Outcome(entry=entry, status=BLOCKED, reason=batch.note, landed=()))
        else:
            found.append(Outcome(entry=entry, status=LEFT, reason=finish.reason, landed=()))
    return tuple(found)
