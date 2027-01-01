"""Behaviour a dev or a reviewer saw and left: the `excused` field of their reports.

Three faults of two batches were seen, called intended and lost in the text of a report. The field makes them data. A script blocks a DONE or a PASS when the
row itself names what it goes against, or when its words do: it shares its subject with a clause of the Done text or of the entry's done sentence and has the
opposite outcome there, or it is an exception to a clause that says every, never or only. What no script can judge goes to the examiner of the entry as a
fact (facts)."""

import os
import re
from collections.abc import Iterable

from .configuration import DONE, EV_REPORT, ORCH_LOG, PASS
from .configuration.entry_flow import (
    EXCUSED_ENTRY,
    EXCUSED_FACT,
    EXCUSED_FACTS_HEAD,
    EXCUSED_NONE,
    EXCUSED_OPPOSITES,
    EXCUSED_PARTIALS,
    EXCUSED_PLAIN,
    EXCUSED_SHARED_MIN,
    EXCUSED_TOTALS,
    EXCUSED_WINDOW,
)
from .configuration.status_marks import MARK_EXCUSED
from .configuration.verdicts import DEV, REVIEWER
from .feature_entries import entries_of_text, feature_folders, feature_of_stage_dir, folder_entries
from .plan_criteria import clauses, criteria, words
from .task_text import done_block
from .util import read_jsonl, read_text
from .verdicts import status_block

ENDS = {DEV: DONE, REVIEWER: PASS}  # the verdict of each role that a conflict blocks
_WAY_OUT = {
    DEV: "fix it, or report `ESCALATE: PLAN GAP` when the task text asks for it",
    REVIEWER: "make it a wrong finding with its file and line (FAIL), or a SPEC-CONFLICT when the task text asks for it",
}
_PARTIAL_RE = re.compile(EXCUSED_PARTIALS, re.I)
_OUTCOMES = frozenset(word for pair in EXCUSED_OPPOSITES for word in pair)
_SUBJECT_MIN = 4  # letters of a word that can say what a sentence is about


def _subject(found: Iterable[str]) -> set[str]:
    """-> the content words of the words FOUND, without their endings: what the sentence is about."""
    left = (word for word in found if len(word) >= _SUBJECT_MIN and word not in EXCUSED_PLAIN | _OUTCOMES | EXCUSED_TOTALS)
    return {re.sub(r"(?:ed|ing)$", "", word.removesuffix("s")) for word in left}


def _opposite(said: list[str], clause: list[str]) -> bool:
    """-> True when the behaviour SAID is about the same thing as CLAUSE and ends the other way."""
    turned = any((a in said and b in clause and b not in said) or (b in said and a in clause and a not in said) for a, b in EXCUSED_OPPOSITES)
    subject = _subject(clause)
    return turned and len(subject & _subject(said)) >= max(2, min(EXCUSED_SHARED_MIN, len(subject)))


def _exception(text: str, said: list[str], clause: list[str]) -> bool:
    """-> True when the behaviour SAID (its TEXT) is an exception to a clause that holds without one."""
    if not _PARTIAL_RE.search(text):
        return False
    near = (clause[max(0, i - EXCUSED_WINDOW) : i + EXCUSED_WINDOW + 1] for i, word in enumerate(clause) if word in EXCUSED_TOTALS)
    return any(len(_subject(part) & _subject(said)) >= EXCUSED_SHARED_MIN for part in near)


def against(row: dict, task_text: str, done_sentences: Iterable[str]) -> str:
    """-> what the excused behaviour ROW goes against: a clause of the Done text of TASK_TEXT or of the DONE_SENTENCES of its entries; "" when a script sees
    no conflict."""
    found = criteria(" ".join(done_block(task_text)))
    if row["against"] != EXCUSED_NONE:
        return "the entry" if row["against"] == EXCUSED_ENTRY else f"{row['against']}: {found.get(row['against'], '')}".rstrip(": ")
    said = words(row["does"])
    texts = [(label, clause) for label, text in found.items() for clause in clauses(text)] + [
        ("the entry", c) for text in done_sentences for c in clauses(text)
    ]
    return next((f"{name}: {c}" for name, c in texts if _opposite(said, words(c)) or _exception(row["does"], said, words(c))), "")


def fault(path: str, step: str, role: str, word: str, report: str) -> str:
    """-> why the REPORT of ROLE on task STEP with verdict WORD, about to be written to PATH, is refused: its field is missing, or a behaviour in it goes
    against the task or its entry; "" when it stands. A task without a backlog entry owes no field."""
    if ENDS.get(role) != word:
        return ""
    stage_dir = os.path.dirname(os.path.dirname(os.path.abspath(path)))
    text = read_text(os.path.join(stage_dir, f"{step}.md"))
    mine = entries_of_text(folder_entries(feature_of_stage_dir(stage_dir)), text) if step and text else []
    if not mine:
        return ""
    rows = (status_block(report) or {}).get(MARK_EXCUSED)
    if rows is None:
        return f'the field "{MARK_EXCUSED}" is missing: list each behaviour you saw and left, [] when there is none'
    hits = [(row["does"], hit) for row in rows if (hit := against(row, text, [e.done for e in mine]))]
    return "; ".join(f"the excused behaviour `{does}` goes against {hit}: {_WAY_OUT[role]}" for does, hit in hits)


def facts(feature_dir: str, entry: str) -> str:
    """-> the examiner brief text with each behaviour that a finished dev or review report on a task of ENTRY excused, in any phase of the feature; "" when
    there is none. A task whose file is gone counts too: nothing says which entry it was for."""
    entries, found = folder_entries(feature_dir), []
    for folder in feature_folders(feature_dir):
        for e in read_jsonl(os.path.join(folder, ORCH_LOG)):
            if e.get("ev") != EV_REPORT or ENDS.get(str(e.get("role"))) != e.get("verdict"):
                continue
            text = read_text(os.path.join(folder, f"{e.get('task')}.md"))
            if text and entry not in {x.id for x in entries_of_text(entries, text)}:
                continue
            found += [EXCUSED_FACT.format(**row) for row in (status_block(read_text(str(e.get("file") or ""))) or {}).get(MARK_EXCUSED, [])]
    return EXCUSED_FACTS_HEAD + "\n".join(dict.fromkeys(found)) + "\n" if found else ""
