"""Report marks: the facts a report carries (counts, PLAN-ERROR, NO FIX, gate veto, ...), read once from its text or its status block and kept on the report event.

text_marks reads the report text with the old rules. record_marks merges that reading with the report's status block (a block only adds
or raises a mark, its strings and counts win over the text). marks reads a report event: its stored marks, a missing or wrong-typed
field from the text of the report file, and the text reading alone for an event that has no stored marks."""

import json
import re
from pathlib import Path

from .configuration import DONE, LOCAL_MODEL_DOWN_MARKER
from .configuration.status_marks import (
    EVENT_MARKS_KEY,
    EXACT_FIX_LINE,
    MARK_CHECK_ERROR,
    MARK_COUNTS,
    MARK_DIFF_SHA,
    MARK_ESCALATE_REASON,
    MARK_EXACT_FIX,
    MARK_FINDINGS_ERROR,
    MARK_GATE,
    MARK_GATES_LINE,
    MARK_KEYS,
    MARK_LOCAL_DOWN,
    MARK_NEED,
    MARK_NIT_ONLY,
    MARK_NO_FIX,
    MARK_PLAN_ERROR,
    MARK_PLAN_GAP,
    MARK_RETRO,
    MARK_SOURCE,
    MARK_SPEC_CONFLICT,
    MARK_TYPES,
    MARK_VERDICT,
    NEED_MAX,
    SOURCE_BLOCK,
    SOURCE_TEXT,
    STATUS_FENCE,
)
from .configuration.verdicts import PLAN_ERROR, SPEC_CONFLICT
from .mark_shapes import mark_shape_ok
from .steps_fields import escalate_reason
from .verdicts import (
    CHECK_ERROR_RE,
    NEED_LINE_RE,
    block_defects,
    is_nit_only_fail,
    status_block,
)

PLAN_ERROR_RE = re.compile(rf"^\s*{PLAN_ERROR}:\s*(.*)$", re.MULTILINE)  # reviewer report line: the task file is wrong, not the dev
SPEC_CONFLICT_RE = re.compile(rf"^\s*{SPEC_CONFLICT}:\s*(.*)$", re.MULTILINE)  # reviewer report line: the Done line contradicts the plan; the lead is asked
EXACT_FIX_RE = re.compile(EXACT_FIX_LINE, re.MULTILINE)  # reviewer report line: a one-line exact fix
PLAN_GAP_RE = re.compile(
    r"^\s*(?:VERDICT:\s*)?ESCALATE: PLAN GAP ?[:\-\u2013\u2014](?:\s*(missing|wrong-name|test-line|other)\s*:)?", re.MULTILINE
)  # a dev report line: the plan lacks something the task depends on; group 1 is the optional cause tag, "" on an old line
PLAN_GAP_TEXT_RE = re.compile(
    r"^\s*(?:VERDICT:\s*)?ESCALATE: PLAN GAP ?[:\-\u2013\u2014]\s*(.*)$", re.MULTILINE
)  # the text after the PLAN GAP separator of the same line
GATE_VERDICT_RE = re.compile(r"^judge FAIL(?: \[(\w+)\])?: ?(.*)$")  # the judge report line: `judge FAIL [kind]: why`
NO_FIX_RE = re.compile(
    r"^\s*(?:VERDICT:\s*)?(?:BLOCKED|ESCALATE): NO FIX ?[:\-\u2013\u2014]\s*(.*)$", re.MULTILINE
)  # a dev report line: no model can fix this by editing (the cause is outside the repo)
RETRO_LINE_RE = re.compile(r"^\s*RETRO ([a-z-]+): (.*)$", re.M)  # retro-numbers file line: one tripped signal, `RETRO <kind>: <text>`
GATES_LINE = re.compile(r"^\s*Gates:", re.MULTILINE)  # the dev report line: each configured gate RAN/SKIPPED + result
DIFF_SHA_RE = re.compile(r"^diff-sha: (\w+)", re.M)  # the pre-review FAIL line: the sha of the diff it reviewed
COUNTS_RE = re.compile(r"^\W*wrong\W*(\d+)\W+risky\W*(\d+)\W+nit\W*(\d+)", re.I | re.M)  # the reviewer counts line: `wrong N, risky N, nit N`
DEFAULT_DETAIL = "no detail given"  # the detail of a PLAN-ERROR or SPEC-CONFLICT line with no text
DEFAULT_REASON = "no reason given"  # the reason of a NO FIX line with no text
DETAIL_MAX = 300  # the longest detail kept from a report line
RETRO_PAIR_LEN = 2  # a retro row is a [kind, text] pair
FLAG_MARKS = (MARK_EXACT_FIX, MARK_CHECK_ERROR, MARK_GATES_LINE, MARK_LOCAL_DOWN)  # marks a block can only switch on


def _first_detail(pattern, text, default):
    """-> the first group of the first line matching PATTERN, cut to DETAIL_MAX; DEFAULT when the line has no text; "" when no line matches."""
    m = pattern.search(text)
    return (m.group(1)[:DETAIL_MAX] or default) if m else ""


def _plan_gap(text):
    """-> {cause, text} of the PLAN GAP line, or {} when the report has none."""
    m = PLAN_GAP_RE.search(text)
    if not m:
        return {}
    gap = PLAN_GAP_TEXT_RE.search(text)
    detail = gap.group(1) if gap else escalate_reason(text)
    return {"cause": m.group(1) or "", "text": detail[:DETAIL_MAX]}


def _gate(text):
    """-> {kind, why} of the report's second line: the judge FAIL line's parts, else kind "" and the whole line as why ("" with no line)."""
    line = [*text.split("\n", 2), "", ""][1]
    m = GATE_VERDICT_RE.match(line)
    return {"kind": m[1] or "", "why": m[2]} if m else {"kind": "", "why": line}


def _counts(text):
    """-> {wrong, risky, nit} of the reviewer counts line, or {} when the report has none."""
    m = COUNTS_RE.search(text)
    if not m:
        return {}
    wrong, risky, nit = (int(n) for n in m.groups())
    return {"wrong": wrong, "risky": risky, "nit": nit}


def text_marks(text) -> dict:
    """-> every mark of a report read from its text (the old rules): "" for a string mark with no line, {} for a dict, False for a flag."""
    need = NEED_LINE_RE.search(text)
    m_no_fix = NO_FIX_RE.search(text)
    return {
        MARK_COUNTS: _counts(text),
        MARK_PLAN_ERROR: _first_detail(PLAN_ERROR_RE, text, DEFAULT_DETAIL),
        MARK_SPEC_CONFLICT: _first_detail(SPEC_CONFLICT_RE, text, DEFAULT_DETAIL),
        MARK_PLAN_GAP: _plan_gap(text),
        MARK_NO_FIX: (m_no_fix.group(1)[:DETAIL_MAX] or DEFAULT_REASON) if m_no_fix else "",
        MARK_EXACT_FIX: bool(EXACT_FIX_RE.search(text)),
        MARK_FINDINGS_ERROR: "",  # the findings list is read from a status block only (verdicts.status_block)
        MARK_NEED: need.group(1).strip()[:NEED_MAX] if need else "",
        MARK_CHECK_ERROR: bool(CHECK_ERROR_RE.search(text)),
        MARK_DIFF_SHA: (m.group(1) if (m := DIFF_SHA_RE.search(text)) else ""),
        MARK_NIT_ONLY: is_nit_only_fail(text),
        MARK_GATES_LINE: bool(GATES_LINE.search(text)),
        MARK_ESCALATE_REASON: escalate_reason(text),
        MARK_GATE: _gate(text),
        MARK_LOCAL_DOWN: LOCAL_MODEL_DOWN_MARKER in text,
    }


def record_marks(text, verdict) -> dict:
    """-> the marks of a report to store on its event: the text reading merged with the status block, plus the verdict and the source.
    Flags are OR-ed; strings and counts are the block's when it has them, else the text's. nit_only is the text's and needs no block defect."""
    found = text_marks(text)
    block = status_block(text)
    if block is None:
        return {**found, MARK_VERDICT: verdict, MARK_SOURCE: SOURCE_TEXT}
    out = dict(found)
    for key in MARK_KEYS:
        if key in block and block[key] not in ("", {}):  # an empty block value never erases the text reading
            out[key] = block[key]
    for key in FLAG_MARKS:
        out[key] = found[key] or bool(block.get(key, False))
    out[MARK_NIT_ONLY] = found[MARK_NIT_ONLY] and not block_defects(block)
    return {**out, MARK_VERDICT: verdict, MARK_SOURCE: SOURCE_BLOCK}


def retro_block(signals) -> list[str]:
    """-> the status block of the tripped retro SIGNALS as a list of lines, [] when none tripped: retro_lines reads it."""
    if not signals:
        return []
    return [status_fence({MARK_VERDICT: DONE, MARK_RETRO: [[n, t] for n, t in signals]})]


def status_fence(fields) -> str:
    """-> the status block of FIELDS as text: the fence line, one JSON object line, the closing fence."""
    return f"```{STATUS_FENCE}\n{json.dumps(fields)}\n```"


def _is_pair(row) -> bool:
    return isinstance(row, list) and len(row) == RETRO_PAIR_LEN and all(isinstance(x, str) for x in row)


def retro_lines(text) -> list[tuple[str, str]]:
    """-> (kind, text) of each tripped retro signal of a retro-numbers file: the status block's retro list when the block is valid, else its RETRO lines."""
    block = status_block(text)
    rows = block.get(MARK_RETRO) if block else None
    if isinstance(rows, list) and all(_is_pair(r) for r in rows):
        return [(r[0], r[1]) for r in rows]
    return [(m[1], m[2].rstrip()) for m in RETRO_LINE_RE.finditer(text)]


def _report_text(path) -> str:
    """-> the text of the report file at PATH, undecodable bytes replaced; "" for a missing or unreadable file."""
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def marks(event) -> dict:
    """-> the marks of report event EVENT: its stored marks, a missing or wrong-typed field read from the report file's text. An event with no
    stored marks gets the text reading alone; its status block is not read."""
    stored = event.get(EVENT_MARKS_KEY)
    if not isinstance(stored, dict):
        return text_marks(_report_text(event.get("file") or ""))
    out = {}
    fallback = None  # the report file is read only when a stored mark is missing or wrong-typed
    for key in MARK_KEYS:
        if isinstance(stored.get(key), MARK_TYPES[key]) and mark_shape_ok(key, stored[key]):
            out[key] = stored[key]
            continue
        if fallback is None:
            fallback = text_marks(_report_text(event.get("file") or ""))
        out[key] = fallback[key]
    return out
