"""Stale-session recovery of the wave driver: an unreported dispatch gets an automatic re-run (cli_wave.recover_unreported re-exports it)."""

import os
import signal
from pathlib import Path

from .configuration import (
    EV_DISPATCH,
    EV_RETRY,
    PGID_FILE_NAME,
    RERUN_FROM,
    SCRIPT,
    STALE_RERUN_MAX,
    UNREPORTED_RERUN_NOTE,
    UNSTARTED_RERUN_NOTE,
)
from .util import append_event, clear_live_dispatch_ids, read_jsonl, unreported


def _stale_reruns(evs, task, role):
    """-> how many automatic re-runs (stale retries) this task and role already got."""
    return sum(1 for x in evs if x["ev"] == EV_RETRY and x.get("stale") and x.get("task") == task and x.get("role") == role)


def _is_script(dispatch) -> bool:
    """-> True for a step the driver runs as a program: a gate, a check, a scripted merge."""
    return SCRIPT in (dispatch.get("agent"), dispatch.get("role"))


def _kill_stale_sessions(w):
    """Kill the process groups listed in the stage's pgid file (sessions a dead driver left running), then remove the file. -> number killed."""
    path = os.path.join(w, PGID_FILE_NAME)
    try:
        with open(path, encoding="utf-8") as f:
            pids = [int(ln) for ln in f if ln.strip().isdigit()]
    except FileNotFoundError:
        return 0
    killed = 0
    for pid in pids:
        try:
            os.killpg(pid, signal.SIGKILL)  # each session leads its own group (start_new_session)
            killed += 1
        except ProcessLookupError:  # already gone
            continue
        except PermissionError:  # pid reused by another user's process: not ours to kill
            continue
    Path(path).unlink(missing_ok=True)
    return killed


def _rerun_event(dispatch, note, **extra) -> dict:
    """-> the retry event that runs the step of the event DISPATCH again."""
    return {
        "ev": EV_RETRY,
        "task": dispatch["task"],
        "role": dispatch.get("role", ""),
        "id": dispatch["id"],
        "note": note,
        **extra,
        **({"tasks": dispatch["tasks"]} if "tasks" in dispatch else {}),  # a merge batch re-runs with the members it covers
        **RERUN_FROM.get(dispatch.get("role"), {}),
    }


def release_unstarted(log, ids) -> None:
    """The driver logged the dispatches IDS and re-execs before it starts them: run their steps again.

    No `stale` mark, so the re-run budget of cut sessions (STALE_RERUN_MAX) is not used.
    """
    for e in read_jsonl(log):
        if e["ev"] == EV_DISPATCH and e["id"] in ids:
            append_event(log, _rerun_event(e, UNSTARTED_RERUN_NOTE))


def recover_unreported(c) -> int:
    """A dispatch with no report and no later retry/skip/dispatch of its task means the driver died while it ran.

    Give it an automatic re-run instead of asking the lead: a session step up to STALE_RERUN_MAX times (per task and role),
    a script step every time (it costs no session, and a reboot is not its fault).
    Live sessions of the dead driver are killed first. -> number re-run.
    """
    evs = read_jsonl(c.log)
    clear_live_dispatch_ids(c.w)  # the dead driver's wave is gone: nothing is in flight, even when no dispatch is open
    open_ids = set(unreported(evs))
    if not open_ids:
        return 0
    _kill_stale_sessions(c.w)
    n = 0
    for e in evs:
        if e["ev"] != EV_DISPATCH or e["id"] not in open_ids:
            continue
        if not _is_script(e) and _stale_reruns(evs, e["task"], e.get("role")) >= STALE_RERUN_MAX:
            continue  # re-run as often as the setting says: then it is the lead's call
        append_event(c.log, _rerun_event(e, UNREPORTED_RERUN_NOTE, stale=True))
        n += 1
    return n
