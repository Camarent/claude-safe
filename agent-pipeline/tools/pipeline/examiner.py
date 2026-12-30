"""The examiner of a backlog entry: the steps the last phase of a feature gets, their brief, and the verdict a script takes from it.

The examiner proves an entry by running code. It blocks only on what it reproduced: a script reads the findings of its status block and says FIXES for
a high or medium finding that was run, is inside the entry and is new. Every other proved finding goes to the backlog."""

import os
import shlex
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import audit_limits
from .audit_format import audit_base, stage_work_branch
from .backlog_file import Entry
from .backlog_landed import landed
from .briefs_text import NAV
from .configuration import BLOCKED, CLEAN, FIXES, SCRATCH_DIR, WORK_DIR, allowed, repo_dir
from .configuration.entry_flow import (
    CARD_DECISIONS,
    CARD_SCENARIOS,
    ENTRY_EXAMINER_KEY,
    ENTRY_PAIRS_KEY,
    EXAM_BLOCKING_SEVERITIES,
    EXAM_KIND_SPEC,
    EXAM_MET,
    EXAM_NOT_CHECKED,
    EXAM_RAN,
    EXAM_SCOPE_ENTRY,
    EXAM_STATUSES,
    EXAM_TEXT_KINDS,
    EXAM_WORDS,
    EXAMINER_STEP_PREFIX,
    PAIRS_STEP,
    UNCHECKED_KEY,
)
from .configuration.status_marks import MARK_EXAMINATION, MARK_VERDICT, STATUS_FENCE
from .configuration.step_texts import EXAM_UNPROVEN_REASON
from .configuration.verdicts import EXAMINER, NOT_CHECKED
from .entry_cards import entries_text, entry_of_step, feature_folder, last_phase, stage_entries
from .entry_drops import dropped_entries
from .project_commands import commands_clause
from .verdicts import status_block

_SHAPE = (
    f'End it with one fenced block: a line ```{STATUS_FENCE}, one JSON object with the key "{MARK_VERDICT}" (the word of the VERDICT line) and the key '
    f'"{MARK_EXAMINATION}", then a line ```. "{MARK_EXAMINATION}" is {{"status": "met" | "partly met" | "not met" | "{EXAM_NOT_CHECKED}", '
    f'"{UNCHECKED_KEY}": ["<scenario: command, its error>"], "findings": [{{"severity": "high" | '
    '"medium" | "low", "how": "ran" | "read", "scope": "entry" | "other", "new": bool, '
    '"kind": "code" | "spec", "text": "<file symbol: input, expected, actual>"}]}. '
    '"how" is "ran" only when you ran the case and saw the wrong result. "scope" is "entry" when the entry asks for it or the change broke it. "new" is '
    'false for a defect the base already had and the entry does not ask to fix. "kind" is "spec" when the code does what the card or the task text says '
    "and that text is wrong. high = the entry's own case fails, or data or work is lost; medium = a real case of the entry gives a wrong result; "
    "low = the rest. "
    "partly met, not met and FIXES each need a finding that is high or medium, ran, entry and new; without one the entry is met and the verdict CLEAN, and the "
    "finding stays in the list. "
    f'"{UNCHECKED_KEY}" lists each scenario you could not run here, [] when you ran all; "{EXAM_NOT_CHECKED}" is the status when you could run none. A script '
    "then shows them to the lead: never call such a scenario met. "
    "A script takes the verdict from this block and refuses a field that is missing or holds another word."
)


@dataclass(frozen=True, slots=True)
class Judgement:
    """What a script read from an examiner report: the step verdict with its reason, the spec findings that block, the proved findings that do
    not, and the scenarios nobody could run."""

    verdict: str
    reason: str
    spec: tuple[str, ...] = ()
    leftover: tuple[str, ...] = ()
    unchecked: tuple[str, ...] = ()


def examiner_kinds(a, cfg) -> list[tuple[str, str]]:
    """-> the (step id, agent) pairs of the examiners of stage A: one per entry in the last phase, and the pairs examiner when it is on
    and there are two entries. None for an entry the owner dropped, and none at all once the stage landed: a fix could not reach its branch."""
    if not cfg.get(ENTRY_EXAMINER_KEY) or not last_phase(a.stage) or not stage_entries(a.dir, a.stage) or landed(Path(a.dir), a.stage):
        return []
    entries = _examined_entries(a, cfg)
    pairs = [(PAIRS_STEP, EXAMINER)] if cfg.get(ENTRY_PAIRS_KEY) and len(entries) > 1 else []
    return [(EXAMINER_STEP_PREFIX + e.id, EXAMINER) for e in entries] + pairs


def _examined_entries(a, cfg) -> list[Entry]:
    """-> the entries of the feature of A without those the owner dropped."""
    dropped = dropped_entries(a, cfg)
    return [e for e in stage_entries(a.dir, a.stage) if e.id not in dropped]


_TEXT_ENTRY = (
    " This entry asks for text. A scenario is a statement of that text, or what a reader does with it: run each command it names and compare each statement "
    "with the code it is about. A statement you checked against the code that way counts as `ran`. That there is no code to run is no reason for BLOCKED.\n"
)


def _task(a, cfg, step_id: str) -> str:
    """-> the part of the brief that says what to examine: one entry, or the pairs of all entries."""
    folder, entries = feature_folder(a.dir, a.stage), _examined_entries(a, cfg)
    if step_id == PAIRS_STEP:
        return (
            " Mode: pairs. Another examiner checks each entry alone; you check how the entries meet: a value one entry changes and another reads, a file, "
            "setting, event or step both touch, an order that matters. List the pairs that meet in code, run a case for each, and add the key "
            f'"pairs": ["<L1>+<L2>: <what you ran and saw>"] to "{MARK_EXAMINATION}". The entries:\n{entries_text(folder, entries)}\n'
        )
    mine = [e for e in entries if e.id == entry_of_step(step_id)]
    return (
        f" Mode: entry. The backlog entry a team says is finished, with its card. The card leaves out its {CARD_SCENARIOS}: write your own first, so you "
        f"do not repeat the ones the work was built on. Check each line under {CARD_DECISIONS} marked not checked.\n"
        f"{entries_text(folder, mine, hidden=(CARD_SCENARIOS,))}\n" + (_TEXT_ENTRY if any(e.kind in EXAM_TEXT_KINDS for e in mine) else "")
    )


def exam_prompt(a, cfg, k: str, suffix: str) -> str:
    """-> the brief of examiner step K; SUFFIX `-2` is the one look after the fix round."""
    branch, repo = stage_work_branch(a, cfg), os.path.abspath(repo_dir(a.dir, cfg))
    scratch = os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage, SCRATCH_DIR)
    again = (
        f" This is the second look, after the fixes: read .work/{a.stage}/audits/{k}.md, run each failed case of it again, then two cases where the fix "
        "meets other code. A defect the fix brought is new and in scope."
        if suffix
        else ""
    )
    return (
        f"Stage {a.stage}: examine what was built on branch `{branch}`, change: `git diff {audit_base(a, cfg)}...{branch}`. Follow the method of your agent "
        f"file. The repo is `{repo}`: run git and the code there. It has that branch checked out; when "
        f"`git -C {shlex.quote(repo)} rev-parse HEAD {branch}` gives two different commits, answer BLOCKED."
        + _task(a, cfg, k)
        + again
        + " Your reply is the report: you have no Write tool, so the driver saves your last message. Its first line is exactly "
        f"`# {EXAMINER}, {branch} (<short sha of HEAD>)`, its second line `VERDICT: {allowed(CLEAN, FIXES, BLOCKED)}`. {_SHAPE}"
        " VERDICT: CLEAN = no fault in what you ran, FIXES = partly met or not met, BLOCKED = the repo is not at the branch. Code that cannot run here is no "
        f'reason for BLOCKED: list it under "{UNCHECKED_KEY}".'
        + commands_clause(cfg, scratch)
        + audit_limits.exam_budget_clause(cfg)
        + f" Scratchpad for temp files: {scratch}/ (write nothing temporary elsewhere). Report id: {{rid}}."
        + NAV
    )


def _word(value: Any, words: Iterable[str]) -> str | None:
    """-> VALUE in lower case when it is one of WORDS, else None."""
    word = value.strip().lower() if isinstance(value, str) else ""
    return word if word in words else None


def _finding(f: Any) -> dict | None:
    """-> finding F with each word field in its plain form, None when a field is missing or holds a word the brief does not give."""
    if not isinstance(f, dict) or not isinstance(f.get("text"), str) or not f["text"].strip() or not isinstance(f.get("new"), bool):
        return None
    words = {key: _word(f.get(key), allowed_words) for key, allowed_words in EXAM_WORDS.items()}
    return None if None in words.values() else {**f, **words}


def _blocks(f: dict) -> bool:
    """-> True for a finding that blocks: high or medium, reproduced, inside the entry, and not older than the change."""
    return f["severity"] in EXAM_BLOCKING_SEVERITIES and f["how"] == EXAM_RAN and f["scope"] == EXAM_SCOPE_ENTRY and f["new"]


def _unchecked(exam: dict) -> tuple[str, ...] | None:
    """-> the scenarios of examination EXAM that could not be run, None when the key holds anything but texts."""
    raw = exam.get(UNCHECKED_KEY, [])
    if not isinstance(raw, list) or not all(isinstance(text, str) and text.strip() for text in raw):
        return None
    return tuple(" ".join(text.split()) for text in raw)


def _examination(exam: Any) -> tuple[str, list[dict], tuple[str, ...]] | None:
    """-> (status, findings, unchecked scenarios) of a well-formed examination EXAM, None when it is missing or malformed."""
    status = _word(exam.get("status"), EXAM_STATUSES) if isinstance(exam, dict) else None
    raw = exam.get("findings", []) if status else None
    unchecked = _unchecked(exam) if status else None
    if status is None or unchecked is None or not isinstance(raw, list):
        return None
    findings = [found for f in raw if (found := _finding(f)) is not None]
    return (status, findings, unchecked) if len(findings) == len(raw) else None


def _texts(findings: list[dict], key: str, word: str) -> tuple[str, ...]:
    """-> the texts of the FINDINGS whose field KEY is WORD."""
    return tuple(f["text"] for f in findings if f[key] == word)


def _pairs_missing(step_id: str, exam: dict) -> bool:
    """-> True for a report of the pairs step that names no pair it ran."""
    return step_id.startswith(PAIRS_STEP) and not exam.get("pairs")


def judge(step_id: str, body: str, verdict: str, reason: str) -> Judgement:
    """-> the Judgement of examiner report BODY of STEP_ID, whose verdict line gave VERDICT and REASON. A blocking finding is FIXES, whatever the status and the
    verdict line say. A report that names scenarios it could not run, and no fault, is NOT_CHECKED: never CLEAN, and no block. Everything a script cannot
    take as proof is BLOCKED with EXAM_UNPROVEN_REASON, so the step runs once more: a missing or malformed examination (a bare BLOCKED too), a verdict line or
    a status that names a fault with no blocking finding, a pairs report that names no pair."""
    exam: Any = (status_block(body) or {}).get(MARK_EXAMINATION)
    read = _examination(exam)
    if read is None:
        return Judgement(BLOCKED, EXAM_UNPROVEN_REASON)
    status, findings, unchecked = read
    blocking = [f for f in findings if _blocks(f)]
    leftover = _texts([f for f in findings if not _blocks(f)], "how", EXAM_RAN)
    if blocking:
        spec = _texts(blocking, "kind", EXAM_KIND_SPEC)
        return Judgement(FIXES, f"{len(blocking)} reproduced finding(s): {blocking[0]['text']}", spec, leftover, unchecked)
    if unchecked and status in (EXAM_MET, EXAM_NOT_CHECKED) and verdict in (CLEAN, BLOCKED):
        return Judgement(NOT_CHECKED, f"{len(unchecked)} scenario(s) not checked: {unchecked[0]}", leftover=leftover, unchecked=unchecked)
    if verdict == BLOCKED:
        return Judgement(BLOCKED, reason, leftover=leftover)
    if status != EXAM_MET or verdict != CLEAN or _pairs_missing(step_id, exam):
        return Judgement(BLOCKED, EXAM_UNPROVEN_REASON, leftover=leftover)
    return Judgement(CLEAN, f"{status}: no reproduced high or medium finding inside the entry", leftover=leftover)
