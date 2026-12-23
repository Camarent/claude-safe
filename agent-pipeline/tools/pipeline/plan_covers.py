"""The writer side of the Covers header: cs-plan task --covers, batch key covers and edit-task --field covers. The reader is task_text.covers."""

import re

from .configuration.planning import COVERS_FIELD, COVERS_NONE, COVERS_VALUES
from .plan_phases import PlanError


def covers_value(value) -> str:
    """-> VALUE (comma separated Covers values) in COVERS_VALUES order; a PlanError when one name is unknown, the list is empty, or `none` comes with another value."""
    names = [v.strip() for v in value.split(",") if v.strip()]
    if not names or any(v not in COVERS_VALUES for v in names):
        raise PlanError(f"covers {value!r}: use {', '.join(COVERS_VALUES)} (comma separated)")
    if COVERS_NONE in names and len(set(names)) > 1:
        raise PlanError(f"covers {value!r}: `{COVERS_NONE}` cannot come with another value")
    return ", ".join(v for v in COVERS_VALUES if v in names)


def covers_text(value) -> str:
    """-> the `Covers: ` line for VALUE (with its newline), or '' when VALUE is empty: the task has no Covers header."""
    return f"{COVERS_FIELD}: {covers_value(value)}\n" if value else ""


def set_covers_line(txt, value) -> str:
    """-> task-N.md text whose Covers line is VALUE: the one `Covers:` line is replaced, else the line follows the Predicted paths line."""
    line = f"{COVERS_FIELD}: {covers_value(value)}"
    if re.search(rf"(?m)^{COVERS_FIELD}: .*$", txt):
        return re.sub(rf"(?m)^{COVERS_FIELD}: .*$", lambda _m: line, txt, count=1)
    return re.sub(r"(?m)^(Predicted paths: .*)$", lambda m: m[1] + "\n" + line, txt, count=1)


def check_pairs(fields, values) -> None:
    """-> None; a PlanError when a covers field of the edit-task pairs names a bad value (nothing is written yet)."""
    for k, v in zip(fields, values, strict=False):
        if k == "covers":
            covers_value(v)
