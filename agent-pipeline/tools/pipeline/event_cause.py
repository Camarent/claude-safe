"""Cause, extra round and reason code of an orch.jsonl event.

A dispatch event carries `cause` and `extra_round` fields, a report event carries `reason_code`. Each reader returns the field when
it holds a listed value; otherwise it reads the old text: the `why` of a dispatch, the `reason` of a report. An unknown value never raises.
This module imports only the configuration package.
"""

from .configuration import (
    CAUSE_DOCFIX,
    CAUSE_E1A,
    CAUSE_E1B,
    CAUSE_E1C,
    CAUSE_E1D,
    CAUSE_EMPTY_DIFF,
    CAUSE_ENV_REPAIR_GATES,
    CAUSE_ENV_REPAIR_TEST,
    CAUSE_ESCALATION_GATE,
    CAUSE_JOB_CHECK,
    CAUSE_OTHER,
    CAUSE_PLAN_FIX_CHECK,
    CAUSE_PREFLIGHT,
    CAUSE_PREREVIEW,
    CAUSE_QUALITY_RUN,
    CAUSE_RELATED_TESTS,
    CAUSE_RESEARCH_APPLY,
    CAUSE_ROUTE,
    CAUSE_SCOPE,
    CAUSE_TASK_GATES,
    CAUSE_TEST_RUN,
    CAUSE_VERIFY,
    CHECK_ERROR_REASON,
    CODE_CHECK_ERROR,
    CODE_KILLED,
    CODE_NO_REPORT,
    CODE_NO_VERDICT,
    CODE_OTHER,
    CODE_STUB,
    CODE_UNANSWERED,
    CODE_UNPROVEN,
    DOCFIX_WHY,
    E1_LETTER_RE,
    EMPTY_DIFF_WHY,
    ENV_REPAIR_WHY,
    ESCALATION_GATE_WHY,
    EV_DISPATCH,
    EVENT_CAUSE_KEY,
    EVENT_CAUSES,
    EVENT_EXTRA_ROUND_KEY,
    EVENT_REASON_CODE_KEY,
    EVENT_REASON_CODES,
    EXAM_UNPROVEN_REASON,
    EXTRA_ROUND_WHY,
    JOB_CHECK_WHY,
    KILLED_RC,
    NO_REPORT_REASON,
    NO_VERDICT_REASON,
    PLAN_FIX_CHECK_WHY,
    PREFLIGHT_WHY,
    PREREVIEW_WHY,
    QUALITY_RUN_WHY,
    RELATED_TESTS_WHY,
    RESEARCH_APPLY_WHY,
    ROUTE_PREFIX,
    SCOPE_WHY,
    SCRIPT,
    STUB_REASON,
    TASK_GATES_WHY,
    TEST_RUN_WHY,
    UNANSWERED_REASON,
    VERIFY_WHY,
)

EV_ASK = "ask"  # orch.jsonl event of a question the lead is asked (cli_orch _log_ask)
ASK_SEPARATOR = ": "  # an ask message: `<task>: <detail>`; the text before it names the ask

_E1_CAUSE_BY_LETTER = {"a": CAUSE_E1A, "b": CAUSE_E1B, "c": CAUSE_E1C, "d": CAUSE_E1D}
# script `why` words, matched as a prefix of the why; ENV_REPAIR_WHY is handled apart (its cause depends on its suffix)
_SCRIPT_CAUSE_BY_WHY = (
    (TEST_RUN_WHY, CAUSE_TEST_RUN),
    (QUALITY_RUN_WHY, CAUSE_QUALITY_RUN),
    (TASK_GATES_WHY, CAUSE_TASK_GATES),
    (ESCALATION_GATE_WHY, CAUSE_ESCALATION_GATE),
    (PREFLIGHT_WHY, CAUSE_PREFLIGHT),
    (PREREVIEW_WHY, CAUSE_PREREVIEW),
    (JOB_CHECK_WHY, CAUSE_JOB_CHECK),
    (EMPTY_DIFF_WHY, CAUSE_EMPTY_DIFF),
    (RELATED_TESTS_WHY, CAUSE_RELATED_TESTS),
    (SCOPE_WHY, CAUSE_SCOPE),
    (DOCFIX_WHY, CAUSE_DOCFIX),
    (VERIFY_WHY, CAUSE_VERIFY),
    (PLAN_FIX_CHECK_WHY, CAUSE_PLAN_FIX_CHECK),
    (RESEARCH_APPLY_WHY, CAUSE_RESEARCH_APPLY),
)
_CODE_BY_UNCLEAR_REASON = {
    NO_VERDICT_REASON: CODE_NO_VERDICT,
    NO_REPORT_REASON: CODE_NO_REPORT,
    STUB_REASON: CODE_STUB,
    CHECK_ERROR_REASON: CODE_CHECK_ERROR,
    EXAM_UNPROVEN_REASON: CODE_UNPROVEN,
    UNANSWERED_REASON: CODE_UNANSWERED,
}


def _text(value) -> str:
    """The text of a why or reason value; a missing value reads as the empty text."""
    return str(value or "")


def cause_of_why(why) -> str:
    """The cause named by a dispatch `why`: an E1 letter, a script word, the `route:` prefix or an E1 letter anywhere, else other."""
    text = _text(why)
    for letter, cause in _E1_CAUSE_BY_LETTER.items():
        if text.startswith(f"E1({letter})"):
            return cause
    if text.startswith(ENV_REPAIR_WHY):
        return CAUSE_ENV_REPAIR_TEST if text.endswith(TEST_RUN_WHY) else CAUSE_ENV_REPAIR_GATES
    for word, cause in _SCRIPT_CAUSE_BY_WHY:
        if text.startswith(word):
            return cause
    if text.startswith(ROUTE_PREFIX) or E1_LETTER_RE.search(text):
        return CAUSE_ROUTE
    return CAUSE_OTHER


def dispatch_fields(why) -> dict:
    """The fields a writer stamps on a dispatch event with this `why`: its cause and whether it is an extra review round."""
    return {EVENT_CAUSE_KEY: cause_of_why(why), EVENT_EXTRA_ROUND_KEY: EXTRA_ROUND_WHY in _text(why)}


def code_of_reason(reason) -> str:
    """The reason code of a report reason: an unclear reason of the auto retry, a run killed by a signal, else other."""
    text = _text(reason)
    if text in _CODE_BY_UNCLEAR_REASON:
        return _CODE_BY_UNCLEAR_REASON[text]
    if KILLED_RC in text:
        return CODE_KILLED
    return CODE_OTHER


def report_fields(reason) -> dict:
    """The field a writer stamps on a report event with this `reason`: its reason code."""
    return {EVENT_REASON_CODE_KEY: code_of_reason(reason)}


def cause(e) -> str:
    """The cause of a dispatch event: its `cause` field when listed, else the cause of its `why`."""
    field = e.get(EVENT_CAUSE_KEY)
    if field in EVENT_CAUSES:
        return field
    return cause_of_why(e.get("why"))


def extra_round(e) -> bool:
    """True when a dispatch event is an extra review round: its `extra_round` field when it is a bool, else EXTRA_ROUND_WHY in its `why`."""
    field = e.get(EVENT_EXTRA_ROUND_KEY)
    if isinstance(field, bool):
        return field
    return EXTRA_ROUND_WHY in _text(e.get("why"))


def reason_code(e) -> str:
    """The reason code of an event: its `reason_code` field when listed, else the code of its `reason`."""
    field = e.get(EVENT_REASON_CODE_KEY)
    if field in EVENT_REASON_CODES:
        return field
    return code_of_reason(e.get("reason"))


def is_unclear(e) -> bool:
    """True when the report event's reason is one the auto retry runs for (its reason code is not other)."""
    return reason_code(e) != CODE_OTHER


def route_logged(e) -> bool:
    """True when a dispatch event is logged as a route: an E1 escalation or a `route:` dispatch."""
    c = cause(e)
    return c == CAUSE_ROUTE or c in (CAUSE_E1A, CAUSE_E1B, CAUSE_E1C, CAUSE_E1D)


def script_ids(mine, *causes) -> set[str]:
    """Ids of the script dispatches of `mine` (events of one task) whose cause is one of `causes`."""
    return {e["id"] for e in mine if e["ev"] == EV_DISPATCH and e.get("role") == SCRIPT and cause(e) in causes}


def ask_task(e) -> str:
    """The text of an ask event's message before the first ': ' (the whole message when there is none)."""
    return _text(e.get("message")).split(ASK_SEPARATOR, 1)[0]


def same_ask(e, message) -> bool:
    """True when event `e` is an ask event for the same ask as `message`: the same text before the first ': '."""
    return e.get("ev") == EV_ASK and ask_task(e) == ask_task({"message": message})
