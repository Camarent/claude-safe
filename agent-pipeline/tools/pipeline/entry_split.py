"""The brief text with the backlog entry of a task. When other tasks of the feature carry parts of that entry, the text names them: each task builds and
answers for its own part only. The examiner judges the whole entry at the end."""

import contextlib
import os
import re
from pathlib import Path

from . import merged_tests, worktree_base, worktree_marks
from .configuration import PHASES_DIR
from .configuration.entry_flow import (
    ENTRY_DEV_USE,
    ENTRY_HEADER,
    ENTRY_ID_PATTERN,
    ENTRY_PART_DONE_CHARS,
    ENTRY_PART_ELSEWHERE,
    ENTRY_PART_MERGED,
    ENTRY_PART_OTHER,
    ENTRY_PARTS_HEAD,
    ENTRY_PARTS_LEFT_OUT,
    ENTRY_PARTS_MAX,
    ENTRY_REVIEW_USE,
    ENTRY_SPLIT_DEV_USE,
    ENTRY_SPLIT_REVIEW_USE,
    EXCUSED_DEV_ASK,
    EXCUSED_REVIEW_ASK,
)
from .configuration.verdicts import DEV
from .feature_entries import entries_text, feature_folder, task_entries
from .plan_files import read_entries
from .task_text import done_block, field
from .util import read_text

_ID_RE = re.compile(ENTRY_ID_PATTERN)
_USES = {True: (ENTRY_DEV_USE, ENTRY_SPLIT_DEV_USE), False: (ENTRY_REVIEW_USE, ENTRY_SPLIT_REVIEW_USE)}  # by "is a dev": (whole entry, split entry)


def _merged(root: str, stage: str) -> list[str]:
    """-> the tasks recorded as merged into the branch of STAGE; [] when the record cannot be read: the brief then calls none merged."""
    with contextlib.suppress(RuntimeError):
        return worktree_marks.recorded_merged(root, stage)
    return []


def _named(text: str) -> set[str]:
    """-> the entry ids a task file TEXT names itself: in its `Entry:` header, else in its title line and its Done text. The only entry of a feature is not
    given to a task that does not name it (entries_of_text does that): a docs task of such a feature would be listed as a carrier of the entry."""
    title = text.lstrip().split("\n", 1)[0]
    return set(_ID_RE.findall(" ".join(field(text, ENTRY_HEADER))) or _ID_RE.findall(" ".join([title, *done_block(text)])))


def _done(text: str) -> str:
    """-> the Done text of a task file on one line for the list, cut at ENTRY_PART_DONE_CHARS; "" when it has none."""
    done = " ".join(" ".join(done_block(text)).split())
    return f"; Done: {done[:ENTRY_PART_DONE_CHARS]}{'...' if len(done) > ENTRY_PART_DONE_CHARS else ''}" if done else ""


def _checkout(root: str, stage: str, task_id: str) -> str:
    """-> the job worktree of TASK_ID, or the checkout of the project when it has none."""
    _cfg, repo, job, _branch = worktree_base.layout(root, stage, task_id)
    return job if os.path.isdir(job) else repo


def other_parts(root: str, stage: str, task_id: str) -> list[str]:
    """-> one line for each other task of the feature of STAGE that names an entry of TASK_ID, with its title, its Done text and whether its work is in the
    code TASK_ID works on: the tasks of STAGE first, then those of the other phases in order."""
    feature = Path(feature_folder(root, stage))
    mine, checkout = {e.id for e in task_entries(root, stage, task_id)}, _checkout(root, stage, task_id)
    own = feature.parent / stage
    lines = []
    for folder in dict.fromkeys([own, feature, *sorted((feature / PHASES_DIR).glob("*/"))]):
        folder_stage = str(folder.relative_to(feature.parent))
        merged = _merged(root, folder_stage)
        for row in read_entries(str(folder)):
            tid = row["id"]
            text = read_text(str(folder / f"{tid}.md")) or f"# {tid}: {row['title']}"  # the file of a finished phase may be gone
            if (folder, tid) == (own, task_id) or mine.isdisjoint(_named(text)):
                continue
            state = ENTRY_PART_OTHER
            if tid in merged:
                state = ENTRY_PART_MERGED if merged_tests.in_checkout(root, folder_stage, tid, checkout) else ENTRY_PART_ELSEWHERE
            name = tid if folder == own else os.path.join(folder.name, tid)
            lines.append(f"- {name} ({state}): {row['title']}{_done(text)}")
    return lines


def entry_note(root: str, stage: str, task_id: str, role: str) -> str:
    """-> the brief text with the entries of TASK_ID for a dev or a reviewer (ROLE); "" when it has none."""
    entries = task_entries(root, stage, task_id)
    if not entries:
        return ""
    whole, split = _USES[role == DEV]
    ask = (EXCUSED_DEV_ASK if role == DEV else EXCUSED_REVIEW_ASK).strip()
    parts = other_parts(root, stage, task_id)
    if not parts:
        return f"\n{whole}\n{entries_text(entries)}\n{ask}\n"
    left = len(parts) - ENTRY_PARTS_MAX
    listed = [*parts[:ENTRY_PARTS_MAX], *([ENTRY_PARTS_LEFT_OUT.format(count=left)] if left > 0 else [])]
    return "\n".join(["", split, entries_text(entries), ENTRY_PARTS_HEAD, *listed, ask, ""])
