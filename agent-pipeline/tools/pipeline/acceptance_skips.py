"""The phases the lead skipped, for the acceptance step: a checklist command that needs a file only a skipped phase would have made
is not run, and the reviewer of the MANUAL items is told which phases are out of scope. The Plan.md checklist itself stays as written."""

import os
import re
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from . import task_text
from .configuration import ACCEPTANCE_CMD_TAG, EV_SKIP, ORCH_LOG, PHASES_DIR, WORK_DIR
from .plan_files import paths_in
from .steps_history import history
from .util import read_jsonl, read_text

ACCEPTANCE_SKIPPED = "SKIPPED"  # acceptance.md status of a `cmd:` line that needs a file of a skipped phase (not run)


class SkippedPhase(NamedTuple):
    """A phase whose every task ends in a skip: its folder name, the note of the last skip, and the Predicted paths of its tasks."""

    name: str
    note: str
    paths: frozenset[str]


def _skip_note(evs: list[dict], tid: str) -> str | None:
    """-> the note of task TID's skip when a skip is its newest event ("" for a skip with no note), else None."""
    mine = history(evs, tid)
    return str(mine[-1].get("note") or "") if mine and mine[-1]["ev"] == EV_SKIP else None


def skipped_phases(workspace: str, feature: str) -> list[SkippedPhase]:
    """-> the phases of FEATURE that have tasks and whose every task was skipped, in folder order."""
    found = []
    for folder in sorted(Path(workspace, WORK_DIR, feature, PHASES_DIR).glob("*/")):
        tids = task_text.task_ids(str(folder))
        evs = read_jsonl(str(folder / ORCH_LOG))
        notes = [_skip_note(evs, tid) for tid in tids]
        if tids and all(n is not None for n in notes):
            paths = frozenset(p for tid in tids for p in paths_in(read_text(str(folder / f"{tid}.md"))))
            found.append(SkippedPhase(folder.name, notes[-1] or "", paths))
    return found


def _names(cmd: str, path: str) -> bool:
    """True when a word of the command CMD names the file PATH: its path, the end of that path (`test_x.py`, `tests/test_x.py`),
    or a longer path that ends with it."""
    words = [w.removeprefix("./") for w in re.findall(r"[\w./-]+", cmd)]
    return any(w and (w == path or path.endswith("/" + w) or w.endswith("/" + path)) for w in words)


def _missing_for(cmd: str, phases: list[SkippedPhase], root: str) -> tuple[str, str] | None:
    """-> (phase name, path) of the first file that CMD names, a phase of PHASES would have made, and ROOT lacks; None when CMD needs no such file."""
    return next(((ph.name, p) for ph in phases for p in sorted(ph.paths) if _names(cmd, p) and not os.path.exists(os.path.join(root, p))), None)


def split_items(items: list[tuple[str, str]], phases: list[SkippedPhase], root: str) -> tuple[list[tuple[str, str]], list[str]]:
    """-> (the checklist ITEMS to run in ROOT, one SKIPPED line per command left out because a phase of PHASES never made the file it names)."""
    kept, lines = [], []
    for tag, text in items:
        gap = _missing_for(text, phases, root) if tag == ACCEPTANCE_CMD_TAG else None
        if gap is None:
            kept.append((tag, text))
        else:
            lines.append(f"- {ACCEPTANCE_SKIPPED}: `{text}`: {gap[1]} belongs to phase {gap[0]}, whose tasks were all skipped")
    return kept, lines


def in_scope(reviewer: Callable[[str], str] | None, phases: list[SkippedPhase]) -> Callable[[str], str] | None:
    """-> REVIEWER with the scope note of PHASES in front of every brief; REVIEWER itself when there is none or no phase was skipped."""
    note = scope_note(phases)
    if reviewer is None or not note:
        return reviewer
    ask = reviewer
    return lambda brief: ask(note + brief)


def scope_note(phases: list[SkippedPhase]) -> str:
    """-> the reviewer brief text that puts the work of PHASES out of scope; "" when no phase was skipped."""
    if not phases:
        return ""
    named = "; ".join(f"{ph.name} ({ph.note or 'no reason given'})" for ph in phases)
    return (
        f"The lead skipped every task of these phases: {named}. Their work is out of scope: judge each item without it, "
        "and give no FAIL for work only they would have done.\n"
    )
