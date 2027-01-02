"""A plan command that writes several files of a stage folder writes all of them or none."""

import os
from collections.abc import Iterator
from contextlib import contextmanager


def snapshot(d) -> dict[str, bytes] | None:
    """-> the files directly in stage folder D (name -> bytes), or None when D is missing."""
    if not os.path.isdir(d):
        return None
    out = {}
    for name in os.listdir(d):
        if os.path.isfile(os.path.join(d, name)):
            with open(os.path.join(d, name), "rb") as f:
                out[name] = f.read()
    return out


def restore(d, snap) -> None:
    """Put stage folder D back to the files SNAP: a new file goes, a changed, renamed or removed one comes back."""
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
    """The block writes to stage folder D; when it ends with any exception, D is as it was before."""
    snap = snapshot(d)
    try:
        yield
    except BaseException:  # an OSError or a stop midway must not leave half of the change behind
        restore(d, snap)
        raise
