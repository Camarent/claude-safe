"""No audit and no look of an examiner starts once the stage landed: its branch is merged, so no finding could reach it.

The driver builds these steps again on each step it takes, from facts that the cleanup after the merge deletes, so without this guard one could start by
itself. It holds only when the log of the stage itself proves the landing. Whatever leaves a doubt reads as not landed: an audit too many is only a cost, one
that is missing is a fault nobody sees. So another phase never speaks for this one (it may be planned again after its feature landed), and nothing else is
guarded: a check that is red when it runs again after the merge opens its fix round as ever."""

from . import pr_mode
from .configuration import DONE, EV_LANDED_GUARD, EV_REPORT, EV_SKIP, LANDING_STEPS
from .steps_history import history
from .util import append_event, paths, read_jsonl

LOCAL_MERGE, MASTER_MERGED = LANDING_STEPS


def stage_landed(a) -> bool:
    """-> True when the log of stage A says that its branch is merged: `master-merged` is done, or was skipped by the lead who merged by hand, or `local-merge`
    is done in the direct flow. With a pull request `local-merge` merges the nested repos only."""
    evs = read_jsonl(paths(a)[1])
    if _done(evs, MASTER_MERGED) or any(e["ev"] == EV_SKIP for e in history(evs, MASTER_MERGED)):
        return True
    return _done(evs, LOCAL_MERGE) and pr_mode.direct_flow(a)


def _done(evs: list[dict], step: str) -> bool:
    reports = [e for e in history(evs, step) if e["ev"] == EV_REPORT]
    return bool(reports) and reports[-1].get("verdict") == DONE


def after_landing(a, evs: list[dict], what: str) -> bool:
    """-> True when stage A landed, so WHAT does not start; the log and EVS say so once."""
    if not stage_landed(a):
        return False
    event = {"ev": EV_LANDED_GUARD, "what": what}
    if not any(e.get("ev") == EV_LANDED_GUARD and e.get("what") == what for e in evs):
        append_event(paths(a)[1], event)
        evs.append(event)
    return True
