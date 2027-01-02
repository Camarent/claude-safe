"""The backlog entries of a feature: which entry a task closes, and the text that carries it into a brief.

A feature made from backlog entries keeps them in its feedback file (backlog_batch), any other one in the same file made from its
request (request_entries). A feature without that file has no entries: every function here then gives nothing."""

import os
import re
from collections.abc import Iterable

from .backlog_file import Entry, parse_line, render_line
from .configuration import BACKLOG_BATCH_ENTRIES_FILE, BACKLOG_BATCH_FEEDBACK_DIR, PHASES_DIR, WORK_DIR
from .configuration.entry_flow import ENTRY_HEADER, ENTRY_ID_PATTERN, EXAM_LATER_SUFFIXES, EXAMINER_STEP_PREFIX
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


def feature_folders(feature_dir: str) -> list[str]:
    """-> the plan folders of the feature in FEATURE_DIR: its own and those of its phases, in order."""
    phases = os.path.join(feature_dir, PHASES_DIR)
    return [feature_dir, *(os.path.join(phases, name) for name in (sorted(os.listdir(phases)) if os.path.isdir(phases) else ()))]


def last_phase(stage: str) -> bool:
    """-> True for a plain stage (its name or folder) and for the finish phase of a feature: every task of the feature is merged there."""
    head, sep, _ = stage.rpartition(f"/{PHASES_DIR}/")
    return not (head and sep) or is_finish_dir(stage.rsplit("/", 1)[-1])


def examiner_count(stage_dir: str) -> int:
    """-> the most examiner sessions of the stage in STAGE_DIR: a first look per entry and one after each fix round; 0 before the last phase."""
    return (1 + len(EXAM_LATER_SUFFIXES)) * len(folder_entries(feature_of_stage_dir(stage_dir))) if last_phase(stage_dir) else 0


def entry_of_step(step_id: str) -> str:
    """-> the entry id an examiner step judges (`audit-exam-L7-2` -> L7); "" for any other step, also one that names no entry id (a log of an older version)."""
    if not step_id.startswith(EXAMINER_STEP_PREFIX):
        return ""
    name = step_id.removeprefix(EXAMINER_STEP_PREFIX).split("-", 1)[0]
    return name if _ID_RE.fullmatch(name) else ""


def look_before(step_id: str) -> str:
    """-> the look whose findings examiner step STEP_ID follows up (`audit-exam-L7-3` -> `audit-exam-L7-2` -> `audit-exam-L7`); "" for a first look."""
    first = f"{EXAMINER_STEP_PREFIX}{entry_of_step(step_id)}"
    chain = ["", first, *(first + suffix for suffix in EXAM_LATER_SUFFIXES)]
    return chain[chain.index(step_id) - 1] if step_id in chain[1:] else ""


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
