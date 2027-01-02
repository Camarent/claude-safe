"""The Done criteria of a backlog entry's tasks over the plan-gap rounds: what the rounds took away or reworded, as facts for the examiner.

A plan reviewer once read two right criteria as a contradiction with the existing code, and the fix round rewrote both into the fault the entry complains
about. A script compares the Done text of each task that carries an entry with the text before the first gap round, clause by clause: every plain word of an
old clause must still stand, in order, in one clause of the entry's tasks, with no negation more or less. A name of the code counts only when the entry
names it too. Most of what this finds is rewording, so nobody is asked: plan_freeze puts the old text back, and the examiner of the entry reads the old and
the new text."""

import json
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from .backlog_file import Entry
from .capped_rows import capped
from .configuration.entry_flow import (
    CRITERIA_CHANGED_FILE,
    CRITERIA_FACT,
    CRITERIA_FACTS_HEAD,
    CRITERIA_NEGATIONS,
    CRITERIA_SIDE_PATTERN,
    CRITERIA_WHOLE,
)
from .feature_entries import entries_of_text, entries_text, feature_folders
from .task_text import done_block, task_ids
from .util import read_text, write_text

_LABEL_RE = re.compile(r"\b(C\d+)(?:\s*\([^()]*\))?:")  # `C2:`, or `C2 (A1):` of a fix task
_ASIDE_RE = re.compile(r"\([^()]*\)")
_CLAUSE_END_RE = re.compile(r";\s+|\.(?=\s+[A-Z])|\.\s*$")
_SIDE_RE = re.compile(CRITERIA_SIDE_PATTERN, re.I)
_WORD_RE = re.compile(r"[a-z0-9_][\w./-]*")
_CODE_NAME_RE = re.compile(r"(?=.*[a-z])(?=.*[._/])")  # a path or an identifier, not a number with a dot
_ARTICLES = frozenset({"a", "an", "the"})


@dataclass(frozen=True, slots=True)
class Change:
    """A clause of a Done criterion that no criterion of the entry holds any more: its reference (`task-4/C2`), the entries of the task, the clause as it was
    and the criterion as it is now ("" when it is gone)."""

    ref: str
    entries: tuple[str, ...]
    was: str
    now: str


def _done(text: str) -> str:
    return " ".join(" ".join(done_block(text)).split())


def criteria(done: str) -> dict[str, str]:
    """-> {label: text} of the Done text DONE; the text before the first label, or all of it without labels, stands under CRITERIA_WHOLE."""
    head, *rest = _LABEL_RE.split(done)
    found = {CRITERIA_WHOLE: head.strip()} if head.strip() else {}
    for label, text in zip(rest[::2], rest[1::2], strict=True):
        found[label] = f"{found.get(label, '')} {text}".strip()
    return found


def with_criteria(now: str, before: str, labels: Sequence[str]) -> str:
    """-> the Done text of task file NOW with the criteria LABELS as the file BEFORE a round had them; every other one stays as it is."""
    old, new = (_parts(_done(text)) for text in (before, now))
    kept = {label: old[label] if label in labels else new.get(label, "") for label in old}
    return " ".join(part for part in (*kept.values(), *(part for label, part in new.items() if label not in old)) if part)


def _parts(done: str) -> dict[str, str]:
    """-> {label: its criterion with the label as it is written} of the Done text DONE, as in `criteria`."""
    marks = list(_LABEL_RE.finditer(done))
    found = {CRITERIA_WHOLE: done[: marks[0].start() if marks else len(done)].strip()}
    for mark, end in zip(marks, [*(m.start() for m in marks[1:]), len(done)], strict=False):  # without a label: an end and no mark
        found[mark[1]] = f"{found.get(mark[1], '')} {done[mark.start() : end]}".strip()
    return found


def clauses(text: str) -> list[str]:
    """-> the clauses of a criterion: its sentences and the parts between semicolons, without what stands in brackets and without the lines that only bound
    the work (CRITERIA_SIDE_PATTERN)."""
    plain, before = text, ""
    while plain != before:
        plain, before = _ASIDE_RE.sub(" ", plain), plain
    parts = (" ".join(part.split()) for part in _CLAUSE_END_RE.split(plain))
    return [part for part in parts if part and not _SIDE_RE.match(part)]


def words(text: str) -> list[str]:
    """-> the words of TEXT in lower case, a code name or a number as one word, without articles and the `'s` of a possessive."""
    plain = text.lower().replace("`", "").replace("'s", "")
    return [word for found in _WORD_RE.findall(plain) if (word := found.rstrip("./-")) and word not in _ARTICLES]


def _compared(clause: str, names: set[str]) -> list[str]:
    """-> the words of CLAUSE that count: all but the code names outside NAMES."""
    return [word for word in words(clause) if word in names or not _CODE_NAME_RE.match(word)]


def _stands(old: Sequence[str], new: Sequence[str]) -> bool:
    """-> True when the words OLD stand in NEW in their order, and NEW negates as often as OLD."""
    rest = iter(new)
    return all(word in rest for word in old) and sum(w in CRITERIA_NEGATIONS for w in old) == sum(w in CRITERIA_NEGATIONS for w in new)


def snapshot(d: str) -> dict[str, str]:
    """-> {task id: file text} of the task files of folder D."""
    return {tid: read_text(os.path.join(d, f"{tid}.md")) for tid in task_ids(d)}


def _held(after: Mapping[str, str], entries: Sequence[Entry], ids: set[str], names: set[str]) -> list[list[str]]:
    """-> the compared words of each clause in the Done texts of the tasks AFTER a round that carry one of the entry IDS."""
    texts = [text for text in after.values() if ids & {e.id for e in entries_of_text(entries, text)}]
    return [_compared(clause, names) for text in texts for criterion in criteria(_done(text)).values() for clause in clauses(criterion)]


def changes(before: Mapping[str, str], after: Mapping[str, str], entries: Sequence[Entry]) -> list[Change]:
    """-> each clause of the tasks BEFORE a round that carry one of ENTRIES and that no task AFTER it with the same entry holds any more."""
    found = []
    for tid, text in before.items():
        mine = entries_of_text(entries, text)
        if not mine:
            continue
        ids = {e.id for e in mine}
        names = set(words(entries_text(mine)))
        now = _held(after, entries, ids, names)
        same = criteria(_done(after.get(tid, "")))
        for label, criterion in criteria(_done(text)).items():
            lost = [c for c in clauses(criterion) if (old := _compared(c, names)) and not any(_stands(old, new) for new in now)]
            found += [Change(f"{tid}/{label}", tuple(sorted(ids)), clause, same.get(label, "")) for clause in lost]
    return found


def lives_on(text: str, after: Mapping[str, str], entries: Sequence[Entry]) -> bool:
    """-> True when a task AFTER a round holds a clause of the Done criteria of task file TEXT, for an entry of ENTRIES that TEXT carries: the round split or
    merged the task."""
    mine = entries_of_text(entries, text)
    names = set(words(entries_text(mine)))
    now = _held(after, entries, {e.id for e in mine}, names)
    old = (_compared(clause, names) for criterion in criteria(_done(text)).values() for clause in clauses(criterion))
    return any(_stands(clause, new) for clause in old if clause for new in now)


def _read(d: str) -> dict:
    """-> the record of plan folder D: {"changed": [row]}; {} when there is none."""
    return json.loads(read_text(os.path.join(d, CRITERIA_CHANGED_FILE)) or "{}")


def clear(d: str) -> None:
    """Remove the record of an earlier plan run from folder D."""
    path = os.path.join(d, CRITERIA_CHANGED_FILE)
    if os.path.exists(path):
        os.remove(path)


def note(d: str, found: Sequence[Change]) -> None:
    """After a plan-gap round over folder D: record the changes FOUND, one row per criterion, beside those of the earlier rounds; the newest text counts."""
    lost: dict[str, Change] = {}
    for c in found:
        lost[c.ref] = Change(c.ref, c.entries, f"{lost[c.ref].was}; {c.was}" if c.ref in lost else c.was, c.now)
    if lost:
        rows = {row["ref"]: row for row in _read(d).get("changed", [])}
        rows |= {c.ref: {"ref": c.ref, "entries": list(c.entries), "was": c.was, "now": c.now or "(gone)"} for c in lost.values()}
        write_text(os.path.join(d, CRITERIA_CHANGED_FILE), json.dumps({"changed": list(rows.values())}, indent=2, ensure_ascii=False) + "\n")


def facts(feature_dir: str, entry: str) -> str:
    """-> the examiner brief text on the criteria of ENTRY that a gap round changed, in any phase of the feature in FEATURE_DIR; "" when there is none."""
    rows = [
        (CRITERIA_FACT.format(**row), os.path.join(folder, CRITERIA_CHANGED_FILE))
        for folder in feature_folders(feature_dir)
        for row in _read(folder).get("changed", [])
        if entry in row["entries"]
    ]
    return f"{CRITERIA_FACTS_HEAD}{capped(rows)}\n" if rows else ""
