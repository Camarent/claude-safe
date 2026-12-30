"""One dev session through one backlog entry: a dev goes on in the finished session of an earlier task of the same entry, or of its own earlier try."""

import re
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

from . import session_resume, session_totals
from .configuration import DEV, DONE, EV_SESSION, project
from .configuration.entry_flow import ENTRY_SESSION_CONTEXT_KEY, ENTRY_SESSION_KEY, NO_SESSION_RE
from .entry_cards import task_entries
from .util import read_jsonl

GO_ON = (
    "You go on in your own earlier session on this backlog entry. The brief below is the next piece of work: where it differs from an earlier one, it wins. "
    "Your worktree may be another folder now, and files may have changed: read a file again before you edit it.\n\n"
)
_BUSY: set[str] = set()  # the sessions a dev goes on in right now: two devs never write one transcript
_BUSY_LOCK = threading.Lock()


def _dev_rows(c) -> list[dict]:
    """-> the dev session rows of the stage that name a session, newest first."""
    return [r for r in reversed(read_jsonl(c.metrics)) if r.get("ev") == EV_SESSION and r.get("agent") == DEV and r.get("sid")]


def _open_session(row: dict | None, model: str | None, max_context: int) -> str:
    """-> the session id of ROW when a dev on MODEL can go on in it: it finished its task, and its context is below MAX_CONTEXT."""
    if not row or row.get("verdict") != DONE or row.get("error") or row.get("model") != model:
        return ""
    return row["sid"] if 0 < session_totals.context_of(row["sid"]) < max_context else ""


def last_session(c, d: dict, task_of: Callable) -> str:
    """-> the session id dev dispatch D can go on in, "" for a fresh one: the last dev session on the same task or on a task that shares an entry, when
    it is still open (_open_session)."""
    cfg = project(c.dir)
    if not cfg.get(ENTRY_SESSION_KEY) or d["agent"] != DEV:
        return ""
    task = task_of(c, d) or ""
    mine = {e.id for e in task_entries(c.dir, c.stage, task)}

    def same_work(other: str) -> bool:
        return other == task or bool(mine & {e.id for e in task_entries(c.dir, c.stage, other)})

    row = next((r for r in _dev_rows(c) if same_work(r.get("task") or "")), None)
    return _open_session(row, d.get("model"), cfg[ENTRY_SESSION_CONTEXT_KEY])


@contextmanager
def _claimed(sid: str) -> Iterator[str]:
    """Hold session SID for one dev. -> SID, or "" when another dev is in it."""
    with _BUSY_LOCK:
        free = bool(sid) and sid not in _BUSY
        if free:
            _BUSY.add(sid)
    try:
        yield sid if free else ""
    finally:
        if free:
            with _BUSY_LOCK:
                _BUSY.discard(sid)


def run_dev(c, d: dict, task_of: Callable, args: list[str], run: Callable) -> dict:
    """The dev session of dispatch D: RUN(args) in the session it can go on in (last_session), else in a fresh one, also when claude no longer finds the
    session. TASK_OF(c, d) gives the task id of the dispatch."""
    with _claimed(last_session(c, d, task_of)) as sid:
        if sid:
            used = run(session_resume.resume_args(args, sid, GO_ON))
            if not (used["error"] and re.search(NO_SESSION_RE, used["result"])):
                return {**used, "resumed": True}
    return run(args)
