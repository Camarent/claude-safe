"""Audit intake of the nits list: each audit is offered the open nits items routed to it, answers every id fix or drop with a reason, and the answers are recorded so they are not offered again."""

import json
import logging
import os
import re
from collections.abc import Iterable

from . import exam_proof
from .audit_batch import ARCH_AGENT, SEC_AGENT
from .backlog_file import BacklogStore
from .configuration import (
    AUDIT_ESCALATE_SUFFIX,
    AUDITOR_ESCALATE,
    AUDITORS,
    BACKLOG_DETAIL_MAX,
    BLOCKED,
    CLEAN,
    ESCALATE,
    EV_REPORT,
    EV_RETRY,
    FIXES,
    SCRIPT,
    WORK_DIR,
)
from .configuration.entry_flow import EXAM_AGAIN_SUFFIX, EXAM_CAUSES_EVENT_KEY, OFF_ENTRY_SECURITY_FIELD, UNCHECKED_KEY, UNEXAMINED_KEY
from .configuration.event_causes import EVENT_ASKED_KEY, EVENT_DROPPED_KEY, EVENT_OPEN_KEY, KIND_FIX_PLAN
from .configuration.exam_batches import EXAM_LOOKS_KEY, EXAM_TRIAGE_KEY
from .configuration.status_marks import (
    ANSWER_DROP,
    ANSWER_FIX,
    FINDING_ID_KEY,
    MARK_COUNTS,
    MARK_FINDINGS_ERROR,
    MARK_NITS_ANSWERS,
    MARK_VERDICT,
    NITS_MISSING_KEY,
    NITS_RETRY_KEY,
    SEVERITY_NIT,
    SEVERITY_WRONG,
)
from .configuration.step_texts import EXAM_UNPROVEN_REASON
from .configuration.verdicts import EXAMINER, NOT_CHECKED, UX_REVIEWER
from .entry_leftovers import off_entry_lines, security_findings
from .exam_blocks import session_result
from .exam_pack import read_packs
from .examiner import Judgement, blocking_findings, finding_causes, judge
from .feature_entries import entry_of_step
from .nits_store import NitsError, file_feature_nits, nits_folder, read_nits, split_stage
from .open_findings import WHOLE_REPORT, base_audit, dropped, listed, ref, rows, still_open, unlisted, whole_report
from .steps_fields import MD_SUFFIX, audit_report_name, step_kind
from .steps_history import history
from .steps_phase import last_verdict
from .util import append_event, read_text, work_path, write_text
from .verdicts import status_block

logger = logging.getLogger(__name__)

SEC_RUNS_FLAG = "sec_runs"  # key in the audit flags: True when audit-sec runs on this pass (not combined, sec needed)
ANSWERED_SUFFIX = "-answered.json"  # sibling of the nits folder: the answered record, {item id: {"answer", "reason"}}
OFFERED_SUFFIX = ".nits.json"  # per audit report, in the audits folder: the JSON list of the nits ids the audit was offered
SECURITY_AREA = "security"  # the "area" of a finding in a security class (the reviewer findings list)
KEY_ID = "id"  # key of the item id in a nits item and in a nits answer row
KEY_ANSWER = "answer"  # key of the answer word (fix|drop) in a nits answer row
KEY_REASON = "reason"  # key of the reason in a nits answer row
KEY_AUDIT = "audit"  # key of the audit that gave the answer (its first-pass step name) in the answered record
KEY_AREA = "area"  # key of the finding area in a nits item
LEFTOVERS_KEY = "leftovers"  # report event field: the proved findings of an examiner that block nothing; the backlog gets them
ANSWERS = (ANSWER_FIX, ANSWER_DROP)
NITS_ONLY_REASON = "nits only: no wrong or risky finding, the nits stay in the report"


def sec_runs(first: list[tuple[str, str]]) -> bool:
    """-> True when the first-pass audits FIRST include audit-sec (the stage has no combined audit and needs sec)."""
    return any(ag == SEC_AGENT for _, ag in first)


def route_agent(item: dict, sec_on: bool) -> str:
    """-> the auditor that answers nits ITEM: audit-sec for a security item when audit-sec runs; otherwise audit-arch (the combined small-batch audit covers security too)."""
    return SEC_AGENT if sec_on and item.get(KEY_AREA) == SECURITY_AREA else ARCH_AGENT


def answered_path(root: str, feature: str) -> str:
    """-> the answered record of a feature: next to its nits folder."""
    return nits_folder(root, feature) + ANSWERED_SUFFIX


def read_answered(root: str, feature: str) -> dict[str, dict]:
    """-> the answered record of the feature: {item id: {"answer", "reason"}}; {} before any answer. A record that cannot be read raises NitsError naming it."""
    path = answered_path(root, feature)
    if not os.path.exists(path):
        return {}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as err:
        raise NitsError(f"answered record {path} cannot be read: {err}") from err
    if not isinstance(data, dict):
        raise NitsError(f"answered record {path} is not an object of answers")
    return data


def record_answers(root: str, stage: str, answers: dict[str, dict]) -> bool:
    """Merge ANSWERS into the answered record of the stage's feature (temp file and rename). Recording the same answers again writes nothing. -> True when the record changed."""
    if not answers:
        return False
    feature = split_stage(stage)[0]
    known = read_answered(root, feature)
    merged = {**known, **{item_id: {**known.get(item_id, {}), **row} for item_id, row in answers.items()}}
    if merged == known:
        return False
    write_text(answered_path(root, feature), json.dumps(merged, indent=2, ensure_ascii=False, sort_keys=True) + "\n")
    return True


def _open_items(root: str, stage: str) -> list[tuple[str, dict]]:
    """-> the nits items of the stage's feature that no audit has answered yet, as (id, item). An unreadable nits or answered file is logged and gives none."""
    feature = split_stage(stage)[0]
    try:
        answered = read_answered(root, feature)
        return [(item_id, item) for item_id, item in read_nits(root, feature) if item_id not in answered]
    except NitsError as err:
        logger.warning("feature %s: nits not offered to the audits: %s", feature, err)
        return []


def offered_to(items: list[tuple[str, dict]], ag: str, sec_on: bool) -> list[tuple[str, dict]]:
    """-> the (id, item) pairs of ITEMS that the auditor AG answers."""
    return [(item_id, item) for item_id, item in items if route_agent(item, sec_on) == ag]


def offer_clause(offered: list[tuple[str, dict]]) -> str:
    """-> the prompt text that names every offered nits item (id, severity, file, line, text) and the answer format; "" when none is offered."""
    if not offered:
        return ""
    listing = "; ".join(
        f"`{item_id}` ({item.get('severity', '')}, {item.get('file', '')}:{item.get('line', '')}): {item.get('text', '')}" for item_id, item in offered
    )
    return (
        f" Open nits items routed to you, answer every id: {listing}. "
        f'In the JSON object of your report add "{MARK_NITS_ANSWERS}": one object per id with "{KEY_ID}", "{KEY_ANSWER}" ("{ANSWER_FIX}": worth a fix later, a script files it to the backlog; '
        f'"{ANSWER_DROP}": not worth fixing) and a non-empty "{KEY_REASON}". An id without an answer and reason is asked again once, then the lead is asked.'
    )


def _offered_name(report_name: str) -> str:
    """-> the file name of the offered-ids list of audit report REPORT_NAME (`audit-arch.md` -> `audit-arch.nits.json`)."""
    return report_name.removesuffix(MD_SUFFIX) + OFFERED_SUFFIX


def write_offered(stage_dir: str, report_name: str | None, offered: list[tuple[str, dict]]) -> None:
    """Write the ids offered to audit REPORT_NAME next to its report (temp file and rename), so its intake checks exactly those. No report name, no file."""
    if not report_name:
        return
    write_text(work_path(stage_dir, _offered_name(report_name), create=True), json.dumps([item_id for item_id, _ in offered]) + "\n")


def read_offered(stage_dir: str, report_name: str) -> list[str]:
    """-> the nits ids offered to audit REPORT_NAME; [] when none was recorded."""
    path = work_path(stage_dir, _offered_name(report_name))
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as err:
        raise NitsError(f"offered list {path} cannot be read: {err}") from err
    if not isinstance(data, list):
        raise NitsError(f"offered list {path} is not a list of ids")
    return data


def parse_answers(body: str) -> dict[str, dict]:
    """-> {id: {"answer", "reason"}} from the status block's nits list. Entries without a string id are left out."""
    block = status_block(body)
    rows = block.get(MARK_NITS_ANSWERS) if block else None
    found: dict[str, dict] = {}
    for row in rows or []:
        if isinstance(row, dict) and isinstance(row.get(KEY_ID), str):
            found[row[KEY_ID]] = {KEY_ANSWER: row.get(KEY_ANSWER), KEY_REASON: row.get(KEY_REASON)}
    return found


def _answer_ok(row: dict) -> bool:
    """True when the answer is fix or drop and the reason is a non-empty string."""
    return row[KEY_ANSWER] in ANSWERS and isinstance(row[KEY_REASON], str) and row[KEY_REASON].strip() != ""


def split_answers(offered: list[str], answers: dict[str, dict]) -> tuple[dict[str, dict], list[str]]:
    """-> (the valid answers of the offered ids, the offered ids with no valid answer). Every offered id is checked."""
    answered = {item_id: answers[item_id] for item_id in offered if item_id in answers and _answer_ok(answers[item_id])}
    return answered, [item_id for item_id in offered if item_id not in answered]


def _retried(step: str, evs: list[dict]) -> bool:
    """True when audit STEP already had its one free nits re-run. The first pass and its Opus rerun are one audit: they share the free re-run."""
    audit = step.removesuffix(AUDIT_ESCALATE_SUFFIX)
    return any(str(e.get("task", "")).removesuffix(AUDIT_ESCALATE_SUFFIX) == audit and e.get(NITS_RETRY_KEY) for e in evs)


def intake(root: str, stage: str, stage_dir: str, step: str, report_name: str, body: str, result: tuple[str, str], evs: list[dict]) -> tuple[str, str, dict]:
    """Audit intake of one audit report (auditor roles, cli_orch.cmd_report). -> (verdict, reason, report event fields).
    Every offered id needs an answer with a reason: the answered ones are recorded; a missing one gives NITS_MISSING_KEY (the one free re-run, nits_rerun),
    or BLOCKED when the re-run already ran. An answer never changes the verdict: a note answered `fix` is filed to the backlog at the finish (settled_nits).
    Answers come from the audit report file REPORT_NAME and from BODY (the auditor's reply, which may be a summary only); BODY wins per id."""
    verdict, reason = result
    offered = read_offered(stage_dir, report_name)
    answers = parse_answers(body)
    answered, missing = split_answers(offered, answers)
    audit = base_audit(step)
    record_answers(root, stage, {item_id: {**row, KEY_AUDIT: audit} for item_id, row in answered.items()})
    if missing and _retried(step, evs):
        return BLOCKED, f"nits items without an answer and reason after the re-run: {', '.join(missing)}", {}
    return verdict, reason, {NITS_MISSING_KEY: missing} if missing else {}


def settled_nits(root: str, feature: str) -> set[str]:
    """-> the ids of the feature's nits that need no backlog entry at the finish: an audit dropped them. An unreadable record is logged and settles none, so no
    nit is lost."""
    try:
        record = read_answered(root, feature)
    except NitsError as err:
        logger.warning("feature %s: every nit counts as open: %s", feature, err)
        return set()
    return {i for i, row in record.items() if row.get(KEY_ANSWER) == ANSWER_DROP}


def file_open_nits(root: str, feature: str, store: BacklogStore) -> tuple[list[str], list[str]]:
    """File the feature's nits that no audit dropped to the backlog `store`. -> the lists of file_feature_nits."""
    return file_feature_nits(root, feature, store, settled_nits(root, feature))


def retry_event(step: str, missing: list[str]) -> dict:
    """-> the retry event that starts the one free re-run of audit STEP for its missing nits answers (NITS_RETRY_KEY)."""
    return {"ev": EV_RETRY, "task": step, NITS_RETRY_KEY: True, "note": f"{step}: nits items without an answer ({', '.join(missing)}): one free re-run"}


def nits_clause(root: str, stage: str, ag: str, flags: dict, report_name: str | None) -> str:
    """-> the prompt text naming the open nits items routed to auditor AG ("" for the others), and writes those ids next to the report REPORT_NAME (read by intake)."""
    if ag not in (SEC_AGENT, ARCH_AGENT):
        return ""
    offered = offered_to(_open_items(root, stage), ag, flags.get(SEC_RUNS_FLAG, False))
    write_offered(os.path.join(root, WORK_DIR, stage), report_name, offered)
    return offer_clause(offered)


def opus_gap(evs: list[dict], kinds: list[tuple[str, str]]) -> set[str]:
    """The kinds whose auditor said ESCALATE on the first pass: the Opus rerun runs for them."""
    return {k for k, ag in kinds if ag in AUDITOR_ESCALATE and last_verdict(evs, k) == ESCALATE}


def nits_rerun(log: str, evs: list[dict], kinds: list[tuple[str, str]], make_step) -> list[dict]:
    """The one free re-run of each audit in KINDS whose newest report left an offered nits id unanswered (NITS_MISSING_KEY). The retry event goes to LOG and carries NITS_RETRY_KEY: an audit that already re-ran is not re-run again (intake then gives BLOCKED).
    MAKE_STEP(k, ag) builds the step of the re-run. -> the re-run steps, [] when none."""
    steps = []
    for k, ag in kinds:
        if _retried(k, evs):
            continue
        step_id = k + AUDIT_ESCALATE_SUFFIX
        reports = [e for e in history(evs, step_id) if e["ev"] == EV_REPORT]
        if not reports:  # no Opus rerun report: the first pass report is the newest
            step_id, reports = k, [e for e in history(evs, k) if e["ev"] == EV_REPORT]
        if not reports or not reports[-1].get(NITS_MISSING_KEY):
            continue
        e = retry_event(step_id, reports[-1][NITS_MISSING_KEY])
        append_event(log, e)
        evs.append(e)
        steps.append(make_step(k, ag))
    return steps


def nits_only(role: str, body: str) -> bool:
    """-> True when the status block of an audit report BODY lists nits and no other finding. A fix plan skips nits,
    so a FIXES for them would only bring the same nits back in the re-audit.
    A report without a well-formed findings list, and a UX audit (its unseen screens count as fixes), is never nits only, and neither is one whose text
    ranks a finding as blocking."""
    block = status_block(body)
    if role == UX_REVIEWER or block is None or MARK_FINDINGS_ERROR in block:
        return False
    counts = block.get(MARK_COUNTS, {})
    return counts.get(SEVERITY_NIT, 0) > 0 and not any(n for key, n in counts.items() if key != SEVERITY_NIT) and not unlisted(body)


def intake_report(root: str, stage: str, stage_dir: str, d: dict, body: str, verdict: str, reason: str, evs: list[dict]) -> tuple[str, str, dict]:
    """-> (verdict, reason, report event fields) of the report of dispatch D (cli_orch.cmd_report). Only auditor reports go through intake; the others pass unchanged.
    The report of a fix plan gives the findings it drops as wrong."""
    if step_kind(d) == KIND_FIX_PLAN:
        return verdict, reason, {EVENT_DROPPED_KEY: found} if (found := dropped(body)) else {}
    if d.get(EXAM_LOOKS_KEY):
        return *session_result(stage_dir, d), {}
    report_name = audit_report_name(d["task"])
    if d["role"] not in AUDITORS or report_name is None:
        return verdict, reason, {}
    if d["role"] == EXAMINER:
        return _examined(d, body, verdict, reason, evs, stage_dir)
    own = _own_rows(d["task"], body) if verdict in (FIXES, ESCALATE) else []  # a FIXES the remit check took back leaves none
    says_fixes = verdict == FIXES and not nits_only(d["role"], body)
    if verdict == FIXES and not says_fixes:
        verdict, reason = CLEAN, NITS_ONLY_REASON
    verdict, reason, fields = intake(root, stage, stage_dir, d["task"], report_name, body, (verdict, reason), evs)
    result, own = _with_security(d, body, (verdict, reason, fields), own, evs)
    as_whole = says_fixes or (result[0] == ESCALATE and unlisted(body))
    return _with_open(d, body, result, own or ([whole_report(d["task"])] if as_whole else []))


def _with_security(d: dict, body: str, result: tuple[str, str, dict], own: list[dict], evs: list[dict]) -> tuple[tuple[str, str, dict], list[dict]]:
    """-> (RESULT, OWN) of the audit report BODY of dispatch D with the security findings outside the entries that block: one makes a CLEAN a FIXES."""
    verdict, reason, fields = result
    blocking = security_findings(d, body, evs) if verdict in (CLEAN, FIXES, ESCALATE) else []
    if not blocking:
        return result, own
    if verdict == CLEAN:
        verdict, reason = FIXES, f"security finding outside the entries: {blocking[0]}"
    return (verdict, reason, {**fields, OFF_ENTRY_SECURITY_FIELD: blocking}), _own_rows(d["task"], body, _off_entry(blocking, own))


def _own_rows(step: str, body: str, more: Iterable[dict] = ()) -> list[dict]:
    """-> the rows of the blocking findings of the report BODY of audit STEP: those of its status block, those only its text ranks as blocking, and MORE. []
    when the block lists none and MORE is empty: then the report counts as a whole (whole_report). A rank read from the text alone counts as wrong."""
    items = listed(body)
    text_only = [{"severity": SEVERITY_WRONG, FINDING_ID_KEY: name, "text": line} for name, line in unlisted(body)] if items else []
    return rows(step, [*items, *text_only, *more])


def _off_entry(security: list[str], own: list[dict]) -> list[dict]:
    """-> a wrong finding for each SECURITY line (critical, high or unranked) outside the entries that names the id of no finding of OWN."""
    ids = {row["id"] for row in own}
    return [{"severity": SEVERITY_WRONG, "text": line} for line in security if ids.isdisjoint(re.findall(r"[\w.-]+", line))]


def _earlier_open(d: dict, body: str, verdict: str, own_ids: set[str]) -> list[dict]:
    """-> the findings dispatch D was asked to answer that its report BODY leaves open, without those it lists again (OWN_IDS). An ESCALATE settles no whole
    report: its rerun goes through it."""
    asked = d.get(EVENT_ASKED_KEY) or []
    whole = [row for row in asked if row["id"] == WHOLE_REPORT] if verdict == ESCALATE else []
    return [row for row in [*still_open(body, asked), *whole] if row["id"] not in own_ids]


def _with_open(d: dict, body: str, result: tuple[str, str, dict], own: list[dict]) -> tuple[str, str, dict]:
    """-> RESULT (verdict, reason, report event fields) of the audit report BODY of dispatch D with the findings it leaves open: its OWN ones and those of the
    earlier audit it was asked to answer and did not close. One of those makes the verdict FIXES, also when the auditor wrote CLEAN; an
    ESCALATE stands and hands them all to its rerun."""
    verdict, reason, fields = result
    if verdict not in (CLEAN, FIXES, NOT_CHECKED, ESCALATE):
        return result
    earlier = _earlier_open(d, body, verdict, {row["id"] for row in own})
    if verdict == ESCALATE:
        return verdict, reason, {**fields, EVENT_OPEN_KEY: [*own, *earlier]}
    if earlier and verdict != FIXES:
        verdict, reason = FIXES, f"earlier findings not answered as fixed or wrong: {', '.join(row['id'] for row in earlier)}"
    if verdict != FIXES:
        return verdict, reason, fields
    real = [row for row in own if row["id"] != WHOLE_REPORT]
    return verdict, reason, {**fields, EVENT_OPEN_KEY: [*(real if earlier else own), *earlier]}


def open_rows(a, evs: list[dict], step: str, final: tuple[str, ...] = ()) -> list[dict]:
    """-> the findings the newest report of audit STEP leaves open, from the stage log EVS. FINAL: look for the newest one with a verdict of these, past a
    BLOCKED run. A report event of an older version has no such field: then they are read from the kept report."""
    reports = [e for e in evs if e.get("ev") == EV_REPORT and str(e.get("task", "")).removesuffix(AUDIT_ESCALATE_SUFFIX) == step]
    newest: dict = next((e for e in reversed(reports) if not final or e.get("verdict") in final), {})
    if newest.get("verdict") not in (FIXES, ESCALATE):
        return []
    return newest[EVENT_OPEN_KEY] if EVENT_OPEN_KEY in newest else _kept_rows(a, step, newest)


def open_texts(a, evs: list[dict], step: str) -> list[tuple[str, str]]:
    """-> (name, whole text) of each finding of open_rows, for the backlog: the event holds the start of a text only, the kept report of STEP all of it."""
    body = read_text(work_path(os.path.join(a.dir, WORK_DIR, a.stage), audit_report_name(step) or step))
    whole = {row["id"]: row["text"] for row in rows(step, listed(body), BACKLOG_DETAIL_MAX)}
    found = []
    for row in open_rows(a, evs, step):
        text = whole.get(row["id"], "")
        text = text if text.startswith(row["text"]) else row["text"]
        found.append((f"{ref(row)} of {step}, {row['severity']}", f"{row['place']}: {text}" if row["place"] else text))
    return found


def _kept_rows(a, step: str, event: dict) -> list[dict]:
    """-> the findings the kept report file of audit STEP leaves open, with an id for each that has none; EVENT: its report event."""
    body = read_text(work_path(os.path.join(a.dir, WORK_DIR, a.stage), audit_report_name(step) or step))
    off_entry = [{"text": t} for t in event.get(OFF_ENTRY_SECURITY_FIELD, [])]
    own = rows(step, blocking_findings(body)) if entry_of_step(step) else _own_rows(step, body, off_entry)
    says_none = nits_only("", body) or (status_block(body) or {}).get(MARK_VERDICT) == CLEAN
    names_none = not unlisted(body) if event["verdict"] == ESCALATE else says_none
    return own or ([] if names_none else [whole_report(step)])


def _examined(d: dict, body: str, verdict: str, reason: str, evs: list[dict], stage_dir: str) -> tuple[str, str, dict]:
    """-> (verdict, reason, report event fields) of an examiner report. A second look starts from what the first one (in EVS) could not check; the event of
    a first look holds the triage row of its entry too, and each one the cause of its findings."""
    step = d["task"]
    first = [e for e in evs if e["ev"] == EV_REPORT and e.get("task") == step.removesuffix(EXAM_AGAIN_SUFFIX)] if step.endswith(EXAM_AGAIN_SUFFIX) else []
    found = judge(body, verdict, reason, first[-1].get(UNCHECKED_KEY, []) if first else ())
    if d.get("agent") == SCRIPT and exam_proof.fault(stage_dir, step, exam_proof.group_of(evs, step), body):  # `cs-report` refuses it: written around it
        found = Judgement(BLOCKED, EXAM_UNPROVEN_REASON, unchecked=found.unchecked)
    lists = {LEFTOVERS_KEY: list(found.leftover), UNCHECKED_KEY: list(found.unchecked)}
    fields = {**{key: texts for key, texts in lists.items() if texts}, **({UNEXAMINED_KEY: True} if found.unexamined else {})}
    row = None if step.endswith(EXAM_AGAIN_SUFFIX) else read_packs(stage_dir).get(entry_of_step(step))
    fields |= {EXAM_TRIAGE_KEY: row["triage"]} if row else {}
    fields |= {EXAM_CAUSES_EVENT_KEY: causes} if (causes := finding_causes(body)) else {}
    own = rows(step, blocking_findings(body)) if found.verdict == FIXES else []
    return _with_open(d, body, (found.verdict, found.reason, fields), own)


def leftovers_of(d: dict, body: str, fields: dict) -> list[str]:
    """-> the findings of the report of audit dispatch D that belong in the backlog: what an examiner proved and what does not block its entry, or an audit's
    off-entry section without the security findings that block (the fix plan takes those)."""
    if d["role"] not in AUDITORS or audit_report_name(d["task"]) is None:
        return []
    if d["role"] == EXAMINER:
        return fields.get(LEFTOVERS_KEY, [])
    blocking = fields.get(OFF_ENTRY_SECURITY_FIELD, [])
    return [item for item in off_entry_lines(body) if item not in blocking]


def keep_audit_report(stage_dir: str, d: dict, verdict: str, body: str) -> None:
    """Keep the report BODY of audit dispatch D as `audits/<step>.md`, the one file a fix plan, a re-audit and the archive read.
    A later run of the step replaces it; a run that was BLOCKED only fills a missing one."""
    name = audit_report_name(d["task"])
    if d["role"] not in AUDITORS or name is None or not body.strip():
        return
    path = work_path(stage_dir, name, create=True)
    if verdict != BLOCKED or not read_text(path).strip():
        write_text(path, body)
