"""The old report-text reading, frozen: the regexes and rules that read PLAN-ERROR, SPEC-CONFLICT, EXACT-FIX, PLAN GAP, NO FIX,
the Gates line, the diff-sha, the nit-only counts and the judge FAIL line from a report text before the report marks.

Used by decision_replay only. Literal on purpose: an edit of a configuration word or of report_marks cannot move the old side of the
comparison. Nothing here imports report_marks or its regexes.
"""

import re

from pipeline.configuration import (
    MARK_DIFF_SHA,
    MARK_EXACT_FIX,
    MARK_GATE,
    MARK_GATES_LINE,
    MARK_NIT_ONLY,
    MARK_NO_FIX,
    MARK_PLAN_ERROR,
    MARK_PLAN_GAP,
    MARK_SPEC_CONFLICT,
)

OLD_MARK_KEYS = (
    MARK_PLAN_ERROR,
    MARK_SPEC_CONFLICT,
    MARK_EXACT_FIX,
    MARK_PLAN_GAP,
    MARK_NO_FIX,
    MARK_GATES_LINE,
    MARK_DIFF_SHA,
    MARK_NIT_ONLY,
    MARK_GATE,
)

OLD_DETAIL_MAX = 300
OLD_DEFAULT_DETAIL = "no detail given"
OLD_DEFAULT_REASON = "no reason given"

OLD_PLAN_ERROR_RE = re.compile(r"^\s*PLAN-ERROR:\s*(.*)$", re.MULTILINE)
OLD_SPEC_CONFLICT_RE = re.compile(r"^\s*SPEC-CONFLICT:\s*(.*)$", re.MULTILINE)
OLD_EXACT_FIX_RE = re.compile(r"^\s*EXACT-FIX:\s*(\S+):(\d+)\s+(\S.*?)\s*$", re.MULTILINE)
OLD_PLAN_GAP_RE = re.compile(r"^\s*(?:VERDICT:\s*)?ESCALATE: PLAN GAP ?[:\-\u2013\u2014](?:\s*(missing|wrong-name|test-line|other)\s*:)?", re.MULTILINE)
OLD_PLAN_GAP_TEXT_RE = re.compile(r"^\s*(?:VERDICT:\s*)?ESCALATE: PLAN GAP ?[:\-\u2013\u2014]\s*(.*)$", re.MULTILINE)
OLD_ESCALATE_COLON_RE = re.compile(r"^\s*(?:VERDICT:\s*)?ESCALATE:[ \t]*(.*)$", re.MULTILINE)
OLD_ESCALATE_BARE_RE = re.compile(r"^\s*VERDICT:[ \t]*ESCALATE[ \t]*(.*)$", re.MULTILINE)
OLD_NO_FIX_RE = re.compile(r"^\s*(?:VERDICT:\s*)?(?:BLOCKED|ESCALATE): NO FIX ?[:\-\u2013\u2014]\s*(.*)$", re.MULTILINE)
OLD_GATE_VERDICT_RE = re.compile(r"^judge FAIL(?: \[(\w+)\])?: ?(.*)$")
OLD_GATES_LINE_RE = re.compile(r"^\s*Gates:", re.MULTILINE)
OLD_DIFF_SHA_RE = re.compile(r"^diff-sha: (\w+)", re.M)
OLD_NIT_ONLY_RE = re.compile(r"^\W*wrong\W*0\W+risky\W*0\W+nit\W*[1-9]\d*\b", re.I | re.M)
OLD_WRONG_NONZERO_RE = re.compile(r"^\W*wrong\W*[1-9]|^\W*wrong\W*0\W+risky\W*[1-9]", re.I | re.M)
OLD_WRONG_BULLET_RE = re.compile(r"^\W*(?:wrong|risky)\W*:", re.I | re.M)
OLD_CITED_BULLET_RE = re.compile(r"^\s*[-*]\s*[\w./-]+\.\w+:\d+\b", re.M)


def _old_first_detail(pattern, text: str, default: str) -> str:
    """The first group of the first line matching PATTERN, cut to OLD_DETAIL_MAX; DEFAULT when the line has no text; "" when no line matches."""
    m = pattern.search(text)
    return (m.group(1)[:OLD_DETAIL_MAX] or default) if m else ""


def _old_escalate_reason(text: str) -> str:
    """The first non-empty line after the ESCALATE line of a report, from the text after its colon; "" when there is none."""
    m = OLD_ESCALATE_COLON_RE.search(text) or OLD_ESCALATE_BARE_RE.search(text)
    if not m:
        return ""
    lines = [m[1], *text[m.end() :].splitlines()]
    return next((x.strip() for x in lines if x.strip()), "")


def _old_plan_gap(text: str) -> dict:
    """{cause, text} of the PLAN GAP line, or {} when the report has none."""
    m = OLD_PLAN_GAP_RE.search(text)
    if not m:
        return {}
    gap = OLD_PLAN_GAP_TEXT_RE.search(text)
    detail = gap.group(1) if gap else _old_escalate_reason(text)
    return {"cause": m.group(1) or "", "text": detail[:OLD_DETAIL_MAX]}


def _old_gate(text: str) -> dict:
    """{kind, why} of the report's second line: the judge FAIL line's parts, else kind "" and the whole line as why ("" with no line)."""
    line = [*text.split("\n", 2), "", ""][1]
    m = OLD_GATE_VERDICT_RE.match(line)
    return {"kind": m[1] or "", "why": m[2]} if m else {"kind": "", "why": line}


def _old_nit_only(text: str) -> bool:
    """True for a counts line `wrong 0, risky 0, nit N` (N>0) with no wrong or risky finding and no file:line bullet anywhere in the report."""
    return (
        bool(OLD_NIT_ONLY_RE.search(text))
        and not OLD_WRONG_NONZERO_RE.search(text)
        and not OLD_WRONG_BULLET_RE.search(text)
        and not OLD_CITED_BULLET_RE.search(text)
    )


def old_marks(text: str) -> dict:
    """The nine marks the old text reading gives a report text, keyed by mark name (OLD_MARK_KEYS)."""
    m_no_fix = OLD_NO_FIX_RE.search(text)
    return {
        MARK_PLAN_ERROR: _old_first_detail(OLD_PLAN_ERROR_RE, text, OLD_DEFAULT_DETAIL),
        MARK_SPEC_CONFLICT: _old_first_detail(OLD_SPEC_CONFLICT_RE, text, OLD_DEFAULT_DETAIL),
        MARK_EXACT_FIX: bool(OLD_EXACT_FIX_RE.search(text)),
        MARK_PLAN_GAP: _old_plan_gap(text),
        MARK_NO_FIX: (m_no_fix.group(1)[:OLD_DETAIL_MAX] or OLD_DEFAULT_REASON) if m_no_fix else "",
        MARK_GATES_LINE: bool(OLD_GATES_LINE_RE.search(text)),
        MARK_DIFF_SHA: (m.group(1) if (m := OLD_DIFF_SHA_RE.search(text)) else ""),
        MARK_NIT_ONLY: _old_nit_only(text),
        MARK_GATE: _old_gate(text),
    }
