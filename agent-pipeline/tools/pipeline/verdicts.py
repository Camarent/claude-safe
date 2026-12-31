"""Agent roles, their allowed verdicts and the verdict parser for a report."""

import json
import re
from typing import Any

from .configuration import (
    AUDITORS,
    BLOCKED,
    CLEAN,
    DEV,
    DONE,
    ESCALATE,
    FAIL,
    FIXES,
    MERGER,
    NEED,
    PASS,
    PASS_WITH_MANUAL,
    REVIEWER,
    ROLES,
    UX_REVIEWER,
    WEB_TESTER,
)
from .configuration.entry_flow import UNCHECKED_KEY
from .configuration.event_causes import CODE_CHECK_ERROR, CODE_NO_REPORT, CODE_OTHER, CODE_STUB, CODE_UNPROVEN
from .configuration.status_marks import (
    EARLIER_ANSWERS,
    FINDING_ID_KEY,
    FINDING_SKIP_PATTERN,
    FINDINGS_BLOCK_REASON,
    FINDINGS_ERROR_REASON,
    FINDINGS_KEY,
    FINDINGS_OVER_CLEAN_REASON,
    FINDINGS_OVER_FAIL_REASON,
    MANUAL_ANSWERS,
    MARK_COUNTS,
    MARK_DROPPED,
    MARK_EARLIER,
    MARK_FINDINGS_ERROR,
    MARK_GATE,
    MARK_MANUAL,
    MARK_NEED,
    MARK_PLAN_GAP,
    MARK_TYPES,
    MARK_VERDICT,
    NEED_MAX,
    SEVERITY_NIT,
    SEVERITY_RISKY,
    STATUS_FENCE,
)
from .configuration.step_texts import (
    CHECK_ERROR_REASON,
    DEV_COMMITS_NOTE,
    KILLED_RC,
    NO_VERDICT_REASON,
    SCRIPT_CRASH_REASON,
    STUB_REASON,
    UNCLEAR_REASONS,
    UNPROVEN_NOTE,
)
from .configuration.verdicts import EXAMINER, PLAN_ERROR, SCRIPT, SPEC_CONFLICT, SUCCESS_VERDICTS, VERDICT_STRICTNESS
from .event_cause import code_of_reason
from .findings import findings_counts, findings_error, has_blocking

__all__ = ["AUDITORS", "KILLED_RC", "UNCLEAR_REASONS"]  # re-exported for the other modules; the other imports above are used here

TRACEBACK_HEADER = "Traceback (most recent call last):"  # the first line of an interpreter traceback
CRASH_LINE_RE = re.compile(r"(?:[\w.]+(?:Error|Exception)\b|python3?: can't open file )")  # the last line of a crashed script
ZERO_COUNTS_RE = re.compile(
    r"^\W*wrong\W*0\W+risky\W*0\W+nit\W*0\b", re.I | re.M
)  # the reviewer rubric counts line, `wrong 0, risky 0, nit 0`, on its own line
ESCALATE_DEFECT_RE = re.compile(r"\b[\w./-]+\.\w+:\d+\b")  # E1(c): a reviewer ESCALATE names one defect as file:line, e.g. `<file>:<line>`
WRONG_NONZERO_RE = re.compile(
    r"^\W*wrong\W*[1-9]|^\W*wrong\W*0\W+risky\W*[1-9]", re.I | re.M
)  # a wrong or risky finding anywhere in the report keeps the ESCALATE
NIT_ONLY_RE = re.compile(
    r"^\W*wrong\W*0\W+risky\W*0\W+nit\W*[1-9]\d*\b", re.I | re.M
)  # the reviewer rubric counts line with nits only: `wrong 0, risky 0, nit N` (N>0)
WRONG_BULLET_RE = re.compile(
    r"^\W*(?:wrong|risky)\W*:", re.I | re.M
)  # a `- wrong:` / `- risky: <finding>` bullet: a defect named in prose even when the counts line says 0
CITED_BULLET_RE = re.compile(
    r"^\s*[-*]\s*[\w./-]+\.\w+:\d+\b", re.M
)  # a bullet opening with a file:line cite names a defect even when the counts line says 0 (a nit bullet has no cite)
ESCALATE_NONE_GUARD = r"(?![^\w\n]*none\b)"  # shared by the ESCALATE patterns: `ESCALATE: none` is no escalate
ESCALATE_LINE_RE = re.compile(rf"^\s*ESCALATE:{ESCALATE_NONE_GUARD}\s*\S", re.M)  # reviewer.md: the line that names a security class
NEED_LINE_RE = re.compile(
    rf"^\s*\W*{re.escape(NEED)}\W*:\s*(\S.*)$", re.M
)  # merger.md: `NEED: <what>` = the merge cannot finish (denied commit, missing brief)
CHECK_ERROR_RE = re.compile(
    r"^\W*CHECK-ERROR\W*:\s*\S", re.I | re.M
)  # reviewer report line: the harness check did not run (a finding-less FAIL, see _check_error_only)
CHECK_ERROR_COUNTS_RE = re.compile(r"^\W*wrong\W*0\W+risky\W*0\b", re.I | re.M)  # the counts line with no wrong and no risky finding; nit may be any count
CHECK_ERROR_ESCALATE_RE = re.compile(
    rf"^[^\w\n]*(?:\d+[^\w\n]*)?ESCALATE[^\w\n]*:{ESCALATE_NONE_GUARD}[^\w\n]*\S", re.I | re.M
)  # a real security class after `ESCALATE:`, behind markup, bold or a numbered prefix; `ESCALATE: none` is no escalate
CHECK_ERROR_DEFECT_RE = re.compile(
    r"^[^\w\n]*(?:\d+[^\w\n]*)?(?:wrong|risky)[^\w\n]*:", re.I | re.M
)  # a `wrong:` / `risky:` finding line, a numbered one too (`1. risky: <finding>`)
# a criteria line still open, with any separator (`- C2 routing: NOT DONE`, `- C2 NOT DONE, no code`, `- C2 - NOT DONE`): no CHECK-ERROR-only result.
# Only history does not count: a finished status first, then `was NOT DONE` (`- C2 routing: done, was NOT DONE in round 1`)
CHECK_ERROR_NOT_DONE_RE = re.compile(
    r"^[^\w\n]*(?:\d+[^\w\n]*)?C\d+\b(?:[^\n]*(?<!\bwas )(?<!\bwere )(?<!\bbeen )|(?:(?!\b(?i:done|pass|met)\b)[^\n])*)\bNOT DONE\b", re.M
)
# a line whose status word is open, the criterion labelled or not (`- No new literal: NOT DONE`, `- C3 UNCLEAR`): never a clean DONE report
OPEN_STATUS_RE = re.compile(r"(?:\bC\d+|:|[-\u2013\u2014])\s*[^\w\s]*(?:NOT DONE|UNCLEAR)\b")
PLAN_OR_SPEC_RE = re.compile(
    rf"^\W*(?:{re.escape(PLAN_ERROR)}|{re.escape(SPEC_CONFLICT)})\W*:", re.I | re.M
)  # a plan or spec line routes elsewhere (steps_review)
STATUS_FENCE_RE = re.compile(
    rf"^```{re.escape(STATUS_FENCE)}[ \t]*\n(.*?)^```[ \t]*$", re.M | re.S
)  # the one fenced status block of a report: its opening line, the JSON body, the closing line
VERDICT_LINE_PLAIN_RE = re.compile(r"^\s*VERDICT\s*:", re.M)  # a report line that names its verdict, plain
VERDICT_LINE_BOLD_RE = re.compile(r"^\s*\**VERDICT\**\s*:", re.M)  # the same line, plain or bold markdown (`**VERDICT**:`)


def has_verdict_line(text) -> bool:
    """True when a report has a plain `VERDICT:` line (the cli_orch reading of a report file)."""
    return bool(VERDICT_LINE_PLAIN_RE.search(text))


def has_bold_verdict_line(text) -> bool:
    """True when a report has a `VERDICT:` line, plain or bold markdown (the provider_vibe reading: a stub has none)."""
    return bool(VERDICT_LINE_BOLD_RE.search(text))


UNVERIFIED_RE = re.compile(
    r"^\s*(?:UNVERIFIED|PARTIAL)\b|^\s*VERDICT\s*:\s*PASS\W+(?:partial|unverified)\b", re.I | re.M
)  # web-tester.md: a UI check that could not run or skipped items


FINDING_SKIP_RE = re.compile(FINDING_SKIP_PATTERN, re.I)


def is_unclear(reason) -> bool:
    """True when the report reason is one the auto retry runs for: no verdict line, no report file, a FAIL without findings, or a run killed by a signal."""
    return code_of_reason(reason) != CODE_OTHER


def missing_note(role, reason, commits=()) -> str:
    """The retry prompt for an unclear report: names the missing line and the words the role may answer with. A dev that wrote no report also gets the commits its job branch holds."""
    allowed, _ = ROLES[role]
    words = "|".join(allowed)
    code = code_of_reason(reason)
    if code == CODE_NO_REPORT:
        note = f"the previous run wrote no report file: write it with the command the brief names, verdict {words}"
        if role == DEV and commits:
            note += DEV_COMMITS_NOTE.format(commits="; ".join(commits))
        return note
    if code == CODE_STUB:
        return "the previous FAIL report had no finding: list each finding as file:line, scenario, severity"
    if code == CODE_UNPROVEN:
        return UNPROVEN_NOTE
    if code == CODE_CHECK_ERROR:
        return "the previous FAIL report named a CHECK-ERROR and no finding: repeat that check from the job worktree, then write the verdict again"
    return f"the previous report had no `VERDICT:` line: write it with the command the brief names, verdict {words}; no other word counts"


def _partial_ui_pass(role, m, text):
    return bool(m) and m.group(1) == "PASS" and role == WEB_TESTER and bool(UNVERIFIED_RE.search(text))


UX_UNVERIFIED_RE = re.compile(
    r"^\s*UNVERIFIED\s*:\s*(?!none\b)\S", re.I | re.M
)  # a screen named after the marker; `UNVERIFIED: none` and prose starting with "Partial" do not count


def _unverified_clean(role, m, text):
    """True for a UX audit that says CLEAN yet lists UNVERIFIED screens: a changed screen nobody saw is no clean audit."""
    return bool(m) and m.group(1) == CLEAN and role == UX_REVIEWER and bool(UX_UNVERIFIED_RE.search(text))


def is_nit_only_fail(text) -> bool:
    """True for a report whose counts line says `wrong 0, risky 0, nit N` (N>0) and no line says `wrong N` or `wrong 0, risky N` (N>0): nits only, no defect."""
    return bool(NIT_ONLY_RE.search(text)) and not WRONG_NONZERO_RE.search(text) and not WRONG_BULLET_RE.search(text) and not CITED_BULLET_RE.search(text)


def _names_open_defect(text) -> bool:
    """True when a report names an open defect: a wrong or risky count or bullet, a cited bullet, a security ESCALATE,
    or a criteria line still NOT DONE. Shared by _done_zero_counts and _check_error_only."""
    return bool(
        WRONG_NONZERO_RE.search(text)
        or WRONG_BULLET_RE.search(text)
        or CITED_BULLET_RE.search(text)
        or CHECK_ERROR_DEFECT_RE.search(text)
        or CHECK_ERROR_ESCALATE_RE.search(text)
        or CHECK_ERROR_NOT_DONE_RE.search(text)
    )


def _done_zero_counts(role, m, text) -> bool:
    """True for a reviewer `VERDICT: DONE` with the counts line `wrong 0, risky 0, nit 0`, no open defect (see _names_open_defect),
    no open criterion status (OPEN_STATUS_RE) and no ESCALATE, CHECK-ERROR, PLAN-ERROR or SPEC-CONFLICT line: a clean report written with the wrong word."""
    if not (bool(m) and m.group(1) == DONE and role == REVIEWER):
        return False
    if not ZERO_COUNTS_RE.search(text):
        return False
    if _names_open_defect(text) or OPEN_STATUS_RE.search(text):
        return False
    return not (ESCALATE_LINE_RE.search(text) or CHECK_ERROR_RE.search(text) or PLAN_OR_SPEC_RE.search(text))


def _reviewer_undefined_escalate(role, m, text):
    """True for a reviewer ESCALATE with no `ESCALATE:` security line, no defect named as file:line and no unchecked list: nothing for the dev to act on, so the reviewer runs once more."""
    if not m or m.group(1) != ESCALATE or role != "reviewer":
        return False
    return not (ESCALATE_LINE_RE.search(text) or ESCALATE_DEFECT_RE.search(text) or unchecked_of(text))


def finding_lines(text):
    """The findings of a report: its non-blank lines that are no VERDICT, counts or REPORT line, stripped, in order. The status block is no finding."""
    body = STATUS_FENCE_RE.sub("", text)
    return [ln.strip() for ln in body.splitlines() if ln.strip() and not FINDING_SKIP_RE.match(ln.strip())]


FINISHED_WORK_RE = re.compile(  # a backlog-notes line that reports a criterion as finished: no open follow-up (reports_finished_work)
    r"^\W*(?:task-\d+(?:\s+(?:nit|risky))?(?:\s*\([^)]*\))?\s*:?\s*)?"  # optional task label: `task-8 nit (x):`
    r"(?:(?:nit|risky)\s*:?\s*)?"  # optional nit or risky prefix
    r"C\d+\b\s*:\s*(?:DONE|PASS|MET)\.?(?:\s*\[[^\]\n]*\])?\s*$"  # the status directly after the label's colon, then at most a full stop and one `[...]` note, then the end of the line; NOT DONE, text between the label and the status, and a line ending in a bare DONE never match
)


def reports_finished_work(line: str) -> bool:
    """True when a backlog-notes line reports a criterion as finished: the status (DONE, PASS or MET) must follow the criterion label's colon directly, then at most a full stop and one `[...]` note, then the end of the line. So it is no open follow-up. `NOT DONE`, text between the label and the status, a bare line ending in DONE and any text after the status never match."""
    return FINISHED_WORK_RE.match(" ".join(line.split())) is not None


def _has_finding(text):
    """True when a report holds a non-blank line that is no VERDICT, counts or REPORT line."""
    return bool(finding_lines(text))


def _check_error_only(role, m, text):
    """True for a reviewer FAIL whose only finding is a CHECK-ERROR line: counts 0 wrong and 0 risky, no defect bullet, no security ESCALATE, no PLAN-ERROR or SPEC-CONFLICT."""
    if not (bool(m) and m.group(1) == FAIL and role == REVIEWER and CHECK_ERROR_RE.search(text) and CHECK_ERROR_COUNTS_RE.search(text)):
        return False
    return not (
        _names_open_defect(text)
        or PLAN_OR_SPEC_RE.search(text)
        or any(ESCALATE_DEFECT_RE.search(ln) and not CHECK_ERROR_RE.search(ln) for ln in text.splitlines())
    )


def _reviewer_stub(role, m, text):
    """True for a reviewer FAIL with no finding line: nothing for the dev to act on, so the reviewer runs once more."""
    return bool(m) and m.group(1) == FAIL and role == REVIEWER and not _has_finding(text)


def status_block(text) -> dict | None:
    """-> the report's status block: its JSON object with only the well-typed fields, or None. None for no fence, two or more fences, not an object, a verdict that is missing or unknown."""
    fences = STATUS_FENCE_RE.findall(text or "")
    if len(fences) != 1:
        return None
    try:
        data = json.loads(fences[0])
    except (ValueError, RecursionError):
        return None
    if not isinstance(data, dict):
        return None
    word = data.get(MARK_VERDICT)
    if not isinstance(word, str) or word not in VERDICT_STRICTNESS:
        return None
    block: dict[str, Any] = {MARK_VERDICT: word}
    for key, kind in MARK_TYPES.items():
        value: Any = data.get(key)
        if not isinstance(value, kind):
            continue
        if key == MARK_COUNTS and not _int_counts(value):
            continue
        if not mark_shape_ok(key, value):
            continue
        block[key] = value
    block.pop(MARK_FINDINGS_ERROR, None)  # computed by _add_findings, never the agent's own value
    _add_findings(data, block)
    return block


def unchecked_of(text: str) -> list[str]:
    """-> the parts of the work that the report TEXT says were not checked: the UNCHECKED_KEY list of its status block, the only place that counts. A value
    that is no list of texts, and a single block that cannot be read, count as one entry, so a slip in the JSON never hides what is left."""
    fences = STATUS_FENCE_RE.findall(text or "")
    if len(fences) != 1:
        return []
    if status_block(text) is None:
        return ["the status block cannot be read"]
    value = json.loads(fences[0]).get(UNCHECKED_KEY) or []
    if not isinstance(value, list) or not all(isinstance(part, str) for part in value):
        return [f"{UNCHECKED_KEY} is no list of texts: {json.dumps(value)}"]
    return [part.strip() for part in value if part.strip()]


def _add_findings(data: dict, block: dict) -> None:
    """Adds the findings of the raw status object DATA to BLOCK: the well-formed list with the counts derived from it. A malformed list, or no list
    under risky or nit counts, sets MARK_FINDINGS_ERROR instead."""
    if FINDINGS_KEY in data:
        error = findings_error(data[FINDINGS_KEY])
        if error:
            block[MARK_FINDINGS_ERROR] = error
        else:
            block[FINDINGS_KEY] = data[FINDINGS_KEY]
            block[MARK_COUNTS] = findings_counts(data[FINDINGS_KEY])
        return
    counts = block.get(MARK_COUNTS, {})
    if counts.get(SEVERITY_RISKY, 0) or counts.get(SEVERITY_NIT, 0):
        block[MARK_FINDINGS_ERROR] = f"counts give {SEVERITY_RISKY} or {SEVERITY_NIT} but the status block has no {FINDINGS_KEY} list"


def _int_counts(counts: object) -> bool:
    """True when every count of a counts mark is an int (a bool is no count)."""
    return isinstance(counts, dict) and all(isinstance(n, int) and not isinstance(n, bool) for n in counts.values())


def _is_manual_row(row: object) -> bool:
    """-> True for one answer of an acceptance reviewer: the item number, a word of MANUAL_ANSWERS and its evidence."""
    if not isinstance(row, dict) or not isinstance(row.get("item"), int) or isinstance(row["item"], bool):
        return False
    return row.get("answer") in MANUAL_ANSWERS and isinstance(row.get("evidence"), str) and bool(row["evidence"].strip())


def _is_answer_row(row: object, words: tuple[str, ...] = ()) -> bool:
    """-> True for one answer to a finding: its id, a reason and, when WORDS are given, one of them as the answer."""
    if not isinstance(row, dict) or not all(isinstance(row.get(key), str) and row[key].strip() for key in (FINDING_ID_KEY, "reason")):
        return False
    return not words or row.get("answer") in words


def mark_shape_ok(key, value) -> bool:
    """True when a dict mark has the keys its readers index: plan_gap {cause, text} (or {} for no gap), gate {kind, why}, both str;
    manual rows {item, answer, evidence}; earlier rows {id, answer, reason}, dropped rows {id, reason}. Other marks: True. Call after the type check."""
    if key == MARK_PLAN_GAP:
        return value == {} or (isinstance(value.get("cause"), str) and isinstance(value.get("text"), str))
    if key == MARK_GATE:
        return isinstance(value.get("kind"), str) and isinstance(value.get("why"), str)
    if key == MARK_MANUAL:
        return all(_is_manual_row(row) for row in value)
    if key == MARK_EARLIER:
        return all(_is_answer_row(row, EARLIER_ANSWERS) for row in value)
    if key == MARK_DROPPED:
        return all(_is_answer_row(row) for row in value)
    return True


def block_int(text, key) -> int | None:
    """-> the int the status block of TEXT gives for KEY (a bool is no int), or None when there is no block or no such int."""
    block = status_block(text)
    value = block.get(key) if block else None
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def stricter_verdict(word, text, allowed=tuple(VERDICT_STRICTNESS)) -> str:
    """-> WORD, the verdict read from the report text, or the status block's word when that word is in ALLOWED and stricter. An empty WORD (no
    verdict line) takes the block's word when that word is in ALLOWED. No block, a bad block or a WORD outside VERDICT_STRICTNESS: WORD. A block
    word that differs and is not stricter keeps WORD."""
    block = status_block(text)
    if block is None:
        return word
    block_word = block[MARK_VERDICT]
    if block_word not in allowed:
        return word
    if not word:  # no verdict line: the block's word is the only verdict the text gives, unless it cannot raise the rank (DONE)
        return block_word if VERDICT_STRICTNESS[block_word] > VERDICT_STRICTNESS[DONE] else word
    if block_word == word or word not in VERDICT_STRICTNESS:
        return word
    return max(word, block_word, key=VERDICT_STRICTNESS.__getitem__)


def block_defects(block) -> bool:
    """True when a status block counts a wrong or a risky finding: the zero-count readings are then off."""
    counts = block.get(MARK_COUNTS, {}) if block else {}
    return counts.get("wrong", 0) > 0 or counts.get("risky", 0) > 0


def _with_block(result, block, allowed, safe, report_word) -> tuple[str, str]:
    """The status block's verdict against the report's: the stricter one wins. A success word, or a word the role may not use, counts as the role's safe verdict. A block never loosens. A block repeating the report's `VERDICT:` word changes nothing, whatever the guards made of it; an unlabelled report is compared on the word read from it."""
    line_word, _ = result
    block_word = block[MARK_VERDICT]
    # checked on the block's own word, before a success word turns into the safe verdict; the report's word and the line word both count
    if block_word in (report_word, line_word):
        return result
    if block_word in SUCCESS_VERDICTS or block_word not in allowed:
        block_word = safe
    if block_word == line_word:
        return result
    kept = max(line_word, block_word, key=VERDICT_STRICTNESS.__getitem__)
    if kept == line_word:  # the block did not raise the rank: the original result, with its reason, stays
        return result
    return kept, f"status block {block_word} vs report line {line_word}: {kept} kept, the stricter"


def verdict(role, text, report_id="") -> tuple[str, str]:
    """-> (verdict, reason). `VERDICT: X` on its own line wins; a report without it is unclear and gives the role's safe verdict: no word of its prose counts. A status block can only make the result stricter."""
    allowed, safe = ROLES[role]
    block = status_block(text)
    if role == MERGER:
        need = NEED_LINE_RE.search(text)
        if need:  # a NEED line flags the stage even when the report also says FAIL or DONE: never a silent pass or a merge-fix
            return BLOCKED, f"merger {NEED}: {need.group(1).strip()[:NEED_MAX]}"
        if block is not None and block.get(MARK_NEED):
            return BLOCKED, f"merger {NEED} (status block): {block[MARK_NEED][:NEED_MAX]}"
    m = re.search(rf"^\s*VERDICT\s*:\s*({re.escape(PASS_WITH_MANUAL)}|[A-Z]+)", text, re.M)  # the hyphenated word first: `[A-Z]+` alone would read it as PASS
    if _unverified_clean(role, m, text):
        result = FIXES, "UX audit CLEAN with UNVERIFIED screens: the missing flow or check is a fix item"
    elif _partial_ui_pass(role, m, text):
        result = BLOCKED, "UI check partial or not run: a PASS needs every checklist item verified"
    elif m:  # an explicit line decides, even a wrong one (then the safe verdict)
        result = _explicit_verdict(role, m, text, report_id, allowed, safe, block_defects(block))
    else:
        result = _unlabelled_verdict(role, text, safe)
    if block is None:
        return _uncounted_nit(role, result, text, safe)
    result = _with_block(result, block, allowed, safe, m.group(1) if m else None)
    if role in AUDITORS:
        return _audit_verdict(role, result, block)
    return _findings_verdict(role, result, block, text, safe)


def _uncounted_nit(role, result, text, safe) -> tuple[str, str]:
    """RESULT of a report with no readable status block. A reviewer success whose counts line has a nit gives the role's safe verdict with the
    findings reason: the nit is in no list, so the store would lose it."""
    if role == REVIEWER and result[0] in SUCCESS_VERDICTS and NIT_ONLY_RE.search(text):
        return safe, f"{FINDINGS_ERROR_REASON}: the counts line has a nit but the report has no valid status block"
    return result


def _audit_verdict(role, result, block) -> tuple[str, str]:
    """RESULT, the auditor verdict; its CLEAN over a wrong or risky finding of the status block is FIXES. An examiner has a list of its own (examiner.judge)."""
    if role != EXAMINER and result[0] == CLEAN and has_blocking(block.get(FINDINGS_KEY, [])):
        return FIXES, FINDINGS_OVER_CLEAN_REASON
    return result


def _findings_verdict(role, result, block, text, safe) -> tuple[str, str]:
    """RESULT, the reviewer verdict with the status block's findings (findings.py). A malformed list, or a wrong or risky finding, never gives a
    success word: the role's safe verdict. A well-formed list of inherited and nit findings gives PASS over a FAIL line unless the report has a
    PLAN-ERROR, SPEC-CONFLICT, CHECK-ERROR or ESCALATE line, or its counts line has a wrong or risky finding the list does not hold."""
    word, _ = result
    if role != REVIEWER:
        return result
    if MARK_FINDINGS_ERROR in block:
        return (safe, f"{FINDINGS_ERROR_REASON}: {block[MARK_FINDINGS_ERROR]}") if word in SUCCESS_VERDICTS else result
    items = block.get(FINDINGS_KEY)
    if not items:  # no list (or an empty one): today's verdict
        return result
    if has_blocking(items):
        return (safe, FINDINGS_BLOCK_REASON) if word in SUCCESS_VERDICTS else result
    if word == FAIL and not (PLAN_OR_SPEC_RE.search(text) or CHECK_ERROR_RE.search(text) or ESCALATE_LINE_RE.search(text) or WRONG_NONZERO_RE.search(text)):
        return PASS, FINDINGS_OVER_FAIL_REASON
    return result


def _explicit_verdict(role, m, text, report_id, allowed, safe, block_defect=False) -> tuple[str, str]:
    """Verdict of a report with a `VERDICT: X` line: the wrong-word, stub and allowed-set checks. A status block with a wrong or risky count
    turns the zero-count readings off."""
    if not block_defect and _done_zero_counts(role, m, text):
        return (
            "PASS",
            f"done_normalised: reviewer DONE with wrong 0, risky 0, nit 0 and no defect line: PASS, report {report_id or '-'}",
        )  # a reviewer that wrote DONE for a clean report: the rubric words are PASS, FAIL, ESCALATE
    if not block_defect and _check_error_only(role, m, text):
        return FAIL, CHECK_ERROR_REASON  # the harness check did not run: unclear, the auto retry reruns the reviewer once (cli_orch_verdicts._auto_retry)
    if _reviewer_stub(role, m, text) or _reviewer_undefined_escalate(role, m, text):
        return FAIL, STUB_REASON  # no finding line (FAIL) or no defect at file:line (ESCALATE): unclear, the auto retry runs the reviewer once more
    if m.group(1) in allowed:
        return m.group(1), "report line"
    return safe, f"verdict {m.group(1)} not valid for {role}"


def _crash_line(text) -> str:
    """-> the last line of a script step's output that ends in an interpreter error (a traceback, an exception line, a file python cannot open), else ""."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return ""
    return lines[-1] if TRACEBACK_HEADER in lines or CRASH_LINE_RE.match(lines[-1]) else ""


def _unlabelled_verdict(role, text, safe) -> tuple[str, str]:
    """Verdict of a report without a `VERDICT:` line: BLOCKED for a crashed script step, else the safe verdict."""
    if role == SCRIPT and (crash := _crash_line(text)):  # the step's own program broke: the lead or the fixer repairs it, no dev run can
        return BLOCKED, f"{SCRIPT_CRASH_REASON}: {crash}"
    return safe, NO_VERDICT_REASON
