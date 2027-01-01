"""The brief text with the backlog entry of a task. When other tasks of the feature carry parts of that entry, the text names them: each task builds and
answers for its own part only. The examiner judges the whole entry at the end."""

import contextlib
import os
from pathlib import Path

from . import worktree_marks
from .configuration import PHASES_DIR
from .configuration.entry_flow import (
    ENTRY_DEV_USE,
    ENTRY_PART_MERGED,
    ENTRY_PART_OTHER,
    ENTRY_PARTS_HEAD,
    ENTRY_PARTS_LEFT_OUT,
    ENTRY_PARTS_MAX,
    ENTRY_REVIEW_USE,
    ENTRY_SPLIT_DEV_USE,
    ENTRY_SPLIT_REVIEW_USE,
)
from .configuration.verdicts import DEV
from .feature_entries import entries_of_text, entries_text, feature_folder, folder_entries, task_entries
from .plan_files import read_entries
from .util import read_text

_USES = {True: (ENTRY_DEV_USE, ENTRY_SPLIT_DEV_USE), False: (ENTRY_REVIEW_USE, ENTRY_SPLIT_REVIEW_USE)}  # by "is a dev": (whole entry, split entry)


def _merged(root: str, stage: str) -> list[str]:
    """-> the tasks recorded as merged into the branch of STAGE; [] when the record cannot be read: the brief then calls none merged."""
    with contextlib.suppress(RuntimeError):
        return worktree_marks.recorded_merged(root, stage)
    return []


def other_parts(root: str, stage: str, task_id: str) -> list[str]:
    """-> one line for each other task of the feature of STAGE that closes an entry of TASK_ID, with its title and whether its work is merged: the tasks
    of STAGE first, then those of the other phases in order."""
    feature = Path(feature_folder(root, stage))
    entries, mine = folder_entries(str(feature)), {e.id for e in task_entries(root, stage, task_id)}
    own = feature.parent / stage
    lines = []
    for folder in dict.fromkeys([own, feature, *sorted((feature / PHASES_DIR).glob("*/"))]):
        merged = _merged(root, str(folder.relative_to(feature.parent)))
        for row in read_entries(str(folder)):
            tid = row["id"]
            text = read_text(str(folder / f"{tid}.md")) or f"# {tid}: {row['title']}"  # the file of a finished phase may be gone
            if (folder, tid) == (own, task_id) or mine.isdisjoint(e.id for e in entries_of_text(entries, text)):
                continue
            name = tid if folder == own else os.path.join(folder.name, tid)
            lines.append(f"- {name} ({ENTRY_PART_MERGED if tid in merged else ENTRY_PART_OTHER}): {row['title']}")
    return lines


def entry_note(root: str, stage: str, task_id: str, role: str) -> str:
    """-> the brief text with the entries of TASK_ID for a dev or a reviewer (ROLE); "" when it has none."""
    entries = task_entries(root, stage, task_id)
    if not entries:
        return ""
    whole, split = _USES[role == DEV]
    parts = other_parts(root, stage, task_id)
    if not parts:
        return f"\n{whole}\n{entries_text(entries)}\n"
    left = len(parts) - ENTRY_PARTS_MAX
    listed = [*parts[:ENTRY_PARTS_MAX], *([ENTRY_PARTS_LEFT_OUT.format(count=left)] if left > 0 else [])]
    return "\n".join(["", split, entries_text(entries), ENTRY_PARTS_HEAD, *listed, ""])
