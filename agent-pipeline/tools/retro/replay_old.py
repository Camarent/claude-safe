"""The frozen old reading of recorded orch.jsonl logs: the why, reason, ask, task and report texts as the logs recorded them
before the cause fields, and the pairing of reviewer reports by position. Read-only; decision_replay compares it with the new readers.
"""

import re

from pipeline import task_text
from pipeline.configuration import (
    CAUSE_DOCFIX,
    CAUSE_E1A,
    CAUSE_E1B,
    CAUSE_E1C,
    CAUSE_E1D,
    CAUSE_ENV_REPAIR_GATES,
    CAUSE_ENV_REPAIR_TEST,
    CAUSE_ESCALATION_GATE,
    CAUSE_JOB_CHECK,
    CAUSE_OTHER,
    CAUSE_PREFLIGHT,
    CAUSE_PREREVIEW,
    CAUSE_QUALITY_RUN,
    CAUSE_RESEARCH_APPLY,
    CAUSE_ROUTE,
    CAUSE_SCOPE,
    CAUSE_TASK_GATES,
    CAUSE_TEST_RUN,
    CAUSE_VERIFY,
    DRYRUN_FIELD,
    E2E_DONE_RE,
    ESCALATE,
    EV_DISPATCH,
    EV_REPORT,
    FAIL,
    LINE_CITE_ASK_RE,
    MOCK_WORD_RE,
    OUTPUTS_FIELD,
    PER_FILE_PHRASES,
    REVIEWER,
    SUBPROCESS_TASK_RE,
    TOOL_FIELD,
)

# The old reading, frozen: the why and reason texts as the logs recorded them before the cause fields. Literal on purpose,
# so an edit of the configuration words cannot move the old side of the comparison.
OLD_E1_WHY_CAUSE = (
    ("E1(a)", CAUSE_E1A),
    ("E1(b)", CAUSE_E1B),
    ("E1(c)", CAUSE_E1C),
    ("E1(d)", CAUSE_E1D),
)
OLD_E1_LETTER_RE = re.compile(r"E1\([a-d]\)")
OLD_ROUTE_PREFIX = "route:"
OLD_ENV_REPAIR_WHY = "environment repair (worktree_setup rerun in the job worktree)"
OLD_ENV_TEST_SUFFIX = "test run"
OLD_EXTRA_ROUND_WHY = "extra review round: the dev reworks the verbatim text of every failed review"
OLD_SCRIPT_WHY_CAUSE = (
    ("test run", CAUSE_TEST_RUN),
    ("quality run", CAUSE_QUALITY_RUN),
    ("task gates", CAUSE_TASK_GATES),
    ("escalation gate", CAUSE_ESCALATION_GATE),
    ("report preflight: the dev report checked against the task's Done line by script; FAIL goes back to the dev", CAUSE_PREFLIGHT),
    ("local pre-review", CAUSE_PREREVIEW),
    ("job check: the job worktree check (job_check_cmd) run by script after a dev DONE; FAIL goes back to the dev", CAUSE_JOB_CHECK),
    ("scope list: the files the job changed outside the Predicted paths, by script; the reviewer judges them, never a FAIL by itself", CAUSE_SCOPE),
    ("docfix: repeated docs-only one-line finding applied by script, then the reviewer runs again", CAUSE_DOCFIX),
    ("blocked dev checks: Test lines and gates in the job worktree; green goes to review, red goes back to the dev", CAUSE_VERIFY),
    ("research apply", CAUSE_RESEARCH_APPLY),
)
OLD_UNCLEAR_REASONS = (
    "no clear verdict",
    "no report file written",
    "reviewer FAIL without findings",
    "reviewer FAIL with only a CHECK-ERROR: the harness check did not run",
)
OLD_KILLED_RC = "rc=-"
OLD_ASK_SEPARATOR = ": "
OLD_FIX_PLAN_PREFIX = "fix-plan"
OLD_AUDIT_PREFIX = "audit-"
OLD_MERGE_PREFIX = "merge-w"
OLD_KIND_FIX_PLAN = "fix-plan"
OLD_KIND_AUDIT = "audit"
OLD_KIND_MERGE = "merge"
OLD_KIND_OTHER = "other"
# The old task file reading, frozen: the regexes of the prose heuristics, read without the Covers header. Module-level compiles of
# configuration words, so the old side keeps the words the logs were read with.
OLD_E2E_RE = re.compile(E2E_DONE_RE)
OLD_MOCK_RE = re.compile(MOCK_WORD_RE, re.IGNORECASE)
OLD_PER_FILE_SKIP_RE = re.compile(rf"(?i)({'|'.join(map(re.escape, (OUTPUTS_FIELD, TOOL_FIELD, DRYRUN_FIELD, 'Test')))}):")


def _text(value) -> str:
    """The text of a why or reason value; a missing value reads as the empty text."""
    return str(value or "")


def old_cause(why) -> str:
    """The cause the old reading gives a dispatch `why`."""
    text = _text(why)
    for prefix, cause in OLD_E1_WHY_CAUSE:
        if text.startswith(prefix):
            return cause
    if text.startswith(OLD_ENV_REPAIR_WHY):
        return CAUSE_ENV_REPAIR_TEST if text.endswith(OLD_ENV_TEST_SUFFIX) else CAUSE_ENV_REPAIR_GATES
    for word, cause in OLD_SCRIPT_WHY_CAUSE:
        if text.startswith(word):
            return cause
    if text.startswith(OLD_ROUTE_PREFIX) or OLD_E1_LETTER_RE.search(text):
        return CAUSE_ROUTE
    return CAUSE_OTHER


def old_extra_round(why) -> bool:
    """True when the old reading finds the extra-round marker in a dispatch `why`."""
    return OLD_EXTRA_ROUND_WHY in _text(why)


def old_logged(why) -> bool:
    """True when the old reading logs a dispatch `why` as a route: an E1 letter anywhere or the `route:` prefix."""
    text = _text(why)
    return text.startswith(OLD_ROUTE_PREFIX) or bool(OLD_E1_LETTER_RE.search(text))


def old_unclear(reason) -> bool:
    """True when the old reading counts a report reason as unclear: one of the unclear texts or the `rc=-` kill."""
    text = _text(reason)
    return text in OLD_UNCLEAR_REASONS or OLD_KILLED_RC in text


def old_ask_task(message) -> str:
    """The old reading of an ask: the text before the first ': '."""
    return _text(message).split(OLD_ASK_SEPARATOR, 1)[0]


def old_kind_of_task(task) -> str:
    """The step kind the old reading gives a task id by its prefix: fix-plan, audit or merge, else other."""
    text = _text(task)
    if text.startswith(OLD_FIX_PLAN_PREFIX):
        return OLD_KIND_FIX_PLAN
    if text.startswith(OLD_AUDIT_PREFIX):
        return OLD_KIND_AUDIT
    if text.startswith(OLD_MERGE_PREFIX):
        return OLD_KIND_MERGE
    return OLD_KIND_OTHER


def old_fix_task_ids(evs: list, task_names) -> set:
    """The fix task ids the old reading gives a log: the dev tasks dispatched from the first report of a fix-plan task on, among TASK_NAMES."""
    first = next((i for i, e in enumerate(evs) if e.get("ev") == EV_REPORT and old_kind_of_task(e.get("task")) == OLD_KIND_FIX_PLAN), None)
    if first is None:
        return set()
    return {e.get("task") for e in evs[first:] if e.get("ev") == EV_DISPATCH and e.get("role") == "dev" and e.get("task") in task_names}


def done_values(text: str) -> list[str]:
    """The values of the Done lines of a task file text; [""] when there are none."""
    return [value for _, value in task_text.lines(text, "Done")] or [""]


def old_e2e(text: str) -> bool:
    """True when the old reading finds an e2e Done line (E2E_DONE_RE) in a task file text, header not read."""
    return bool(OLD_E2E_RE.search(" ".join(done_values(text))))


def old_per_file(text: str) -> bool:
    """True when the old reading finds a per-file phrase (PER_FILE_PHRASES) outside the Outputs, Tool, Dry run and Test lines."""
    body = "\n".join(ln for ln in text.splitlines() if not OLD_PER_FILE_SKIP_RE.match(ln))
    return any(re.search(p, body) for p in PER_FILE_PHRASES)


def old_no_line_cites(text: str) -> bool:
    """True when the old reading finds a no-line-cites ask (LINE_CITE_ASK_RE) in one Done line of a task file text."""
    return any(LINE_CITE_ASK_RE.search(value) for value in done_values(text))


def old_mock(text: str) -> bool:
    """True when the old reading finds a mock word (MOCK_WORD_RE) in a Goal or Done line of a task file text."""
    return bool(OLD_MOCK_RE.search(" ".join(value for _, value in task_text.lines(text, "Goal", "Done"))))


def old_subprocess(text: str) -> bool:
    """True when the old reading finds a subprocess Test or Goal line (SUBPROCESS_TASK_RE) in a task file text."""
    return bool(re.search(SUBPROCESS_TASK_RE, text))


# The old pairing reading, frozen: each link is read by position in a task history (or a log), never by the answers field.
def old_reviewer_before(mine: list, i: int):
    """The reviewer report the dev report at position i reacts to: the nearest reviewer report before it, returned only when its
    verdict is FAIL or ESCALATE; None otherwise."""
    nearest = next((e for e in reversed(mine[:i]) if e.get("ev") == EV_REPORT and e.get("role") == REVIEWER), None)
    return nearest if nearest is not None and nearest.get("verdict") in (FAIL, ESCALATE) else None


def old_gate_dispatch(mine: list, i: int):
    """The escalation gate dispatch the failure at position i reacts to: the first one after it, or None."""
    return next((g for g in mine[i + 1 :] if g.get("ev") == EV_DISPATCH and old_cause(g.get("why")) == CAUSE_ESCALATION_GATE), None)


def old_ran_for(mine: list, i: int, cause: str) -> bool:
    """True when a dispatch of `cause` stands after position i in `mine`."""
    return any(g.get("ev") == EV_DISPATCH and old_cause(g.get("why")) == cause for g in mine[i + 1 :])


def old_batch_covered(evs: list, i: int, done_index: int) -> bool:
    """True when the late merge batch at position i covers the dev DONE report at done_index: the report stands before the batch."""
    return done_index >= 0 and bool(evs[done_index].get("id")) and done_index < i
