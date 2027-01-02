"""What does not start any more once a stage landed: its branch is merged, so no finding could reach it. Each guard that holds leaves one event in the log."""

from pathlib import Path

from .backlog_landed import landed
from .configuration import EV_LANDED_GUARD
from .steps_history import history
from .util import append_event, paths


def after_landing(a, evs: list[dict], what: str) -> bool:
    """-> True when stage A landed, so WHAT does not start; the log and EVS say so once."""
    if not landed(Path(a.dir), a.stage):
        return False
    event = {"ev": EV_LANDED_GUARD, "what": what}
    if not any(e.get("ev") == EV_LANDED_GUARD and e.get("what") == what for e in evs):
        append_event(paths(a)[1], event)
        evs.append(event)
    return True


def no_fix_round(a, evs: list[dict], sid: str) -> bool:
    """-> True when the fix plan SID must not start because stage A landed. A round that ran before the merge stays a part of the stage."""
    return not history(evs, sid) and after_landing(a, evs, sid)
