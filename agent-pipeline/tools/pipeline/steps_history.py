"""Event-history readers of a task: its events since the last retry, failed reports, review rounds and the per-task state (pure functions over the event list)."""

from .configuration import (
    ARCHITECT,
    BLOCKED,
    CAUSE_QUALITY_RUN,
    CAUSE_TASK_GATES,
    CAUSE_TEST_RUN,
    DONE,
    ESCALATE,
    EV_DISPATCH,
    EV_REPORT,
    EV_RETRY,
    EV_RETRY_REFRESH,
    FAIL,
    MODEL_SONNET,
    RETRY_FROM_FLAG,
    SCRIPT,
)
from .e1 import plan_gap
from .entry import name_of_stage
from .event_cause import extra_round, script_ids
from .report_marks import MARK_PLAN_ERROR, MARK_SPEC_CONFLICT, marks
from .report_marks import PLAN_ERROR_RE as PLAN_ERROR_RE
from .report_marks import SPEC_CONFLICT_RE as SPEC_CONFLICT_RE


def history(evs: list[dict], tid: str) -> list[dict]:
    """Events of one task/step since its last `retry` (the owner's reset)."""
    return _since_reset([e for e in evs if e.get("task") == tid])


def _since_reset(mine: list[dict]) -> list[dict]:
    """The events of MINE (one task) that count after its last retry marker."""
    for i in range(len(mine) - 1, -1, -1):
        if mine[i]["ev"] == EV_RETRY:
            return _after_retry(mine, i)
    return mine


def _without_script_dispatch(mine, i):
    """A script step that runs again: only its own dispatch and report go, the task's other events stay. An earlier marker keeps its own effect."""
    return [e for e in _since_reset(mine[:i]) if e.get("id") != mine[i].get("id")]


def without_reviewer(mine: list[dict], i: int) -> list[dict]:
    """Keep the dev events before retry marker `mine[i]`, drop the reviewer's, every script step after the last dev result (they run again on the rebased head), the test-run and task-gate script steps wherever they sit, and a trailing red script step; a dev BLOCKED report reads as DONE, the reviewer reruns on the dev's existing result."""
    rerun = script_ids(mine[:i], CAUSE_TEST_RUN, CAUSE_TASK_GATES) | _script_ids_after_dev_result(mine, i)
    kept = [e for e in mine[:i] if e["ev"] != EV_RETRY and e.get("role") != "reviewer" and e.get("id") not in rerun]
    return _without_trailing_red_script([_dev_blocked_as_done(e) for e in kept])


def _script_ids_after_dev_result(mine: list[dict], i: int) -> set[str]:
    """Ids of the script dispatches in `mine[:i]` that follow the last dev report before marker `i` (DONE, or BLOCKED which reads as DONE)."""
    last = max((k for k in range(i) if mine[k]["ev"] == EV_REPORT and mine[k].get("role") == "dev" and mine[k]["verdict"] in (DONE, BLOCKED)), default=-1)
    return {e["id"] for e in mine[last + 1 : i] if e["ev"] == EV_DISPATCH and e.get("role") == SCRIPT}


def _without_trailing_red_script(evs):
    """-> EVS without its last report when that is a red or BLOCKED script step (dispatch included): kept, it raises the same ask again and no check runs."""
    last = next((e for e in reversed(evs) if e["ev"] == EV_REPORT), None)
    if last is None or last.get("role") != "script" or last["verdict"] not in (FAIL, BLOCKED):
        return evs
    return [e for e in evs if e.get("id") != last["id"]]


def _dev_blocked_as_done(e):
    """-> the event with a dev BLOCKED report turned DONE, any other event unchanged."""
    if e["ev"] == EV_REPORT and e.get("role") == "dev" and e["verdict"] == BLOCKED:
        return {**e, "verdict": DONE}
    return e


def _failed_review_rounds(mine, i):
    """The reviewer reports before the marker that said FAIL or ESCALATE."""
    return [e for e in mine[:i] if e["ev"] == EV_REPORT and e["role"] == "reviewer" and e["verdict"] in (FAIL, ESCALATE)]


def _retry_survivors(mine, i):
    """The events before the retry marker `mine[i]` that the marker keeps (none unless its `from` or `auto` says so)."""
    marker = mine[i]
    if marker.get("from") == "script":
        return _without_script_dispatch(mine, i)
    if marker.get("from") == "review":
        return without_reviewer(mine, i)
    if marker.get("auto"):  # an unclear dev report: the review rounds it was asked to fix survive
        return _failed_review_rounds(mine, i)
    return []


def _after_retry(mine, i) -> list:
    """The events of a task that survive its retry marker `mine[i]` (the owner's reset, or a driver re-run). The rebase log `retry_refresh` has no verdict, so it never counts as the task's last event."""
    return [e for e in _retry_survivors(mine, i) + mine[i + 1 :] if e["ev"] != EV_RETRY_REFRESH]


def hint(a, tid: str, from_step: str = "") -> str:
    step = f" {RETRY_FROM_FLAG} {from_step}" if from_step else ""
    return f"; fix the cause, then `orch.py retry {name_of_stage(a.stage)} --step {tid}{step}` (or `skip`)"


def failing_reports(mine: list[dict]) -> list[dict]:
    """Every dev ESCALATE, reviewer FAIL/ESCALATE and red test-run FAIL report of the task, oldest first."""
    test_ids = script_ids(mine, CAUSE_TEST_RUN)
    return [
        e
        for e in mine
        if e["ev"] == EV_REPORT
        and (
            (e["role"] == "dev" and e["verdict"] == ESCALATE)
            or (e["role"] == "reviewer" and e["verdict"] in (FAIL, ESCALATE))
            or (e["id"] in test_ids and e["verdict"] == FAIL)
        )
    ]


def failed_event(mine: list[dict]) -> dict | None:
    """The latest of them: what the escalation gate judges."""
    return next(iter(reversed(failing_reports(mine))), None)


def reviewer_reports(mine, verdict) -> int:
    return sum(1 for e in mine if e["ev"] == EV_REPORT and e["role"] == "reviewer" and e["verdict"] == verdict)


def plan_error(e) -> str | None:
    """-> the reviewer's `PLAN-ERROR:` text when report event E is a reviewer FAIL that carries one, else None."""
    if e["ev"] != EV_REPORT or e.get("role") != "reviewer" or e["verdict"] != FAIL:
        return None
    return marks(e)[MARK_PLAN_ERROR] or None


def spec_conflict(e) -> str | None:
    """-> the reviewer's `SPEC-CONFLICT:` text when report event E is a reviewer FAIL that carries one, else None."""
    if e["ev"] != EV_REPORT or e.get("role") != "reviewer" or e["verdict"] != FAIL:
        return None
    return marks(e)[MARK_SPEC_CONFLICT] or None


def failed_review_reports(mine) -> list:
    """Failed review reports, oldest first: every reviewer FAIL (a PLAN-ERROR or SPEC-CONFLICT is no dev round), plus an ESCALATE from a Sonnet reviewer (nobody stronger is left, so it counts as a FAIL)."""
    sonnet_ids = {e["id"] for e in mine if e["ev"] == EV_DISPATCH and e["role"] == "reviewer" and e["model"] == MODEL_SONNET}
    return [
        e
        for e in mine
        if e["ev"] == EV_REPORT
        and e["role"] == "reviewer"
        and ((e["verdict"] == FAIL and plan_error(e) is None and spec_conflict(e) is None) or (e["verdict"] == ESCALATE and e["id"] in sonnet_ids))
    ]


def plan_fixed_since(mine, report) -> bool:
    """True when the architect corrected the task file (a DONE) after REPORT, an event of MINE."""
    at = next((i for i, e in enumerate(mine) if e["ev"] == EV_REPORT and e["id"] == report["id"]), len(mine))
    return any(e["ev"] == EV_REPORT and e.get("role") == ARCHITECT and e["verdict"] == DONE for e in mine[at + 1 :])


def plan_fault(mine) -> dict | None:
    """-> the report that the last architect round of MINE answered (the last report before it), None without a round or a report."""
    fix_at = max((i for i, e in enumerate(mine) if e["ev"] == EV_DISPATCH and e["role"] == ARCHITECT), default=0)
    return next((e for e in reversed(mine[:fix_at]) if e["ev"] == EV_REPORT), None)


def _failed_rounds(mine) -> int:
    return len(failed_review_reports(mine))


def extra_rounds_ran(mine) -> int:
    """Extra dev rounds the task already got (dispatches the event log marks as extra review rounds)."""
    return sum(1 for e in mine if e["ev"] == EV_DISPATCH and extra_round(e))


def role_reports(mine, role, verdict, ids=None) -> int:
    """How many report events of ROLE (any role when None) with VERDICT; only those whose id is in IDS when given."""
    return sum(1 for e in mine if is_role_report(e, role, verdict, ids))


def is_role_report(e, role, verdict, ids) -> bool:
    return e["ev"] == EV_REPORT and (role is None or e["role"] == role) and e["verdict"] == verdict and (ids is None or e["id"] in ids)


class TaskState:
    """What next_step derives once from a task's events: review rounds, escalations, pre-review script ids, whether a Sonnet dev ran (the model itself is e1.model_for)."""

    def __init__(self, a, task, mine):
        self.rounds = _failed_rounds(mine)
        self.dev_esc = role_reports(mine, "dev", ESCALATE) - sum(1 for e in mine if is_role_report(e, "dev", ESCALATE, None) and plan_gap(e))
        self.test_ids = script_ids(mine, CAUSE_TEST_RUN)
        self.qual_ids = script_ids(mine, CAUSE_QUALITY_RUN)
        self.gate_ids = script_ids(mine, CAUSE_TASK_GATES)
        self.test_fails = role_reports(mine, None, FAIL, self.test_ids)
        self.dev_done = role_reports(mine, "dev", DONE)
        self.sonnet_dev = sonnet_dev_dispatched(mine)


def sonnet_dev_dispatched(mine: list[dict]) -> bool:
    return any(e["ev"] == EV_DISPATCH and e["role"] == "dev" and e["model"] == MODEL_SONNET for e in mine)
