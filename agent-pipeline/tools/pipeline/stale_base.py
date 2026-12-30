"""A red check on a job branch that is behind its stage branch: the red may be a defect the stage has fixed since, so the driver rebases the job
branch and runs the checks again before any dev round or question. Once per dev result: a second red goes the normal way."""

import subprocess

from . import cli_orch_verdicts, worktree_refresh
from .configuration import (
    CAUSE_JOB_CHECK,
    CAUSE_RELATED_TESTS,
    CAUSE_TASK_GATES,
    CAUSE_TEST_RUN,
    DEV,
    EV_DISPATCH,
    EV_REPORT,
    EV_RETRY,
    EV_RETRY_REFRESH,
    FAIL,
    RERUN_FROM,
    SCRIPT,
)
from .event_cause import cause
from .util import append_event

STALE_BASE_KEY = "stale_base"  # retry event key: the check runs again because the job branch was rebased after its red
RERUN_CAUSES = (CAUSE_TASK_GATES, CAUSE_TEST_RUN, CAUSE_JOB_CHECK, CAUSE_RELATED_TESTS)  # the checks a newer stage can turn green
RERUN_NOTE = "the job branch was behind the stage branch: rebased, the checks run again"


def _since_dev_report(evs: list[dict], tid: str) -> list[dict]:
    """-> the events of task TID after its last dev report."""
    mine = [e for e in evs if e.get("task") == tid]
    last = max((i for i, e in enumerate(mine) if e["ev"] == EV_REPORT and e.get("role") == DEV), default=-1)
    return mine[last + 1 :]


def rerun_after_rebase(a, log: str, evs: list[dict], d: dict, verdict: str) -> bool:
    """The script step D of stage A ended with VERDICT; EVS is the log up to its dispatch. A red check whose job branch is behind the stage: rebase the
    branch, then log one retry marker per script step since the last dev report (their results are from the old base). -> True when the checks run again.
    False, with nothing logged, when the branch is up to date, when the checks already ran again for this dev result, or when the rebase is refused
    (a conflict or uncommitted files): the red then goes the normal way."""
    if verdict != FAIL or d.get("role") != SCRIPT or cause(d) not in RERUN_CAUSES:
        return False
    recent = _since_dev_report(evs, d["task"])
    if any(e["ev"] == EV_RETRY and e.get(STALE_BASE_KEY) for e in recent):
        return False
    try:
        res = worktree_refresh.refresh(a.dir, a.stage, d["task"])
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return False
    if not res["rebased"]:
        return False
    append_event(log, {"ev": EV_RETRY_REFRESH, "task": d["task"], **res})
    for e in recent:
        if e["ev"] == EV_DISPATCH and e.get("role") == SCRIPT:
            append_event(
                log, {"ev": EV_RETRY, "task": d["task"], "role": SCRIPT, "id": e["id"], STALE_BASE_KEY: True, "note": RERUN_NOTE, **RERUN_FROM[SCRIPT]}
            )
    return True


def rerun_ids(evs: list[dict]) -> set[str]:
    """-> the ids of the script steps in EVS whose result was dropped for a rebase: a red among them is no red of the dev's work."""
    return {e["id"] for e in evs if e["ev"] == EV_RETRY and e.get(STALE_BASE_KEY)}


def runs_again(a, log, evs, d, result) -> bool:
    """-> True when a retry of the reported step is logged with no agent and no ask: an environment failure, or a red check on an old base.
    RESULT: the (verdict, reason) of dispatch D."""
    verdict, reason = result
    return bool(cli_orch_verdicts.auto_retry(log, evs, d, reason) or rerun_after_rebase(a, log, evs, d, verdict))
