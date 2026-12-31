"""The backlog entries of a feature: which entry a task closes, and the text that carries it into a brief.

A feature made from backlog entries keeps them in its feedback file (backlog_batch), any other one in the same file made from its
request (request_entries). A feature without that file has no entries: every function here then gives nothing."""

import os
import re
from collections.abc import Iterable

from .backlog_file import Entry, parse_line, render_line
from .configuration import BACKLOG_BATCH_ENTRIES_FILE, BACKLOG_BATCH_FEEDBACK_DIR, PHASES_DIR, WORK_DIR
from .configuration.entry_flow import ENTRY_HEADER, ENTRY_ID_PATTERN, EXAMINER_STEP_PREFIX
from .nits_store import split_stage
from .plan_files import is_finish_dir
from .task_text import field
from .util import read_text

_ID_RE = re.compile(ENTRY_ID_PATTERN)


def feature_folder(root: str, stage: str) -> str:
    """-> the work folder of the feature of STAGE (a phase stage gives the folder of its feature)."""
    return os.path.join(os.path.abspath(root), WORK_DIR, split_stage(stage)[0])


def folder_entries(feature_dir: str) -> list[Entry]:
    """-> the backlog entries of the feature in FEATURE_DIR, in file order; [] when it was not made from entries."""
    text = read_text(os.path.join(feature_dir, BACKLOG_BATCH_FEEDBACK_DIR, BACKLOG_BATCH_ENTRIES_FILE))
    return [entry for line in text.splitlines() if (entry := parse_line(line)) is not None]


def stage_entries(root: str, stage: str) -> list[Entry]:
    """-> the backlog entries of the feature of STAGE."""
    return folder_entries(feature_folder(root, stage))


def feature_of_stage_dir(stage_dir: str) -> str:
    """-> the feature folder of a stage folder path (`.work/F` or `.work/F/phases/NN-x`)."""
    head, sep, _ = os.path.abspath(stage_dir).partition(f"/{PHASES_DIR}/")
    return head if sep else os.path.abspath(stage_dir)


def last_phase(stage: str) -> bool:
    """-> True for a plain stage (its name or folder) and for the finish phase of a feature: every task of the feature is merged there."""
    head, sep, _ = stage.rpartition(f"/{PHASES_DIR}/")
    return not (head and sep) or is_finish_dir(stage.rsplit("/", 1)[-1])


def examiner_count(stage_dir: str) -> int:
    """-> the most examiner sessions of the stage in STAGE_DIR: a first and a second look per entry; 0 before the last phase."""
    return 2 * len(folder_entries(feature_of_stage_dir(stage_dir))) if last_phase(stage_dir) else 0


def entry_of_step(step_id: str) -> str:
    """-> the entry id an examiner step judges (`audit-exam-L7-2` -> L7); "" for any other step, also one that names no entry id (a log of an older version)."""
    if not step_id.startswith(EXAMINER_STEP_PREFIX):
        return ""
    name = step_id.removeprefix(EXAMINER_STEP_PREFIX).split("-", 1)[0]
    return name if _ID_RE.fullmatch(name) else ""


def entries_of_text(entries: Iterable[Entry], text: str) -> list[Entry]:
    """-> the ENTRIES a task file TEXT closes: the ids of its `Entry:` header, else those of its title line, else the only entry of the feature.
    A word of the title that looks like an id but is no entry (`L2 cache`) does not count."""
    entries = list(entries)
    title = text.lstrip().split("\n", 1)[0]
    named = set(_ID_RE.findall(" ".join(field(text, ENTRY_HEADER)))) or set(_ID_RE.findall(title)) & {e.id for e in entries}
    return [e for e in entries if e.id in named] if named else entries if len(entries) == 1 else []


def task_entries(root: str, stage: str, task_id: str) -> list[Entry]:
    """-> the entries task TASK_ID of STAGE closes."""
    return entries_of_text(stage_entries(root, stage), read_text(os.path.join(os.path.abspath(root), WORK_DIR, stage, f"{task_id}.md")))


def entries_text(entries: Iterable[Entry]) -> str:
    """-> the line of each entry, unchanged."""
    return "\n".join(map(render_line, entries))


def task_note(root: str, stage: str, task_id: str, use: str) -> str:
    """-> the brief text with the entries of a task, after the sentence USE that says what they are for; "" when it has none."""
    entries = task_entries(root, stage, task_id)
    return f"\n{use}\n{entries_text(entries)}\n" if entries else ""


DEV_USE = (
    "Backlog entry of this task: the owner's own words, which the task file serves. Build what the entry asks for; when the task file misses or "
    "contradicts it, say so in your report (ESCALATE when it changes what you build):"
)
REVIEW_USE = (
    "Backlog entry of this task: judge the diff against the entry too, not only against the Done lines. A diff that meets the Done lines and leaves "
    "the entry's own case broken is a FAIL:"
)
