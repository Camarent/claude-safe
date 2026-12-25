"""The batch folder of the later-loop: its name, its feedback file of open entries, its prompt, and the plan gaps added to the prompt. Contract: docs/modules/later.md (C1)."""

from collections.abc import Collection, Sequence
from datetime import datetime
from pathlib import Path

from .configuration import (
    GAPS_FILE,
    LATER_BATCH_ENTRIES_FILE,
    LATER_BATCH_FEEDBACK_DIR,
    LATER_BATCH_GAPS_HEADING,
    LATER_BATCH_PREFIX,
    LATER_BATCH_PROMPT,
    LATER_BATCH_PROMPT_FILE,
    LATER_BATCH_TIME_FORMAT,
)
from .later_file import Entry, render_line
from .util import write_text


class LaterBatchError(ValueError):
    """A batch folder step refused: a file the step needs is missing."""


def batch_name(now: datetime, taken: Collection[str] = ()) -> str:
    """Return the batch folder name for `now`: the batch prefix, the time, and a number suffix when `taken` holds the name."""
    base = f"{LATER_BATCH_PREFIX}-{now.strftime(LATER_BATCH_TIME_FORMAT)}"
    name = base
    number = 1
    while name in taken:
        number += 1
        name = f"{base}-{number}"
    return name


def write_batch(folder: Path, entries: Sequence[Entry]) -> None:
    """Write the open entries (blocked ones are left out) to the feedback file, and the batch prompt that cites it."""
    open_entries = [entry for entry in entries if entry.blocked is None]
    feedback = folder / LATER_BATCH_FEEDBACK_DIR / LATER_BATCH_ENTRIES_FILE
    text = "".join(f"{render_line(entry)}\n" for entry in open_entries)
    write_text(feedback, text)
    cited = f"{LATER_BATCH_FEEDBACK_DIR}/{LATER_BATCH_ENTRIES_FILE}"
    write_text(folder / LATER_BATCH_PROMPT_FILE, LATER_BATCH_PROMPT.format(entries=cited) + "\n")


def add_gaps(folder: Path) -> None:
    """Append the gaps file of the batch folder to its prompt under one heading. A second call with the same gaps changes nothing."""
    gaps_path = folder / GAPS_FILE
    if not gaps_path.is_file():
        raise LaterBatchError(f"gaps file {gaps_path} is missing: the plan run left no gaps to add to the batch prompt")
    gaps = gaps_path.read_text(encoding="utf-8").strip()
    prompt_path = folder / LATER_BATCH_PROMPT_FILE
    prompt = prompt_path.read_text(encoding="utf-8")
    kept = prompt.split(LATER_BATCH_GAPS_HEADING, 1)[0].rstrip()
    updated = f"{kept}\n\n{LATER_BATCH_GAPS_HEADING}\n\n{gaps}\n"
    if updated != prompt:
        write_text(prompt_path, updated)
