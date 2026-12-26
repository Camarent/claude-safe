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
from .configuration.verdicts import (
    CHECK_ERROR_REASON,
    CODE_CHECK_ERROR,
    CODE_NO_REPORT,
    CODE_OTHER,
    CODE_STUB,
    DEV_COMMITS_NOTE,
    FINDING_SKIP_PATTERN,
    FINDINGS_BLOCK_REASON,
    FINDINGS_ERROR_REASON,
    FINDINGS_KEY,
    FINDINGS_OVER_FAIL_REASON,
    KILLED_RC,
    MARK_COUNTS,
    MARK_FINDINGS_ERROR,
    MARK_GATE,
    MARK_NEED,
    MARK_PLAN_GAP,
    MARK_TYPES,
    MARK_VERDICT,
    NEED_MAX,
    NO_VERDICT_REASON,
    PLAN_ERROR,
    SEVERITY_NIT,
    SEVERITY_RISKY,
    SPEC_CONFLICT,
    STATUS_FENCE,
    STUB_REASON,
    SUCCESS_VERDICTS,
    UNCLEAR_REASONS,
    VERDICT_STRICTNESS,
)
from .event_cause import code_of_reason
from .findings import findings_counts, findings_error, has_blocking

__all__ = ["AUDITORS", "KILLED_RC", "UNCLEAR_REASONS"]  # re-exported for the other modules; the other imports above are used here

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
ZERO_TAIL_LINES = 8  # the wrong-0 counts line sits among the last lines of a reviewer report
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
CHECK_ERROR_NOT_DONE_RE = re.compile(
    r"^[^\w\n]*(?:\d+[^\w\n]*)?C\d+\b[^\n]*\bNOT DONE\b", re.M
)  # a criteria line (`- C2 routing: NOT DONE, ...`) still open: no CHECK-ERROR-only result
PLAN_OR_SPEC_RE = re.compile(
    rf"^\W*(?:{re.escape(PLAN_ERROR)}|{re.escape(SPEC_CONFLICT)})\W*:", re.I | re.M
)  # a plan or spec line routes elsewhere (steps_review)
FINAL_WORD_RE = re.compile(r"^\W*([A-Z]+)\W*$")  # a bare status word alone on the last non-empty line, e.g. `DONE` or `**FAIL**`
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


def _final_word(text):
    """The bare word on the last non-empty line of a report, or None."""
    lines = [ln for ln in text.splitlines() if ln.strip()]
    m = FINAL_WORD_RE.match(lines[-1]) if lines else None
    return m.group(1) if m else None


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
        note = f"the previous run wrote no report file: write it, its first line `VERDICT: {words}`"
        if role == DEV and commits:
            note += DEV_COMMITS_NOTE.format(commits="; ".join(commits))
        return note
    if code == CODE_STUB:
        return "the previous FAIL report had no finding: list each finding as file:line, scenario, severity"
    if code == CODE_CHECK_ERROR:
        return "the previous FAIL report named a CHECK-ERROR and no finding: repeat that check from the job worktree, then write the verdict again"
    return f"the previous report had no `VERDICT:` line: put `VERDICT: {words}` on its own line in the report (the first line, as the brief says); no other word counts"


def _dev_heuristic_done(role, text):
    return (
        role == DEV
        and not re.search(rf"\b({BLOCKED}|cannot|unable to)\b", text, re.I)
        and (re.search(r"\b(pass|passed|passes|green)\b", text, re.I) or re.search(r"\bOK\b", text))
    )


def _partial_ui_pass(role, m, text):
    return bool(m) and m.group(1) == "PASS" and role == WEB_TESTER and bool(UNVERIFIED_RE.search(text))


UX_UNVERIFIED_RE = re.compile(
    r"^\s*UNVERIFIED\s*:\s*(?!none\b)\S", re.I | re.M
)  # a screen named after the marker; `UNVERIFIED: none` and prose starting with "Partial" do not count


def _unverified_clean(role, m, text):
    """True for a UX audit that says CLEAN yet lists UNVERIFIED screens: a changed screen nobody saw is no clean audit."""
    return bool(m) and m.group(1) == CLEAN and role == UX_REVIEWER and bool(UX_UNVERIFIED_RE.search(text))


def _zero_wrong_downgrade(role, m, text):
    """True for a reviewer ESCALATE with `wrong 0, risky 0, nit 0` among the last lines, no finding `wrong N` (N>0) and no `ESCALATE:` line: nothing to fix, PASS with notes."""
    if not (bool(m) and m.group(1) == ESCALATE and role == "reviewer"):
        return False
    lines = [ln for ln in text.splitlines() if ln.strip()]
    tail = "\n".join(lines[-ZERO_TAIL_LINES:])
    return bool(ZERO_COUNTS_RE.search(tail)) and not WRONG_NONZERO_RE.search(text) and not ESCALATE_LINE_RE.search(text)


def is_nit_only_fail(text) -> bool:
    """True for a report whose counts line says `wrong 0, risky 0, nit N` (N>0) and no line says `wrong N` or `wrong 0, risky N` (N>0): nits only, no defect."""
    return bool(NIT_ONLY_RE.search(text)) and not WRONG_NONZERO_RE.search(text) and not WRONG_BULLET_RE.search(text) and not CITED_BULLET_RE.search(text)


def _reviewer_undefined_escalate(role, m, text):
    """True for a reviewer ESCALATE with no `ESCALATE:` security line and no defect named as file:line: nothing for the dev to act on, so the reviewer runs once more."""
    return bool(m) and m.group(1) == ESCALATE and role == "reviewer" and not ESCALATE_LINE_RE.search(text) and not ESCALATE_DEFECT_RE.search(text)


def finding_lines(text):
    """The findings of a report: its non-blank lines that are no VERDICT, counts or REPORT line, stripped, in order. The status block is no finding."""
    body = STATUS_FENCE_RE.sub("", text)
    return [ln.strip() for ln in body.splitlines() if ln.strip() and not FINDING_SKIP_RE.match(ln.strip())]


FINDINGS_HEADING_RE = re.compile(r"^\W*findings\W*$", re.I)  # the `Findings:` heading line of a reviewer report, plain or markdown
LIST_ITEM_RE = re.compile(r"^(?:[-*]|\d+\.)\s+(.*)$")  # an unindented list item: dash, star or `N.`; group 1 is its text
FINDING_START_RE = re.compile(r"^(?:nit|risky)\b", re.I)  # an unbulleted line that opens a finding, matched on the stripped line
FINISHED_WORK_RE = re.compile(  # a backlog-notes line that reports a criterion as finished: no open follow-up (reports_finished_work)
    r"^\W*(?:task-\d+(?:\s+(?:nit|risky))?(?:\s*\([^)]*\))?\s*:?\s*)?"  # optional task label: `task-8 nit (x):`
    r"(?:(?:nit|risky)\s*:?\s*)?"  # optional nit or risky prefix
    r"C\d+\b\s*:\s*(?:DONE|PASS|MET)\.?(?:\s*\[[^\]\n]*\])?\s*$"  # the status directly after the label's colon, then at most a full stop and one `[...]` note, then the end of the line; NOT DONE, text between the label and the status, and a line ending in a bare DONE never match
)


def _section_items(lines, start):
    """The findings section from lines[start:]: list items and `nit`/`risky` lines open an item, an indented line joins the item above, a blank line ends the join, a non-indented non-item line after an item ends the section. -> (items, owned): items are (first line, item with its joined lines), owned the line indexes an item holds."""
    items: list[tuple[str, str]] = []
    owned: set[int] = set()
    open_item = False
    for i in range(start, len(lines)):
        ln = lines[i]
        stripped = ln.strip()
        m = LIST_ITEM_RE.match(ln)
        if m:
            head = m.group(1).strip()
            items.append((head, head))
            owned.add(i)
            open_item = True
        elif open_item and stripped and ln[0].isspace():
            head, body = items[-1]
            items[-1] = (head, f"{body} {stripped}")
            owned.add(i)
        elif FINDING_START_RE.match(stripped):
            items.append((stripped, stripped))
            owned.add(i)
            open_item = True
        elif not stripped:
            open_item = False
        elif items and not ln[0].isspace():
            break
    return items, owned


def _open_items(items, skipped: list[str] | None) -> list[str]:
    """The bodies of the items whose first line reports no finished work (reports_finished_work); a dropped item's whole body (first line and joined lines) is appended to `skipped` when given."""
    kept: list[str] = []
    for head, body in items:
        if reports_finished_work(head):
            if skipped is not None:
                skipped.append(body)
        else:
            kept.append(body)
    return kept


def _flat_item(lines, owned, skipped: list[str] | None) -> list[str]:
    """The no-item fallback: one string, the open finding lines (no owned, blank, heading, skipped or finished-work line) joined by spaces; [] when none is left."""
    flat: list[str] = []
    for i, ln in enumerate(lines):
        stripped = ln.strip()
        if i in owned or not stripped or FINDINGS_HEADING_RE.match(stripped) or FINDING_SKIP_RE.match(stripped):
            continue
        if reports_finished_work(stripped):
            if skipped is not None:
                skipped.append(stripped)
            continue
        flat.append(stripped)
    return [" ".join(flat)] if flat else []


def nit_items(text, skipped: list[str] | None = None) -> list[str]:
    """One string per open finding of a report: the list items after its `Findings:` heading, or every list item when there is none. A line starting with `nit` or `risky` is an item too. An indented line joins the item above it; a blank line ends that join. The findings section ends at the first non-indented line that is no item and follows an item. An item whose first line reports finished work (reports_finished_work) is dropped whole, its indented lines too; its whole body (first line and joined lines) is appended to `skipped` when given. The `Findings:` heading line is never a finding. A report with no list item gives one string, its open finding_lines joined by spaces; a report with no open finding gives []. Under a `Findings:` heading the fallback runs only when the section holds no item, so lines after the section are never findings."""
    lines = STATUS_FENCE_RE.sub("", text).splitlines()
    heading = next((i for i, ln in enumerate(lines) if FINDINGS_HEADING_RE.match(ln.strip())), None)
    items, owned = _section_items(lines, 0 if heading is None else heading + 1)
    kept = _open_items(items, skipped)
    if kept or (items and heading is not None):
        return kept
    return _flat_item(lines, owned, skipped)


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
        WRONG_NONZERO_RE.search(text)
        or WRONG_BULLET_RE.search(text)
        or CITED_BULLET_RE.search(text)
        or CHECK_ERROR_DEFECT_RE.search(text)
        or CHECK_ERROR_ESCALATE_RE.search(text)
        or CHECK_ERROR_NOT_DONE_RE.search(text)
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


def mark_shape_ok(key, value) -> bool:
    """True when a dict mark has the keys its readers index: plan_gap {cause, text} (or {} for no gap), gate {kind, why}, both str. Other marks: True. Call after the type check."""
    if key == MARK_PLAN_GAP:
        return value == {} or (isinstance(value.get("cause"), str) and isinstance(value.get("text"), str))
    if key == MARK_GATE:
        return isinstance(value.get("kind"), str) and isinstance(value.get("why"), str)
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
    """True when a status block counts a wrong or a risky finding: the zero-count downgrades are then off."""
    counts = block.get(MARK_COUNTS, {}) if block else {}
    return counts.get("wrong", 0) > 0 or counts.get("risky", 0) > 0


def _with_block(result, block, allowed, safe, report_word) -> tuple[str, str]:
    """The status block's verdict against the report's: the stricter one wins. A success word, or a word the role may not use, counts as the role's safe verdict. A block never loosens. A block repeating the report's `VERDICT:` word changes nothing, whatever the guards made of it; an unlabelled report is compared on the word read from it."""
    line_word, _ = result
    block_word = block[MARK_VERDICT]
    # checked on the block's own word, before a success word turns into the safe verdict; the report's word and the line word (a downgraded ESCALATE) both count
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
    """-> (verdict, reason). `VERDICT: X` on its own line wins; else ESCALATE:/dev heuristics; unclear = the role's safe verdict. A status block can only make the result stricter."""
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
        result = _unlabelled_verdict(role, text, allowed, safe)
    if block is None:
        return result
    result = _with_block(result, block, allowed, safe, m.group(1) if m else None)
    return _findings_verdict(role, result, block, text, safe)


def _findings_verdict(role, result, block, text, safe) -> tuple[str, str]:
    """RESULT, the reviewer verdict with the status block's findings (findings.py). A malformed list, or a wrong or risky finding, never gives a
    success word: the role's safe verdict. A well-formed list of inherited and nit findings gives PASS over a FAIL line unless the report has a
    PLAN-ERROR, SPEC-CONFLICT, CHECK-ERROR or ESCALATE line."""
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
    if word == FAIL and not (PLAN_OR_SPEC_RE.search(text) or CHECK_ERROR_RE.search(text) or ESCALATE_LINE_RE.search(text)):
        return PASS, FINDINGS_OVER_FAIL_REASON
    return result


def _explicit_verdict(role, m, text, report_id, allowed, safe, block_defect=False) -> tuple[str, str]:
    """Verdict of a report with a `VERDICT: X` line: the downgrade, stub and allowed-set checks. A status block with a wrong or risky count
    turns the zero-count downgrade off."""
    if not block_defect and _zero_wrong_downgrade(role, m, text):
        return (
            "PASS",
            f"escalate_downgraded: ESCALATE with wrong 0, risky 0, nit 0 and no security line: PASS with notes, report {report_id or '-'}",
        )  # nothing to fix: a second paid review would only repeat it
    if not block_defect and _check_error_only(role, m, text):
        return FAIL, CHECK_ERROR_REASON  # the harness check did not run: unclear, the auto retry reruns the reviewer once (cli_orch_verdicts._auto_retry)
    if _reviewer_stub(role, m, text) or _reviewer_undefined_escalate(role, m, text):
        return FAIL, STUB_REASON  # no finding line (FAIL) or no defect at file:line (ESCALATE): unclear, the auto retry runs the reviewer once more
    if m.group(1) in allowed:
        return m.group(1), "report line"
    return safe, f"verdict {m.group(1)} not valid for {role}"


def _unlabelled_verdict(role, text, allowed, safe) -> tuple[str, str]:
    """Verdict of a report without a `VERDICT:` line: ESCALATE:/final status word/dev heuristic, else the safe verdict."""
    if ESCALATE in allowed and ESCALATE_LINE_RE.search(text):
        return ESCALATE, "heuristic"
    final = _final_word(text)
    if final is not None and final in allowed:  # no VERDICT line, but the report ends with a bare status word the role may use
        return final, "final status line"
    if _dev_heuristic_done(role, text):
        return DONE, "heuristic"
    return safe, NO_VERDICT_REASON
