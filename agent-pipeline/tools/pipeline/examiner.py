"""The examiner of a backlog entry: the steps the last phase of a feature gets, their brief, and the verdict a script takes from it.

The examiner proves an entry by running code. It blocks only on what it reproduced: a script reads the findings of its status block and says FIXES for
a high or medium finding that was run, is inside the entry and is new. Every other proved finding goes to the backlog."""

import os
import shlex
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .audit_format import audit_base, stage_work_branch
from .backlog_file import Entry
from .backlog_landed import landed
from .briefs_text import BASH_NOTE, tail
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
    PAIRS_KEY,
    PAIRS_STEP,
    READ_ONLY_FAULT,
    UNCHECKED_KEY,
    UNCHECKED_RAN_KEY,
)
from .configuration.status_marks import MARK_EXAMINATION
from .configuration.step_texts import EXAM_UNPROVEN_REASON
from .configuration.verdicts import EXAMINER, NOT_CHECKED
from .entry_cards import entries_text, entry_of_step, feature_folder, last_phase, stage_entries
from .entry_drops import dropped_entries
from .open_findings import ids_fault
from .project_commands import commands_clause
from .verdicts import status_block
from .webskip import unchecked_of

_SHAPE = (
    f'Beside the verdict it needs the key "{MARK_EXAMINATION}": {{"status": "met" | "partly met" | "not met" | "{EXAM_NOT_CHECKED}", '
    f'"{UNCHECKED_KEY}": ["<scenario: command, its error>"], "findings": [{{"id": "<E1, E2 ...>", "severity": "high" | '
    '"medium" | "low", "how": "ran" | "read", "scope": "entry" | "other", "new": bool, '
    '"kind": "code" | "spec", "text": "<file symbol: input, expected, actual>"}]}. '
    '"how" is "ran" only when you ran the case and saw the wrong result. "scope" is "entry" when the entry asks for it or the change broke it. "new" is '
    'false for a defect the base already had and the entry does not ask to fix. "kind" is "spec" when the code does what the card or the task text says '
    "and that text is wrong. "
    "partly met, not met and FIXES each need a finding that is high or medium, ran, entry and new; without one the entry is met and the verdict CLEAN, and the "
    "finding stays in the list. "
    f'"{UNCHECKED_KEY}" lists each scenario you could not run here, [] when you ran all; "{EXAM_NOT_CHECKED}" is the status when you could run none. A script '
    "then shows them to the lead: never call such a scenario met. "
    "The command refuses a field that is missing or holds another word, and a verdict the examination does not prove."
)


@dataclass(frozen=True, slots=True)
class Judgement:
    """What a script read from an examiner report: the step verdict with its reason, the spec findings that block, the proved findings that do
    not, the scenarios nobody could run, and whether that is all of them."""

    verdict: str
    reason: str
    spec: tuple[str, ...] = ()
    leftover: tuple[str, ...] = ()
    unchecked: tuple[str, ...] = ()
    unexamined: bool = False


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
            f'"{PAIRS_KEY}": ["<L1>+<L2>: <what you ran and saw, or {EXAM_NOT_CHECKED}>"] '
            f'to "{MARK_EXAMINATION}". The entries:\n{entries_text(folder, entries)}\n'
        )
    mine = [e for e in entries if e.id == entry_of_step(step_id)]
    return (
        f" Mode: entry. The backlog entry a team says is finished, with its card. The card leaves out its {CARD_SCENARIOS}: write your own first, so you "
        f"do not repeat the ones the work was built on. Check each line under {CARD_DECISIONS} marked not checked.\n"
        f"{entries_text(folder, mine, hidden=(CARD_SCENARIOS,))}\n" + (_TEXT_ENTRY if any(e.kind in EXAM_TEXT_KINDS for e in mine) else "")
    )


def _again(a, k: str) -> str:
    """-> the part of the brief of a second look at step K: what failed, and what the first look could not run."""
    open_items = unchecked_of(a.dir, a.stage, entry_of_step(k) or k)
    listed = "; ".join(f"({i}) {text}" for i, text in enumerate(open_items, 1))
    return (
        f" This is the second look, after the fixes: read .work/{a.stage}/audits/{k}.md, run each failed case of it again, then two cases where the fix "
        "meets other code. A defect the fix brought is new and in scope."
    ) + (
        f" The first look could not check these: {listed}. Try each again. Copy the text of one that ran now, word for word, into the list "
        f'"{UNCHECKED_RAN_KEY}" of "{MARK_EXAMINATION}"; a script keeps the others as not checked.'
        if open_items
        else ""
    )


def exam_prompt(a, cfg, k: str, suffix: str, earlier: str = "") -> str:
    """-> the brief of examiner step K; SUFFIX `-2` is the one look after the fix round, EARLIER its text on the findings of the first look."""
    branch, repo = stage_work_branch(a, cfg), os.path.abspath(repo_dir(a.dir, cfg))
    scratch = os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage, SCRATCH_DIR)
    again = (_again(a, k) if suffix else "") + earlier
    return (
        f"Stage {a.stage}: examine what was built on branch `{branch}`, change: `git diff {audit_base(a, cfg)}...{branch}`. Follow the method of your agent "
        f"file. The repo is `{repo}`: run git and the code there. It has that branch checked out; when "
        f"`git -C {shlex.quote(repo)} rev-parse HEAD {branch}` gives two different commits, answer BLOCKED."
        + _task(a, cfg, k)
        + again
        + f" The text of your report starts with the line `# {EXAMINER}, {branch} (<short sha of HEAD>)`."
        " VERDICT: CLEAN = no fault in what you ran, FIXES = partly met or not met, BLOCKED = the repo is not at the branch."
        + commands_clause(cfg, scratch)
        + BASH_NOTE
        + tail(a, "{rid}", allowed(CLEAN, FIXES, BLOCKED), keys=_SHAPE)
    )


def _word(value: Any, words: Iterable[str]) -> str | None:
    """-> VALUE in lower case when it is one of WORDS, else None."""
    word = value.strip().lower() if isinstance(value, str) else ""
    return word if word in words else None


def _finding_fault(f: Any) -> str:
    """-> the field of finding F that is missing or holds a word the brief does not give, and what it takes; "" when F is well formed."""
    if not isinstance(f, dict):
        return " takes an object"
    wrong = next((key for key, words in EXAM_WORDS.items() if _word(f.get(key), words) is None), "")
    if wrong:
        return f".{wrong} is one of {', '.join(EXAM_WORDS[wrong])}"
    if not isinstance(f.get("new"), bool):
        return ".new is true or false"
    return "" if isinstance(f.get("text"), str) and f["text"].strip() else ".text takes a text"


def _finding(f: dict) -> dict:
    """-> the well-formed finding F with each word field in its plain form."""
    return {**f, **{key: _word(f[key], words) for key, words in EXAM_WORDS.items()}}


def _of_change(f: dict) -> bool:
    """-> True for a high or medium finding inside the entry that is not older than the change."""
    return f["severity"] in EXAM_BLOCKING_SEVERITIES and f["scope"] == EXAM_SCOPE_ENTRY and f["new"]


def _blocks(f: dict) -> bool:
    """-> True for a finding that blocks: one of the change (`_of_change`) that was reproduced."""
    return _of_change(f) and f["how"] == EXAM_RAN


def _scenarios(exam: dict, key: str, default: Any = None) -> tuple[str, ...] | None:
    """-> the scenarios under KEY of examination EXAM; None when the key is missing (and there is no DEFAULT) or holds anything but texts."""
    raw = exam.get(key, default)
    if not isinstance(raw, list) or not all(isinstance(text, str) and text.strip() for text in raw):
        return None
    return tuple(" ".join(text.split()) for text in raw)


def _not_texts(key: str) -> str:
    return f"{MARK_EXAMINATION}.{key} takes a list of texts"


def examination_fault(exam: Any) -> str:
    """-> what is wrong with examination EXAM, by the name of its field; "" when a script can read it."""
    if not isinstance(exam, dict):
        return f"the field {MARK_EXAMINATION} is missing"
    if _word(exam.get("status"), EXAM_STATUSES) is None:
        return f"{MARK_EXAMINATION}.status is one of {', '.join(EXAM_STATUSES)}"
    if _scenarios(exam, UNCHECKED_KEY) is None:
        return _not_texts(UNCHECKED_KEY)
    findings = exam.get("findings", [])
    if not isinstance(findings, list):
        return f"{MARK_EXAMINATION}.findings takes a list"
    return next((f"{MARK_EXAMINATION}.findings[{i}]{fault}" for i, f in enumerate(findings) if (fault := _finding_fault(f))), "")


def _examination(exam: Any) -> tuple[str, list[dict], tuple[str, ...]] | None:
    """-> (status, findings, unchecked scenarios) of a well-formed examination EXAM, None when it is missing or malformed. A high or medium fault of the
    entry that was only read is a scenario nobody ran."""
    if examination_fault(exam):
        return None
    findings = [_finding(f) for f in exam.get("findings", [])]
    only_read = tuple(READ_ONLY_FAULT.format(text=f["text"]) for f in findings if _of_change(f) and not _blocks(f))
    return _word(exam["status"], EXAM_STATUSES) or "", findings, (*(_scenarios(exam, UNCHECKED_KEY) or ()), *only_read)


def blocking_findings(body: str) -> list[dict]:
    """-> the findings of examiner report BODY that block; [] when a script cannot read its examination."""
    read = _examination((status_block(body) or {}).get(MARK_EXAMINATION))
    return [f for f in read[1] if _blocks(f)] if read else []


def _still_open(exam: Any, carried: Collection[str]) -> tuple[str, ...]:
    """-> the scenarios of CARRIED, those the first look could not run, that examination EXAM does not name as run now."""
    ran = _scenarios(exam, UNCHECKED_RAN_KEY, []) if isinstance(exam, dict) else None
    return tuple(text for text in carried if text not in (ran or ()))


def _texts(findings: list[dict], key: str, word: str) -> tuple[str, ...]:
    """-> the texts of the FINDINGS whose field KEY is WORD."""
    return tuple(f["text"] for f in findings if f[key] == word)


def _pairs_missing(step_id: str, exam: dict) -> bool:
    """-> True for a report of the pairs step that names no pair it ran."""
    return step_id.startswith(PAIRS_STEP) and not exam.get(PAIRS_KEY)


def judge(step_id: str, body: str, verdict: str, reason: str, carried: Collection[str] = ()) -> Judgement:
    """-> the Judgement of examiner report BODY of STEP_ID, whose verdict line gave VERDICT and REASON. CARRIED: the scenarios the first look could not run;
    each stays unchecked until this report says it ran. A blocking finding is FIXES, whatever the status and the verdict line say. A verdict BLOCKED stays
    BLOCKED: the examiner did not see the work. A clean report with unchecked scenarios is NOT_CHECKED: never CLEAN, and no block. Everything a script cannot
    take as proof is BLOCKED with EXAM_UNPROVEN_REASON, so the step runs once more: a missing or malformed examination (a bare BLOCKED too), a verdict line or
    a status that names a fault with no blocking finding, a pairs report that names no pair."""
    exam: Any = (status_block(body) or {}).get(MARK_EXAMINATION)
    read, still = _examination(exam), _still_open(exam, carried)
    if read is None:
        return Judgement(BLOCKED, EXAM_UNPROVEN_REASON, unchecked=still)
    status, findings, listed = read
    unchecked = tuple(dict.fromkeys([*listed, *still]))
    blocking = [f for f in findings if _blocks(f)]
    leftover = _texts([f for f in findings if not _blocks(f)], "how", EXAM_RAN)
    if blocking:
        spec = _texts(blocking, "kind", EXAM_KIND_SPEC)
        return Judgement(FIXES, f"{len(blocking)} reproduced finding(s): {blocking[0]['text']}", spec, leftover, unchecked)
    if verdict == BLOCKED:
        return Judgement(BLOCKED, reason, leftover=leftover, unchecked=unchecked)
    proven = verdict == CLEAN and not _pairs_missing(step_id, exam)
    if proven and unchecked and status in (EXAM_MET, EXAM_NOT_CHECKED):
        text = f"{len(unchecked)} scenario(s) not checked: {unchecked[0]}"
        return Judgement(NOT_CHECKED, text, leftover=leftover, unchecked=unchecked, unexamined=status == EXAM_NOT_CHECKED)
    if not proven or status != EXAM_MET:
        return Judgement(BLOCKED, EXAM_UNPROVEN_REASON, leftover=leftover, unchecked=unchecked)
    return Judgement(CLEAN, f"{status}: no reproduced high or medium finding inside the entry", leftover=leftover)


def report_fault(step_id: str, body: str, verdict: str) -> str:
    """-> why the judge would not take VERDICT from examiner report BODY of STEP_ID, with the field to change; "" when it takes it."""
    exam: Any = (status_block(body) or {}).get(MARK_EXAMINATION)
    if fault := examination_fault(exam) or next((_not_texts(key) for key in (UNCHECKED_RAN_KEY, PAIRS_KEY) if _scenarios(exam, key, []) is None), ""):
        return fault
    found = judge(step_id, body, verdict, "")
    if found.verdict == BLOCKED != verdict and _pairs_missing(step_id, exam):
        return f"{MARK_EXAMINATION}.{PAIRS_KEY} names no pair you ran"
    if found.verdict == BLOCKED != verdict:
        return (
            f"the status `{exam['status']}` with these findings is no proof for {verdict}: {CLEAN} goes with `{EXAM_MET}`, or with `{EXAM_NOT_CHECKED}` and "
            f"its scenarios under {UNCHECKED_KEY}; {FIXES} needs a high or medium finding that is ran, entry and new"
        )
    if found.verdict == FIXES != verdict:
        return f"the driver reads this {verdict} report as {FIXES}: {found.reason}"
    return ids_fault(blocking_findings(body))
