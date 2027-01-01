"""The causes of the stops of a run: the `ask` events of orch.jsonl, grouped by their text without the names of steps and files."""

import collections
import re
from collections.abc import Iterable, Sequence

from pipeline.configuration import ASK_PATH_RE, RETRO_ASK_CAUSE_CHARS
from pipeline.event_cause import EV_ASK

STEP = "<step>"
ASK_TASK_RE = re.compile(r"^[\w.-]*\d[\w.-]*: ")  # "task-5: " or "merge-b1: " (an id with a digit) in front of the cause; "error: ..." is part of the cause
STEP_LIST_RE = re.compile(rf"{STEP}(?:, {STEP})+")
CAUSE_RE = re.compile(r"(?:\S+: )?[^;:(]+")  # a one-word label stays; the detail after `;`, `:` or `(` goes


def _cause(message: str, steps: re.Pattern[str] | None) -> str:
    text = ASK_TASK_RE.sub("", message)
    if steps:
        text = re.sub(rf"^{STEP}: ", "", steps.sub(STEP, text))
    text = STEP_LIST_RE.sub(STEP, ASK_PATH_RE.sub("<path>", text))
    found = CAUSE_RE.match(text)
    return (found[0] if found else text)[:RETRO_ASK_CAUSE_CHARS].strip()


def _step_names(events: Iterable[dict]) -> re.Pattern[str] | None:
    """-> a pattern for every task and step id of EVENTS that holds a dash or a digit (a plain word is no safe name), longest first."""
    names = {str(e.get(key) or "") for e in events for key in ("task", "id")}
    names = {n for n in names if re.search(r"[-\d]", n)}
    return re.compile(r"(?<![\w-])(?:" + "|".join(re.escape(n) for n in sorted(names, key=len, reverse=True)) + r")(?![\w-])") if names else None


def stop_causes(events: Sequence[dict]) -> collections.Counter[str]:
    """-> {cause: stops} over the ask events of EVENTS; the same cause in different tasks counts together."""
    steps = _step_names(events)
    return collections.Counter(_cause(str(e.get("message") or ""), steps) for e in events if e.get("ev") == EV_ASK)
