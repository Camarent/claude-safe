"""The Done criteria of a backlog entry's tasks over a plan-gap round: a gap may add a criterion, it may not take one away or turn it round.

A plan reviewer once read two right criteria as a contradiction with the existing code, and the fix round rewrote both into the fault the entry complains
about. Here a script compares the Done text of each task that carries an entry before and after the round, clause by clause: every plain word of an old clause
must still stand, in order, in one clause of the entry's tasks, with no negation more or less. A name of the code counts only when the entry names it
too, so a renamed file or a fuller sentence is no change. What is flagged goes back to the architect once; it keeps a change only with the words of the entry
that ask for it. Any other flagged Done line gets its old text back."""

import json
import os
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

from .backlog_file import Entry
from .configuration import REQUEST_FILE
from .configuration.entry_flow import (
    CRITERIA_CHANGED_FILE,
    CRITERIA_FACT,
    CRITERIA_FACTS_HEAD,
    CRITERIA_NEGATIONS,
    CRITERIA_QUOTE_WORDS,
    CRITERIA_RULE,
    CRITERIA_SIDE_PATTERN,
    CRITERIA_WHOLE,
)
from .configuration.status_marks import FINDING_ID_KEY, MARK_CRITERIA_CHANGED
from .feature_entries import entries_of_text, entries_text, feature_folders, feature_of_stage_dir
from .plan_files import set_task_field
from .task_text import done_block, task_ids
from .util import read_text, write_text
from .verdicts import status_block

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

    @property
    def task(self) -> str:
        return self.ref.partition("/")[0]


def _done(text: str) -> str:
    return " ".join(" ".join(done_block(text)).split())


def criteria(done: str) -> dict[str, str]:
    """-> {label: text} of the Done text DONE; the text before the first label, or all of it without labels, stands under CRITERIA_WHOLE."""
    head, *rest = _LABEL_RE.split(done)
    found = {CRITERIA_WHOLE: head.strip()} if head.strip() else {}
    for label, text in zip(rest[::2], rest[1::2], strict=True):
        found[label] = f"{found.get(label, '')} {text}".strip()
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


def _quotes(reason: str, source: str) -> bool:
    """-> True when REASON repeats CRITERIA_QUOTE_WORDS words of SOURCE that follow each other there."""
    size, said, text = CRITERIA_QUOTE_WORDS, words(reason), words(source)
    runs = {tuple(text[i : i + size]) for i in range(len(text) - size + 1)}
    return any(tuple(said[i : i + size]) in runs for i in range(len(said) - size + 1))


def _reasons(report: str) -> dict[str, str]:
    """-> {reference: reason} of the changed criteria the architect's REPORT names."""
    return {row[FINDING_ID_KEY]: row["reason"] for row in (status_block(report) or {}).get(MARK_CRITERIA_CHANGED, [])}


def _source(d: str, entries: Iterable[Entry], change: Change) -> str:
    """-> what the owner asked for in the entries of CHANGE: their lines and the request of the feature."""
    return entries_text(e for e in entries if e.id in change.entries) + "\n" + read_text(os.path.join(feature_of_stage_dir(d), REQUEST_FILE))


def _ask(found: Sequence[Change], entries: Iterable[Entry]) -> str:
    """-> the text that sends the changes FOUND back to the architect."""
    ids = {entry for change in found for entry in change.entries}
    rows = "\n".join(f"- `{c.ref}` held: {c.was}\n  it is now: {c.now or '(gone)'}" for c in found)
    return (
        f"The gap round changed Done criteria that serve a backlog entry. {CRITERIA_RULE}\nThe entry:\n{entries_text(e for e in entries if e.id in ids)}\n"
        f"The changed criteria:\n{rows}\nPut each back, or keep the change under that rule. Change nothing else in the plan."
    )


def _record(d: str, kept: Iterable[tuple[Change, str]]) -> None:
    """Add the changes KEPT, each with its reason, to the record the examiner's brief reads."""
    path = os.path.join(d, CRITERIA_CHANGED_FILE)
    rows = _rows(path) + [{"ref": c.ref, "entries": list(c.entries), "was": c.was, "now": c.now, "reason": reason} for c, reason in kept]
    write_text(path, json.dumps(rows, indent=2, ensure_ascii=False) + "\n")


def _rows(path: str) -> list[dict]:
    return json.loads(read_text(path) or "[]")


def clear(d: str) -> None:
    """Remove the record of an earlier plan run from folder D."""
    path = os.path.join(d, CRITERIA_CHANGED_FILE)
    if os.path.exists(path):
        os.remove(path)


def hold(d: str, entries: Sequence[Entry], before: Mapping[str, str], report: str, ask: Callable[[str], str]) -> list[str]:
    """After a plan-gap round over folder D, whose architect wrote REPORT: send the criteria that changed since BEFORE back once (ASK(text) -> its
    report), keep a change whose reason quotes the entry, and give every other Done line its old text.
    -> one gap line per criterion that is gone with its task file, which no script can put back."""

    def unproved(reasons: Mapping[str, str]) -> tuple[list[Change], list[tuple[Change, str]]]:
        found = changes(before, snapshot(d), entries)
        kept = [(c, reasons[c.ref]) for c in found if c.ref in reasons and _quotes(reasons[c.ref], _source(d, entries, c))]
        proved = {c.ref for c, _ in kept}
        return [c for c in found if c.ref not in proved], kept

    reasons = _reasons(report)
    left, kept = unproved(reasons)
    if left:
        reasons |= _reasons(ask(_ask(left, entries)))
        left, kept = unproved(reasons)
    there = set(task_ids(d))
    for tid in sorted({c.task for c in left} & there):
        path = os.path.join(d, f"{tid}.md")
        write_text(path, set_task_field(read_text(path), tid, "done", "\n".join(done_block(before[tid])).strip()))
        print(f"plan-criteria-restored: {tid}: the gap round changed a criterion of its entry without the entry's own words for it")
    kept = [(c, reason) for c, reason in kept if c.task not in {x.task for x in left}]
    if kept:
        _record(d, kept)
        print(f"plan-criteria-changed: {', '.join(dict.fromkeys(c.ref for c, _ in kept))}")
    return [f"GAP: {c.ref} is gone with its task and no task of {', '.join(c.entries)} holds it: {c.was}" for c in left if c.task not in there]


def facts(feature_dir: str, entry: str) -> str:
    """-> the examiner brief text on the criteria of ENTRY that a gap round changed, in any phase of the feature in FEATURE_DIR; "" when there is none."""
    rows = [row for folder in feature_folders(feature_dir) for row in _rows(os.path.join(folder, CRITERIA_CHANGED_FILE)) if entry in row["entries"]]
    return CRITERIA_FACTS_HEAD + "\n".join(CRITERIA_FACT.format(**row) for row in rows) + "\n" if rows else ""
