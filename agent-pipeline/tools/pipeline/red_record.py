"""The record of where the reds of a script report began, a file beside that report. red_origin.py writes it. A brief, the
reviewer's note and the check red_allowance.py take an answer only from it: a test can print any line into the report itself. The brief of a dev has the same
record for the reds it shows."""

import json
import os
from collections.abc import Iterable
from dataclasses import asdict, dataclass

from .configuration.red_brief import RED_RECORD_SUFFIX
from .util import read_text, write_text


@dataclass(frozen=True, slots=True)
class Origin:
    """LINES: the answers, one line each (configuration.red_brief.RED_ORIGINS). REPRODUCED: what the stage branch itself printed for a red it has too.
    CHANGED: the files the task had changed by then. ERROR: why nothing was compared."""

    lines: tuple[str, ...] = ()
    reproduced: tuple[str, ...] = ()
    changed: tuple[str, ...] = ()
    error: str = ""


def record_path(report: str) -> str:
    """-> the record of the file REPORT, a script report or a rework brief."""
    return report + RED_RECORD_SUFFIX


def write(path: str, origin: Origin) -> None:
    write_text(path, json.dumps(asdict(origin), indent=1) + "\n")


def read(report: str) -> Origin:
    """-> the record of REPORT; an empty one when it has none that can be read."""
    try:
        data = json.loads(read_text(record_path(report)))
        return Origin(tuple(data["lines"]), tuple(data["reproduced"]), tuple(data["changed"]), str(data["error"]))
    except (ValueError, KeyError, TypeError):
        return Origin()


def joined(origins: Iterable[Origin]) -> Origin:
    """-> one record of all ORIGINS, each text once."""
    lines: list[str] = []
    reproduced: list[str] = []
    changed: list[str] = []
    for origin in origins:
        lines += origin.lines
        reproduced += origin.reproduced
        changed += origin.changed
    return Origin(tuple(dict.fromkeys(lines)), tuple(dict.fromkeys(reproduced)), tuple(dict.fromkeys(changed)))


def newest(briefs: Iterable[str]) -> tuple[str, Origin] | None:
    """-> (path, record) of the newest of the rework BRIEFS of a task, which alone decides what it allows; None without a brief."""
    path = max((p for p in briefs if os.path.isfile(p)), key=os.path.getmtime, default=None)
    return (path, read(path)) if path else None
