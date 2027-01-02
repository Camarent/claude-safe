"""A plan command that writes several plan files of a stage folder writes all of them or none. The other files there (the driver's log, reports) are not its
own: a running driver writes them at the same time, so nothing here reads or restores them."""

import os
import re
from collections.abc import Iterator
from contextlib import contextmanager

from .configuration import PLAN_FILE, TASK_FILE_RE, TASKS_FILE


def snapshot(d) -> dict[str, bytes] | None:
    """-> the plan files of stage folder D (TASKS_FILE, PLAN_FILE and the task files; name -> bytes), or None when D is missing."""
    if not os.path.isdir(d):
        return None
    out = {}
    for name in os.listdir(d):
        if (name in (TASKS_FILE, PLAN_FILE) or re.fullmatch(TASK_FILE_RE, name)) and os.path.isfile(os.path.join(d, name)):
            with open(os.path.join(d, name), "rb") as f:
                out[name] = f.read()
    return out


def restore(d, snap) -> None:
    """Put the plan files of stage folder D back to SNAP: a new file goes, a changed, renamed or removed one comes back."""
    if snap is None:
        return
    now = snapshot(d) or {}
    for name in now.keys() - snap.keys():
        os.remove(os.path.join(d, name))
    for name, data in snap.items():
        if now.get(name) != data:
            with open(os.path.join(d, name), "wb") as f:
                f.write(data)


@contextmanager
def all_or_nothing(d) -> Iterator[None]:
    """The block writes to stage folder D; when it ends with any exception, its plan files are as they were before."""
    snap = snapshot(d)
    try:
        yield
    except BaseException:  # an OSError or a stop midway must not leave half of the change behind
        restore(d, snap)
        raise
