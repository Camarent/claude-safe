"""A damaged search index is built again, once, by the search that meets it."""

import sqlite3
import sys

from search.ask_index import refresh

DAMAGED = (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB)
PRIMARY_CODE = 0xFF  # the low byte of an sqlite error code: the kind of error, without its detail


def on_sound_index(root, work):
    """-> WORK(). When the index file turns out to be damaged, the index of ROOT is built from scratch and WORK runs once more.
    Any other error is raised, a lock too."""
    try:
        return work()
    except sqlite3.DatabaseError as e:
        if getattr(e, "sqlite_errorcode", 0) & PRIMARY_CODE not in DAMAGED:
            raise
    print(f"(the search index of {root} was damaged: built again)", file=sys.stderr)
    refresh(root, fresh=True)
    return work()
