"""The examiner of a backlog entry: the steps the last phase of a feature gets, their brief, and the verdict a script takes from it.

The examiner proves an entry by running code. It blocks only on what it reproduced: a script reads the findings of its status block and says FIXES for
a high or medium finding that was run, is inside the entry and is new. Every other proved finding goes to the backlog."""

import os
from dataclasses import dataclass
from typing import Any

from .audit_format import audit_base, stage_work_branch
from .briefs_text import NAV
from .configuration import BLOCKED, CLEAN, FIXES, PLAN_FILE, SCRATCH_DIR, WORK_DIR, allowed, project
from .configuration.entry_flow import (
    CARD_DECISIONS,
    CARD_SCENARIOS,
    ENTRY_EXAMINER_KEY,
    ENTRY_PAIRS_KEY,
    EXAM_BLOCKING_SEVERITIES,
    EXAM_KIND_SPEC,
    EXAM_NOT_MET,
    EXAM_RAN,
    EXAM_SCOPE_ENTRY,
    EXAM_SEVERITIES,
    EXAM_STATUSES,
    EXAMINER_STEP_PREFIX,
    PAIRS_STEP,
)
from .configuration.status_marks import MARK_EXAMINATION, MARK_VERDICT, STATUS_FENCE
from .configuration.step_texts import EXAM_UNPROVEN_REASON
from .configuration.verdicts import EXAMINER
from .entry_cards import entries_text, entry_of_step, feature_folder, last_phase, stage_entries
from .remit_split import checklist_items, plan_rel
from .util import read_text
from .verdicts import status_block

EYES = "eyes:"

_SHAPE = (
    f'End it with one fenced block: a line ```{STATUS_FENCE}, one JSON object with the key "{MARK_VERDICT}" (the word of the VERDICT line) and the key '
    f'"{MARK_EXAMINATION}", then a line ```. "{MARK_EXAMINATION}" is {{"status": "met" | "partly met" | "not met", "findings": [{{"severity": "high" | '
    '"medium" | "low", "how": "ran" | "read", "scope": "entry" | "other", "new": bool, '
    '"kind": "code" | "spec", "text": "<file symbol: input, expected, actual>"}]}. '
    '"how" is "ran" only when you ran the case and saw the wrong result. "scope" is "entry" when the entry asks for it or the change broke it. "new" is '
    'false for a defect the base already had and the entry does not ask to fix. "kind" is "spec" when the code does what the card or the task text says '
    "and that text is wrong. high = the entry's own case fails, or data or work is lost; medium = a real case of the entry gives a wrong result; "
    "low = the rest. "
    "partly met or not met needs a high or medium finding that you ran; without one the entry is met. A script takes the verdict from this block."
)


@dataclass(frozen=True, slots=True)
class Judgement:
    """What a script read from an examiner report: the step verdict with its reason, the spec findings that block, and the proved findings that do not."""

    verdict: str
    reason: str
    spec: tuple[str, ...] = ()
    leftover: tuple[str, ...] = ()


def examines(root: str, stage: str) -> bool:
    """-> True when the feature of STAGE has entries and the project lets examiners judge them."""
    return bool(project(root).get(ENTRY_EXAMINER_KEY)) and bool(stage_entries(root, stage))


def examiner_kinds(a, cfg) -> list[tuple[str, str]]:
    """-> the (step id, agent) pairs of the examiners of stage A: one per entry in the last phase, and the pairs examiner when it is on
    and there are two entries."""
    if not cfg.get(ENTRY_EXAMINER_KEY) or not last_phase(a.stage):
        return []
    entries = stage_entries(a.dir, a.stage)
    pairs = [(PAIRS_STEP, EXAMINER)] if cfg.get(ENTRY_PAIRS_KEY) and len(entries) > 1 else []
    return [(EXAMINER_STEP_PREFIX + e.id, EXAMINER) for e in entries] + pairs


def _eyes_clause(a) -> str:
    items = [i for i in checklist_items(read_text(os.path.join(a.dir, plan_rel(a.stage)))) if EYES in i]
    return f" {PLAN_FILE} has checks no script runs; judge the ones about your entry by running code:\n" + "\n".join(items) + "\n" if items else ""


def _task(a, step_id: str) -> str:
    """-> the part of the brief that says what to examine: one entry, or the pairs of all entries."""
    folder, entries = feature_folder(a.dir, a.stage), stage_entries(a.dir, a.stage)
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
        f"{entries_text(folder, mine, hidden=(CARD_SCENARIOS,))}\n{_eyes_clause(a)}"
    )


def exam_prompt(a, cfg, k: str, suffix: str) -> str:
    """-> the brief of examiner step K; SUFFIX `-2` is the one look after the fix round."""
    branch = stage_work_branch(a, cfg)
    again = (
        f" This is the second look, after the fixes: read .work/{a.stage}/audits/{k}.md, run each failed case of it again, then two cases where the fix "
        "meets other code. A defect the fix brought is new and in scope."
        if suffix
        else ""
    )
    return (
        f"Stage {a.stage}: examine what was built on branch `{branch}`, change: `git diff {audit_base(a, cfg)}...{branch}`. Follow the method of your agent "
        "file. The checkout you start in holds that branch; when `git rev-parse HEAD` says otherwise, answer BLOCKED."
        + _task(a, k)
        + again
        + " Your reply is the report: you have no Write tool, so the driver saves your last message. Its first line is exactly "
        f"`# {EXAMINER}, {branch} (<short sha of HEAD>)`, its second line `VERDICT: {allowed(CLEAN, FIXES, BLOCKED)}`. {_SHAPE}"
        " VERDICT: CLEAN = met, FIXES = partly met or not met, BLOCKED = you could not run the code: name the command and the error."
        + f" Scratchpad for temp files: {WORK_DIR}/{a.stage}/{SCRATCH_DIR}/ (write nothing temporary elsewhere). Report id: {{rid}}."
        + NAV
    )


def _well_formed(f: Any) -> bool:
    return isinstance(f, dict) and f.get("severity") in EXAM_SEVERITIES and isinstance(f.get("text"), str) and bool(f["text"].strip())


def _blocks(f: dict) -> bool:
    """-> True for a finding that blocks: high or medium, reproduced, inside the entry, and not older than the change."""
    return f["severity"] in EXAM_BLOCKING_SEVERITIES and f.get("how") == EXAM_RAN and f.get("scope") == EXAM_SCOPE_ENTRY and f.get("new") is not False


def _findings(exam: Any) -> list[dict] | None:
    """-> the findings of a well-formed examination, None when EXAM is missing or malformed."""
    if not exam or exam.get("status") not in EXAM_STATUSES:
        return None
    findings = exam.get("findings", [])
    return findings if isinstance(findings, list) and all(_well_formed(f) for f in findings) else None


def _unproven(step_id: str, exam: dict) -> bool:
    """-> True for an EXAM without the proof its step owes: `not met` with no blocking finding, or a pairs report that names no pair."""
    return exam["status"] == EXAM_NOT_MET or (step_id.startswith(PAIRS_STEP) and not exam.get("pairs"))


def judge(step_id: str, body: str, verdict: str, reason: str) -> Judgement:
    """-> the Judgement of examiner report BODY of STEP_ID, whose verdict line gave VERDICT and REASON. The findings decide, not the verdict line: a blocking
    finding is FIXES, whatever the status says. A report that could not run stays BLOCKED. A report without a well-formed examination, with `not met` and no
    proof, or a pairs report that names no pair, is BLOCKED with EXAM_UNPROVEN_REASON: the step runs once more."""
    exam: Any = (status_block(body) or {}).get(MARK_EXAMINATION)
    if exam is None and verdict == BLOCKED:
        return Judgement(BLOCKED, reason)
    findings = _findings(exam)
    if findings is None:
        return Judgement(BLOCKED, EXAM_UNPROVEN_REASON)
    blocking = [f for f in findings if _blocks(f)]
    leftover = tuple(f["text"] for f in findings if not _blocks(f) and f.get("how") == EXAM_RAN)
    if blocking:
        spec = tuple(f["text"] for f in blocking if f.get("kind") == EXAM_KIND_SPEC)
        return Judgement(FIXES, f"{len(blocking)} reproduced finding(s): {blocking[0]['text']}", spec, leftover)
    if verdict == BLOCKED:
        return Judgement(BLOCKED, reason, leftover=leftover)
    if _unproven(step_id, exam):
        return Judgement(BLOCKED, EXAM_UNPROVEN_REASON, leftover=leftover)
    return Judgement(CLEAN, f"{exam['status']}: no reproduced high or medium finding inside the entry", leftover=leftover)
