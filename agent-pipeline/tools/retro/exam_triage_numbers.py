"""How the class a script gives a backlog entry before its examination (deep or light) compares with what the examiner found, over all stored stages.

Nothing is skipped by class yet: these numbers are what the owner decides on."""

import glob
import os
from collections.abc import Iterable
from dataclasses import dataclass

from pipeline.configuration import EV_REPORT, FIXES, ORCH_LOG, PHASES_DIR
from pipeline.configuration.entry_flow import EXAM_LATER_SUFFIXES, EXAMINER_STEP_PREFIX
from pipeline.configuration.exam_batches import EXAM_TRIAGE_KEY, TRIAGE_CLASS, TRIAGE_DEEP, TRIAGE_ENOUGH, TRIAGE_FACTS, TRIAGE_LIGHT
from pipeline.configuration.verdicts import EXAMINER
from pipeline.feature_entries import entry_of_step
from pipeline.util import read_jsonl


@dataclass(frozen=True, slots=True)
class Examined:
    """One entry that a stage examined: the triage row of its first look (None in a stage before triage) and the verdicts of that look, a repeat of it
    included."""

    stage: str
    entry: str
    row: dict | None
    verdicts: tuple[str, ...]

    @property
    def blocking(self) -> bool:
        """-> True when the first look, or a repeat of it, had a finding that opens a fix round."""
        return FIXES in self.verdicts


def _first_look(event: dict) -> bool:
    step = str(event.get("task"))
    return event.get("ev") == EV_REPORT and event.get("role") == EXAMINER and step.startswith(EXAMINER_STEP_PREFIX) and not step.endswith(EXAM_LATER_SUFFIXES)


def examined(work: str) -> list[Examined]:
    """-> the entries that the stages below the folder WORK examined, phases included, in the order of their folders."""
    logs = [path for form in (("*",), ("*", PHASES_DIR, "*")) for path in glob.glob(os.path.join(glob.escape(work), *form, ORCH_LOG))]
    found = []
    for log in sorted(logs):
        looks: dict[str, list[dict]] = {}
        for event in filter(_first_look, read_jsonl(log, quiet=True, errors="replace")):
            looks.setdefault(event["task"], []).append(event)
        stage = os.path.relpath(os.path.dirname(log), work)
        for step, events in looks.items():
            row = next((e[EXAM_TRIAGE_KEY] for e in events if e.get(EXAM_TRIAGE_KEY)), None)
            found.append(Examined(stage, entry_of_step(step), row, tuple(str(e.get("verdict")) for e in events)))
    return found


def _per_class(known: list[tuple[Examined, dict]]) -> list[str]:
    lines = []
    for name in (TRIAGE_LIGHT, TRIAGE_DEEP):
        mine = [r for r, row in known if row[TRIAGE_CLASS] == name]
        lines.append(f"{name}: {len(mine)} entries, {sum(r.blocking for r in mine)} with a blocking finding")
    return lines + [f"  light and blocking: {r.entry} in {r.stage}" for r, row in known if row[TRIAGE_CLASS] == TRIAGE_LIGHT and r.blocking]


def _per_fact(known: list[tuple[Examined, dict]]) -> list[str]:
    results: dict[str, list[bool]] = {}
    for r, row in known:
        for fact in row[TRIAGE_FACTS]:
            results.setdefault(fact, []).append(r.blocking)
    return [f"  fact `{fact}`: {len(hits)} entries, {sum(hits)} blocking" for fact, hits in sorted(results.items())]


def render(rows: Iterable[Examined]) -> str:
    """-> ROWS per class, the light entries with a blocking finding by name, and how many entries are still to come before the owner decides."""
    rows = list(rows)
    known = [(r, r.row) for r in rows if r.row]
    lines = _per_class(known) + _per_fact(known)
    if len(known) < len(rows):
        lines.append(f"without a class (examined before triage): {len(rows) - len(known)} entries, {sum(r.blocking for r in rows if not r.row)} blocking")
    left = TRIAGE_ENOUGH - len(known)
    lines.append(f"{left} more entries before the class can be judged" if left > 0 else "enough entries to judge the class")
    return "\n".join(lines)
