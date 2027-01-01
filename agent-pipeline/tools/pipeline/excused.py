"""Behaviour a dev or a reviewer saw and left: the `excused` field of their reports.

Three faults of two batches were seen, called intended and lost in the text of a report. The field makes them data. `cs-report write` refuses a DONE or a
PASS without the field, and one whose row itself names what it goes against. Every other row goes to the examiner of the entry as a fact (facts). When the
words of a row clash with a clause of the Done text or of the entry's done sentence (clash), the fact says so. That guess refuses nothing: on stored reports
most of its hits were false."""

import os
import re
from collections.abc import Iterable

from .capped_rows import capped
from .configuration import DONE, EV_REPORT, ORCH_LOG, PASS
from .configuration.entry_flow import (
    EXCUSED_CLASH,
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


def _named(row: dict, found: dict[str, str]) -> str:
    """-> what the excused behaviour ROW says it goes against, with the text of that criterion in FOUND; "" when it says none."""
    if row["against"] == EXCUSED_NONE:
        return ""
    return "the entry" if row["against"] == EXCUSED_ENTRY else f"{row['against']}: {found.get(row['against'], '')}".rstrip(": ")


def clash(does: str, task_text: str, done_sentences: Iterable[str]) -> str:
    """-> the clause of the Done text of TASK_TEXT, or of the DONE_SENTENCES of its entries, that the behaviour DOES may go against by its words: it shares the
    subject and has the opposite outcome, or is an exception to a clause that says every, never or only. "" when there is none."""
    said = words(does)
    texts = [(label, clause) for label, text in _criteria_of(task_text).items() for clause in clauses(text)]
    texts += [("the entry", clause) for text in done_sentences for clause in clauses(text)]
    return next((f"{name}: {c}" for name, c in texts if _opposite(said, words(c)) or _exception(does, said, words(c))), "")


def _criteria_of(task_text: str) -> dict[str, str]:
    return criteria(" ".join(done_block(task_text)))


def fault(path: str, step: str, role: str, word: str, report: str) -> str:
    """-> why the REPORT of ROLE on task STEP with verdict WORD, about to be written to PATH, is refused: its field is missing, or a row in it says that it
    goes against the task or its entry; "" when it stands. A task without a backlog entry owes no field."""
    if ENDS.get(role) != word:
        return ""
    stage_dir = os.path.dirname(os.path.dirname(os.path.abspath(path)))
    text = read_text(os.path.join(stage_dir, f"{step}.md"))
    mine = entries_of_text(folder_entries(feature_of_stage_dir(stage_dir)), text) if step and text else []
    if not mine:
        return ""
    rows = (status_block(report) or {}).get(MARK_EXCUSED)
    if rows is None:
        return f'the field "{MARK_EXCUSED}" is missing: add `"{MARK_EXCUSED}": []` to the JSON object, or list in it each behaviour you saw and left'
    hits = [(row["does"], hit, "the entry" if row["against"] == EXCUSED_ENTRY else row["against"]) for row in rows if (hit := _named(row, _criteria_of(text)))]
    return "; ".join(
        f"the excused behaviour `{does}` goes against {hit}: {_WAY_OUT[role]}; if it does not go against {against}, write `{EXCUSED_NONE}`"
        for does, hit, against in hits
    )


def facts(feature_dir: str, entry: str) -> str:
    """-> the examiner brief text with each behaviour that a finished dev or review report on a task of ENTRY excused, in any phase of the feature; "" when
    there is none. A task whose file is gone counts too: nothing says which entry it was for."""
    entries = folder_entries(feature_dir)
    clashes: dict[str, str] = {}  # {line: report file}; a clash comes first, as the list has a cap
    plain: dict[str, str] = {}
    for folder in feature_folders(feature_dir):
        for e in read_jsonl(os.path.join(folder, ORCH_LOG)):
            if e.get("ev") != EV_REPORT or ENDS.get(str(e.get("role"))) != e.get("verdict"):
                continue
            text = read_text(os.path.join(folder, f"{e.get('task')}.md"))
            if text and entry not in {x.id for x in entries_of_text(entries, text)}:
                continue
            done = [x.done for x in entries if x.id == entry]
            report = str(e.get("file") or "")
            for row in (status_block(read_text(report)) or {}).get(MARK_EXCUSED, []):
                hit = clash(row["does"], text, done)
                line = EXCUSED_FACT.format(**row)
                if hit:
                    clashes.setdefault(line + EXCUSED_CLASH.format(hit=hit), report)
                else:
                    plain.setdefault(line, report)
    found = [*clashes.items(), *plain.items()]
    return f"{EXCUSED_FACTS_HEAD}{capped(found)}\n" if found else ""
