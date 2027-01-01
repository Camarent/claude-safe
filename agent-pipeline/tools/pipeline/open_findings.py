"""The blocking findings of the audits by id: what an audit report leaves open, what a fix plan or a re-audit was asked to answer, and what they answered.

A row is {id, audit, severity, place, text}, with `area: security` when the report marks it so: AUDIT is the first-pass step (`audit-sec` also for
`audit-sec-2`), so a finding keeps one reference, `audit-sec/S1`, over all rounds. The rows an audit leaves open
are in its report event (EVENT_OPEN_KEY); the rows a session must answer are in its dispatch
event (EVENT_ASKED_KEY). A dispatch without that field is of an older version and is held to nothing."""

import os
import re
from collections.abc import Iterable

from .configuration import AUDIT_ESCALATE_SUFFIX, AUDIT_STEP_PREFIX, ESCALATE, EV_DISPATCH, FIXES, ORCH_LOG
from .configuration.event_causes import EVENT_ASKED_KEY
from .configuration.exam_batches import EXAM_LOOKS_KEY
from .configuration.status_marks import (
    ANSWER_FIXED,
    ANSWER_OPEN,
    ANSWER_WRONG,
    FINDING_AREA_SECURITY,
    FINDING_ID_KEY,
    FINDING_ID_PATTERN,
    FINDINGS_KEY,
    MARK_CHECK_ERROR,
    MARK_DROPPED,
    MARK_EARLIER,
    MARK_PLAN_ERROR,
    MARK_SPEC_CONFLICT,
    SEVERITY_INHERITED,
    SEVERITY_RISKY,
    SEVERITY_WRONG,
)
from .findings import blocking
from .ranked_lines import ranked_lines
from .util import read_jsonl
from .verdicts import CHECK_ERROR_RE, PLAN_OR_SPEC_RE, status_block

WHOLE_REPORT = "ALL"  # the id that stands for a report which says FIXES and lists no finding
SAME_COMMIT_KEY = "same_commit"  # field of a row a session must answer: the job has no commit since the review that reported it, so `fixed` is no answer
AREA_KEY = "area"  # field of a finding and of its row: FINDING_AREA_SECURITY, or absent
SEC_AUDIT = f"{AUDIT_STEP_PREFIX}sec"  # the audit whose every finding is about security
TEXT_MAX = 300  # characters of a finding's text in an event and in a brief: the report holds the rest
_REAUDIT_RE = re.compile(r"-\d+$")  # `audit-arch-2`: the audit after a fix round
_REPORT_RE = re.compile(r"report-(a\d+)\.md")
_CRITERION_RE = re.compile(r"C\d+")  # the label of a done criterion in a review (`C3: NOT DONE (wrong, see F1)`): no finding id
_ID_RE = re.compile(FINDING_ID_PATTERN)
ANSWERS_SHAPE = (  # how a brief asks for the answers to the earlier findings
    f'"{MARK_EARLIER}": [{{"{FINDING_ID_KEY}": "<id>", "answer": "{ANSWER_FIXED}" | "{ANSWER_OPEN}" | "{ANSWER_WRONG}", '
    f'"reason": "<what you saw in the code>"}}]. `{ANSWER_WRONG}`: the code never had the fault.'
)


def base_audit(step: str) -> str:
    """-> the first-pass name of audit STEP: `audit-arch` for `audit-arch-opus`, `audit-arch-2` and `audit-arch-3-opus`."""
    return _REAUDIT_RE.sub("", step.removesuffix(AUDIT_ESCALATE_SUFFIX))


def ref(row: dict) -> str:
    """-> the reference of ROW in a task file and a fix plan report: `audit-sec/S1`."""
    return f"{row['audit']}/{row['id']}"


def _place(item: dict) -> str:
    file, line = item.get("file") or "", item.get("line") or 0
    return f"{file}:{line}" if file and line else file


def rows(step: str, items: Iterable[dict], text_max: int = TEXT_MAX) -> list[dict]:
    """-> one row per finding of ITEMS, the blocking ones of the report of audit STEP, its text cut to TEXT_MAX characters. One without an id of its own gets
    the next free `F<n>`."""
    items = list(items)
    taken = {item.get(FINDING_ID_KEY) for item in items}
    found: list[dict] = []
    used: set[str] = set()
    for item in items:
        given = item.get(FINDING_ID_KEY)
        if not (isinstance(given, str) and _ID_RE.fullmatch(given)) or given in used:
            given = next(name for n in range(1, len(items) * 2 + 2) if (name := f"F{n}") not in taken | used)
        used.add(given)
        text = " ".join(str(item.get("text", "")).split())[:text_max]
        area = {AREA_KEY: FINDING_AREA_SECURITY} if item.get(AREA_KEY) == FINDING_AREA_SECURITY else {}
        found.append({"id": given, "audit": base_audit(step), "severity": item.get("severity", SEVERITY_RISKY), "place": _place(item), "text": text, **area})
    return found


def whole_report(step: str) -> dict:
    """-> the one row of a report of audit STEP that says FIXES and lists no finding, so that a fix plan cannot pass it by."""
    text = "the report lists no finding by id: every blocker and should-fix item of it"
    return {"id": WHOLE_REPORT, "audit": base_audit(step), "severity": SEVERITY_RISKY, "place": "", "text": text}


def opens_round(asked: Iterable[dict]) -> bool:
    """-> True when one of the rows ASKED opens a fix round by itself: a wrong finding, a wrong or risky one about security (every one of the sec audit, and
    one another audit marks so), or a report that lists none by id, whose rank nobody knows. Any other risky one is taken along by an open round, and filed
    to the backlog otherwise."""
    return any(row["severity"] == SEVERITY_WRONG or row["id"] == WHOLE_REPORT or _is_security(row) for row in asked)


def _is_security(row: dict) -> bool:
    """-> True when ROW is a finding about security."""
    return row["audit"] == SEC_AUDIT or row.get(AREA_KEY) == FINDING_AREA_SECURITY


def listed(body: str) -> list[dict]:
    """-> the wrong and risky findings in the status block of audit report BODY."""
    return blocking((status_block(body) or {}).get(FINDINGS_KEY, []))


def ids_fault(items: list[dict]) -> str:
    """-> why the blocking findings ITEMS of a report cannot be answered by id; "" when each has its own."""
    seen: set[str] = set()
    for item in items:
        given = item.get(FINDING_ID_KEY)
        if not (isinstance(given, str) and _ID_RE.fullmatch(given)) or given == WHOLE_REPORT:
            text = str(item.get("text", ""))[:80]
            return f'a blocking finding needs an "{FINDING_ID_KEY}" of letters, digits, dot or dash, such as "S1": {text!r} has {given!r}'
        if given in seen:
            return f'two blocking findings have the "{FINDING_ID_KEY}" {given!r}: give each its own'
        seen.add(given)
    return ""


def answers(body: str) -> dict[str, str]:
    """-> {id: answer word} of a re-audit report BODY (MARK_EARLIER)."""
    return {row[FINDING_ID_KEY]: row["answer"] for row in (status_block(body) or {}).get(MARK_EARLIER, [])}


def still_open(body: str, asked: Iterable[dict]) -> list[dict]:
    """-> the rows of ASKED that re-audit report BODY does not answer as fixed or as a wrong finding: one it leaves out is open, and so is one
    answered as fixed without a commit (SAME_COMMIT_KEY). A whole report has no id to
    answer: the verdict of the re-audit says whether it is settled."""
    said = answers(body)
    settled = {False: (ANSWER_FIXED, ANSWER_WRONG), True: (ANSWER_WRONG,)}
    return [row for row in asked if said.get(row["id"], ANSWER_FIXED if row["id"] == WHOLE_REPORT else "") not in settled[bool(row.get(SAME_COMMIT_KEY))]]


def unlisted(body: str) -> list[tuple[str, str]]:
    """-> (id or "", line) for each finding the text of audit report BODY ranks as blocking and its status block neither lists as wrong, risky or inherited nor
    answers as an earlier one. A line without an id counts only when the block lists no blocking finding at all: nothing says which one it is."""
    ids = {item.get(FINDING_ID_KEY) for item in listed(body)}
    items = (status_block(body) or {}).get(FINDINGS_KEY, [])
    known = ids | set(answers(body)) | {item.get(FINDING_ID_KEY) for item in items if item["severity"] == SEVERITY_INHERITED}
    return [(name, line) for name, line in ranked_lines(body) if (name not in known if name else not ids)]


def _list_fault(body: str, text_only: list[tuple[str, str]]) -> str:
    """-> why the finding list of report BODY, whose text alone ranks TEXT_ONLY (unlisted), is refused: a blocking finding without an id, or
    one that only the text ranks as blocking; "" when it stands."""
    if fault := ids_fault(listed(body)):
        return fault
    lines = "; ".join(f"{line[:80]!r}" for _, line in text_only)
    return (
        f'the text ranks {lines} as blocking, and "{FINDINGS_KEY}" has no {SEVERITY_WRONG} or {SEVERITY_RISKY} entry for it: list it with its '
        f'"{FINDING_ID_KEY}" and that severity. Rank by what the fault does. One that is settled gets its answer in "{MARK_EARLIER}"; '
        "if it is no open finding, reword the line so that it does not start with a rank"
        if lines
        else ""
    )


def answer_fault(role_lists: bool, body: str, verdict: str, asked: list[dict] | None) -> str:
    """-> why audit report BODY with VERDICT, whose session had to answer the rows ASKED (None: nothing is known), is refused, with what to change; ""
    when it stands. ROLE_LISTS: the findings of this audit are in FINDINGS_KEY (an examiner has its own list)."""
    fault = _list_fault(body, unlisted(body)) if role_lists else ""
    if fault or verdict == ESCALATE:  # after an ESCALATE the rerun answers the earlier findings
        return fault
    if fault := _answers_fault(body, verdict, asked or ()):
        return fault
    if role_lists and verdict == FIXES and not listed(body) and ANSWER_OPEN not in answers(body).values():
        return f'{FIXES} needs each blocker ({SEVERITY_WRONG}) and should-fix ({SEVERITY_RISKY}) finding in "{FINDINGS_KEY}", with its "{FINDING_ID_KEY}"'
    return ""


def _answers_fault(body: str, verdict: str, asked: Iterable[dict]) -> str:
    """-> why the answers of audit report BODY with VERDICT to the earlier findings ASKED are refused: one is missing, or one is open under another verdict
    than FIXES; "" when they stand."""
    said = answers(body)
    if fault := _unanswered(said, asked):
        return fault
    still = [name for name, word in said.items() if word == ANSWER_OPEN]
    if still and verdict != FIXES:
        return f"{', '.join(still)} is still open: the verdict is {FIXES}"
    return ""


def _unanswered(said: dict[str, str], asked: Iterable[dict]) -> str:
    """-> why the answers SAID are refused when they leave out a finding of ASKED; "" when they answer all."""
    left = [row["id"] for row in asked if row["id"] not in said and row["id"] != WHOLE_REPORT]
    return (
        f'"{MARK_EARLIER}" answers no {", ".join(left)}: give each earlier finding the answer {ANSWER_FIXED}, {ANSWER_OPEN} or {ANSWER_WRONG}' if left else ""
    )


def _review_unlisted(body: str) -> list[tuple[str, str]]:
    """-> the lines of reviewer report BODY that rank a finding its status block does not hold; none for a report on a fault of the plan or of the harness,
    which stands in a line of its own. An open criterion next to a listed finding names that finding."""
    block = status_block(body) or {}
    if PLAN_OR_SPEC_RE.search(body) or CHECK_ERROR_RE.search(body) or any(block.get(key) for key in (MARK_PLAN_ERROR, MARK_SPEC_CONFLICT, MARK_CHECK_ERROR)):
        return []
    return [(name, line) for name, line in unlisted(body) if not (listed(body) and _CRITERION_RE.fullmatch(name))]


def review_fault(body: str, verdict: str, asked: list[dict] | None) -> str:
    """-> why reviewer report BODY with VERDICT is refused, with what to change; "" when it stands. Each blocking finding needs an id, each finding of ASKED
    (the earlier round; None or [] for a first review) an answer, and one that is open stays in the list, so that it blocks and the next round gets it."""
    if (fault := _list_fault(body, _review_unlisted(body))) or verdict == ESCALATE:  # after an ESCALATE the Sonnet reviewer answers the earlier findings
        return fault
    said = answers(body)
    if fault := _unanswered(said, asked or ()):
        return fault
    blocks = {item[FINDING_ID_KEY] for item in listed(body)}
    for row in asked or ():
        is_open = said[row["id"]] == ANSWER_OPEN
        if row.get(SAME_COMMIT_KEY) and said[row["id"]] == ANSWER_FIXED:
            return (
                f"{row['id']} is answered `{ANSWER_FIXED}`, but the job has no commit since the review that reported it: answer {ANSWER_OPEN} or {ANSWER_WRONG}"
            )
        if is_open and row["id"] not in blocks:
            return f'{row["id"]} is still open: keep it in "{FINDINGS_KEY}" with that id, as {SEVERITY_WRONG} or {SEVERITY_RISKY}'
        if not is_open and row["id"] in blocks:
            return f'{row["id"]} is answered `{said[row["id"]]}` and is in "{FINDINGS_KEY}" too: a new finding gets a new id'
    return ""


def dispatch_of(path: str) -> dict:
    """-> the dispatch event of the session that writes report file PATH (`<stage>/reports/report-a12.md`), from the stage log; {} when there is none."""
    name = _REPORT_RE.fullmatch(os.path.basename(path))
    log = os.path.join(os.path.dirname(os.path.dirname(path)), ORCH_LOG)
    if not name or not os.path.isfile(log):
        return {}
    return next((e for e in reversed(read_jsonl(log)) if e.get("ev") == EV_DISPATCH and e.get("id") == name[1]), {})


def asked_by(path: str) -> list[dict] | None:
    """-> the rows the session that writes report file PATH must answer; None when its dispatch names none."""
    return dispatch_of(path).get(EVENT_ASKED_KEY)


def looks_of(path: str) -> dict[str, list[dict]]:
    """-> {look step id: the findings it must answer} of the examiner session that writes report file PATH; {} for any other session."""
    return dispatch_of(path).get(EXAM_LOOKS_KEY) or {}


def named(value: str, asked: Iterable[dict]) -> set[str]:
    """-> the references of ASKED that VALUE names, a list with commas such as `audit-sec/S1, audit-arch-2/W1, W2`: a re-audit's name stands for its
    audit, and an id alone goes with the audit named before it, or with the only audit that has it."""
    refs = {ref(row) for row in asked}
    found: set[str] = set()
    audit = ""
    for word in re.findall(r"[\w.#/-]+", value):
        head, slash, tail = word.rpartition("/")
        if slash:
            audit = base_audit(head)
        elif any(name.startswith(f"{base_audit(word)}/") for name in refs):
            audit, tail = base_audit(word), WHOLE_REPORT  # the audit alone stands for its report, when that lists no finding
        only = [name for name in refs if name.endswith(f"/{tail}")]
        if f"{audit}/{tail}" in refs:
            found.add(f"{audit}/{tail}")
        elif not slash and len(only) == 1:
            found.add(only[0])
    return found


def dropped(body: str) -> list[dict]:
    """-> the findings that fix-plan report BODY leaves out as wrong, each {id: reference, reason}."""
    return (status_block(body) or {}).get(MARK_DROPPED, [])


def listing(asked: Iterable[dict], full: bool = True) -> str:
    """-> the rows ASKED as brief text, one line each, by reference (FULL) or by id."""
    return "\n".join(f"- `{ref(row) if full else row['id']}` ({row['severity']}{', ' + row['place'] if row['place'] else ''}): {row['text']}" for row in asked)


def earlier_clause(asked: list[dict], drops: dict[str, str], report: str) -> str:
    """-> the brief text of an audit that follows report file REPORT and must settle its findings ASKED; DROPS: {reference: reason} of those the fix plan left
    out. A report without ids has no finding to answer by id: the audit goes through its text."""
    by_id = [row for row in asked if row["id"] != WHOLE_REPORT]
    whole = (
        f" First go through each blocker and should-fix finding of {report}: one that is not fixed is still open, stays in the main section and still "
        f'blocks, whether or not its file was touched, and it goes in "{FINDINGS_KEY}" with an "{FINDING_ID_KEY}".'
        if len(by_id) < len(asked)
        else ""
    )
    listed_ones = (
        f" Answer each finding below that is still to be settled in the JSON object, whether or not its file was touched: "
        f"{ANSWERS_SHAPE} An open or unanswered one keeps the verdict {FIXES}, whatever else you write. {report} "
        f"holds the full text of each; your report takes its place, so write out each one that is still open. A new "
        f"finding gets a new id.\n{listing(by_id, full=False)}\n"
        if by_id
        else ""
    )
    why = "; ".join(f"`{row['id']}`: {drops[ref(row)]}" for row in asked if ref(row) in drops)
    return whole + listed_ones + (f" The fix plan left these out as wrong, check its reason: {why}.\n" if why else "")
