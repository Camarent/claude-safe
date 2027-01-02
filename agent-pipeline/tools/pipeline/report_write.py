"""The text of a report an agent hands over through `cs-report write`: fields checked against the readers of the driver, then rendered.

INPUT is one JSON object, then the body. A task report gets its VERDICT line and its status block from the object, a fix report its header lines.
Each check asks the reader itself (verdicts.status_block, verdicts.verdict, examiner.judge,
fixer_report.parse_header), so the tool takes exactly what the driver reads."""

import json
import re

from .configuration import (
    ESCALATE,
    FIX_CAUSES,
    FIX_DECISION_KEY,
    FIX_FILES_KEY,
    FIX_FILES_SEP,
    FIX_FIXED,
    FIX_NEEDS_OWNER,
    FIX_ROOT_CAUSE_FORMS,
    FIX_ROOT_CAUSE_KEY,
    FIX_STATUSES,
    VERDICT_PREFIX,
)
from .configuration.entry_flow import EXAMINER_STEP_PREFIX, UNCHECKED_KEY
from .configuration.event_causes import CODE_STUB
from .configuration.handoff import HANDOFF_CUT_LINES, HANDOFF_CUT_MARK, HANDOFF_KEY, HANDOFF_LINE_CHARS, HANDOFF_MAX_LINES
from .configuration.status_marks import (
    ESCALATE_SIZE,
    ESCALATE_STUCK,
    FINDINGS_KEY,
    MARK_DROPPED,
    MARK_ESCALATE_KIND,
    MARK_FINDINGS_ERROR,
    MARK_PLAN_GAP,
    MARK_SHAPES,
    MARK_TYPES,
    MARK_VERDICT,
)
from .configuration.verdicts import AUDITORS, CLEAN, DEV, EXAMINER, FIXES, REVIEWER, ROLES, VERDICT_STRICTNESS
from .event_cause import code_of_reason
from .examiner import report_fault
from .fixer_report import HEADER_FIELDS, parse_header, report_decision, report_files, report_root_cause
from .open_findings import answer_fault, dropped, named, ref, review_fault
from .report_marks import record_marks, status_fence
from .verdicts import status_block, verdict

STATUS_KEYS = (MARK_VERDICT, FINDINGS_KEY, UNCHECKED_KEY, *(key for key in MARK_TYPES if key != MARK_FINDINGS_ERROR))  # what an agent may give
FIX_KEYS = (*HEADER_FIELDS, FIX_FILES_KEY, FIX_DECISION_KEY, FIX_ROOT_CAUSE_KEY)
BODY_VERDICT_RE = re.compile(rf"{re.escape(VERDICT_PREFIX.strip())}\s*(\S*)")  # a body that opens with its own verdict line


class ReportError(ValueError):
    """The report is refused; the text says what to change."""


def split_input(raw: str) -> tuple[dict, str]:
    """-> (fields, body) of RAW: one JSON object, then free text."""
    text = raw.strip()
    try:
        fields, end = json.JSONDecoder().raw_decode(text)
    except (ValueError, RecursionError) as err:
        raise ReportError(f"the input must start with one JSON object, then the report text: {err}") from err
    if not isinstance(fields, dict):
        raise ReportError("the input must start with one JSON object, then the report text")
    return fields, text[end:].strip()


def _known(fields: dict, keys: tuple[str, ...]) -> None:
    unknown = [key for key in fields if key not in keys]
    if unknown:
        raise ReportError(f"unknown field {', '.join(unknown)}; the fields are {', '.join(keys)}")


def _is_text_list(value: object) -> bool:
    return isinstance(value, list) and all(isinstance(item, str) and item.strip() for item in value)


def _with_short_handoff(fields: dict) -> dict:
    """-> FIELDS with a handoff note over its limits cut to them, each cut marked: its length is no reason to refuse a report. A note of another shape is
    left as it is, for the check that refuses it."""
    note = fields.get(HANDOFF_KEY)
    if not note or not _is_text_list(note):
        return fields
    lines = [line if len(line) <= HANDOFF_LINE_CHARS else line[: HANDOFF_LINE_CHARS - len(HANDOFF_CUT_MARK)] + HANDOFF_CUT_MARK for line in note]
    if len(lines) > HANDOFF_MAX_LINES:
        kept = HANDOFF_MAX_LINES - 1
        lines = [*lines[:kept], HANDOFF_CUT_LINES.format(count=len(lines) - kept)]
    return {**fields, HANDOFF_KEY: lines}


def _check_verdict(fields: dict, words: tuple[str, ...]) -> None:
    if fields.get(MARK_VERDICT) not in words:
        raise ReportError(f"{MARK_VERDICT} {fields.get(MARK_VERDICT)!r} is not one of {', '.join(words)}")


def _check_status(fields: dict, words: tuple[str, ...]) -> None:
    """Refuse FIELDS when the status block reader would drop or reject one of them, or the verdict is not in WORDS."""
    _known(fields, STATUS_KEYS)
    _check_verdict(fields, words)
    block = status_block(status_fence(fields)) or {}
    if MARK_FINDINGS_ERROR in block:
        raise ReportError(block[MARK_FINDINGS_ERROR])
    lost = [key for key in fields if key in MARK_TYPES and key not in block]
    if lost:
        takes = (f"{key} takes {MARK_SHAPES.get(key) or f'a {MARK_TYPES[key].__name__}'}" for key in lost)
        raise ReportError(f"wrong type or shape: {', '.join(takes)}")
    if not _is_text_list(fields.get(UNCHECKED_KEY, [])):
        raise ReportError(f"{UNCHECKED_KEY} takes a list of texts")


def task_report(raw: str, role: str = "", step: str = "", asked: list[dict] | None = None) -> str:
    """-> the report of ROLE on STEP from RAW: the VERDICT line, the body, the status block. An unknown ROLE may use every verdict word.
    ReportError also when the driver would read another verdict than the one given, or none it can act on. The examiner's steps have readers of their own.
    ASKED: the findings this session must answer by id (open_findings.asked_by); None when nothing says so."""
    fields, body = split_input(raw)
    fields = _with_short_handoff(fields)
    _check_status(fields, ROLES[role][0] if role in ROLES else tuple(VERDICT_STRICTNESS))
    word = fields[MARK_VERDICT]
    own = BODY_VERDICT_RE.match(body)
    if own and own[1] != word:
        raise ReportError(f"the text starts with `{own[0]}` but {MARK_VERDICT} is {word}: leave the VERDICT line out of the text")
    text = "\n".join(filter(None, (VERDICT_PREFIX + word, body, status_fence(fields)))) + "\n"
    if status_block(text) is None:
        raise ReportError("the text holds a status block of its own: leave it out, the tool writes it")
    if role in ROLES:
        read, reason = verdict(role, text)
        if code_of_reason(reason) == CODE_STUB:
            raise ReportError(f"a {word} needs its finding in the text too: file:line and what is wrong")
        if read != word:
            raise ReportError(f"the driver reads this {word} report as {read}: {reason}")
    if role == EXAMINER and step.startswith(EXAMINER_STEP_PREFIX) and (fault := report_fault(text, word)):
        raise ReportError(fault)
    if role == DEV and word == ESCALATE and (fault := _escalate_fault(text, fields.get(MARK_ESCALATE_KIND, ""))):
        raise ReportError(fault)
    if fault := _answer_fault(role, text, word, asked):
        raise ReportError(fault)
    return text


def _escalate_fault(text: str, kind: str) -> str:
    """-> why the ESCALATE of a dev with report TEXT, stopped by KIND, is refused; "" when it stands. Size alone never counts."""
    if record_marks(text, ESCALATE)[MARK_PLAN_GAP]:
        return ""
    if not kind:
        return (
            f"an ESCALATE needs the field {MARK_ESCALATE_KIND}: `{ESCALATE_STUCK}` when a test stays red or you see no way to do a part, "
            f"`{ESCALATE_SIZE}` when only work is left"
        )
    if kind == ESCALATE_SIZE:
        return (
            "turns, context, time and the size of the task are no reason to stop: go on with the work that is left, part by part, "
            "and commit each part when its tests pass"
        )
    return ""


def _answer_fault(role: str, text: str, word: str, asked: list[dict] | None) -> str:
    """-> why the findings of report TEXT with verdict WORD, or its answers to the findings ASKED, are refused; "" when they stand."""
    if role in AUDITORS and word in (CLEAN, FIXES, ESCALATE):
        return answer_fault(role != EXAMINER, text, word, asked)
    if role == REVIEWER:
        return review_fault(text, word, asked)
    unknown = [row["id"] for row in dropped(text) if asked is not None and not named(row["id"], asked)]
    return f"{MARK_DROPPED} names no finding of this plan: {', '.join(unknown)}; the ids are {', '.join(map(ref, asked or []))}" if unknown else ""


def _header_line(key: str, value: object) -> str:
    if key == FIX_FILES_KEY:
        value = FIX_FILES_SEP.join(value) if _is_text_list(value) else None
    if not isinstance(value, str) or not value.strip() or len(value.splitlines()) != 1:
        raise ReportError(f"{key} takes {'a list of paths' if key == FIX_FILES_KEY else 'one line of text'}")
    return f"{key}: {value.strip()}"


def fix_report(raw: str) -> str:
    """-> the fix report from RAW: the header lines in the order the driver reads them, then the body."""
    fields, body = split_input(raw)
    _known(fields, FIX_KEYS)
    missing = [key for key in (*HEADER_FIELDS, FIX_ROOT_CAUSE_KEY) if key not in fields]
    if missing:
        raise ReportError(f"missing field {', '.join(missing)}")
    text = "\n".join(_header_line(key, fields[key]) for key in FIX_KEYS if fields.get(key, []) != []) + f"\n\n{body}\n"
    header = parse_header(text)
    if header is None:
        raise ReportError(f"cause is one of {', '.join(FIX_CAUSES)}; status is one of {', '.join(FIX_STATUSES)}")
    if header.status == FIX_NEEDS_OWNER and not report_decision(text):
        raise ReportError(f"status {FIX_NEEDS_OWNER} needs the field {FIX_DECISION_KEY}: the question to the owner")
    root_cause = report_root_cause(text)
    if not root_cause:
        raise ReportError(f"{FIX_ROOT_CAUSE_KEY} is one of: {'; '.join(FIX_ROOT_CAUSE_FORMS)}")
    if root_cause == FIX_FIXED != header.status:
        raise ReportError(f"status {header.status} leaves work open: file a task for it and name the task in {FIX_ROOT_CAUSE_KEY}")
    if len(report_files(text)) != len(fields.get(FIX_FILES_KEY, [])):
        raise ReportError(f"{FIX_FILES_KEY}: a path may not hold `{FIX_FILES_SEP.strip()}`")
    return text
