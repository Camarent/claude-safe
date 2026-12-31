"""The entries of a feature that was not made from the backlog: `cs-plan run` writes them from its request.

Entry text in the briefs, the cards and the examiners all read the entries file of the feature (entry_cards). A feature that starts from a prompt file
had none, so none of them ran. Here the request gives the file: the backlog lines it holds, unchanged, else one entry that stands for the whole request and
names the stored request as its source."""

import os
from datetime import UTC, datetime

from .backlog_file import Entry, fit_text, parse_line, render_line
from .configuration import (
    BACKLOG_BATCH_ENTRIES_FILE,
    BACKLOG_BATCH_FEEDBACK_DIR,
    BACKLOG_FEATURE_KIND,
    BACKLOG_PROBLEM_MAX,
    REQUEST_FILE,
    project,
)
from .configuration.entry_flow import REQUEST_ENTRIES_KEY, REQUEST_ENTRY_DONE, REQUEST_ENTRY_ID, REQUEST_ENTRY_PROBLEM, REQUEST_PLAN_NOTE
from .entry_cards import folder_entries
from .entry_probe import card_rules
from .util import write_text

_LIST_MARKS = "-*"
_HEADING_MARKS = "# \t"


def entries_path(folder: str) -> str:
    """-> the entries file of the feature in FOLDER."""
    return os.path.join(folder, BACKLOG_BATCH_FEEDBACK_DIR, BACKLOG_BATCH_ENTRIES_FILE)


def listed(goal: str) -> list[Entry]:
    """-> the backlog entries the request text GOAL holds, one per id, in its order. A line counts when it is an entry in the form of the backlog file;
    indent and another list mark do not matter. A blocked entry is left out."""
    found: dict[str, Entry] = {}
    for line in goal.splitlines():
        entry = parse_line("- " + line.strip().lstrip(_LIST_MARKS).strip())
        if entry is not None and entry.blocked is None:  # a blocked entry is held back, as in a batch
            found.setdefault(entry.id, entry)
    return list(found.values())


def _whole(goal: str, feature: str, src: str, origin: str, today: str) -> Entry:
    """-> the one entry that stands for request GOAL: its first line of text as the problem, the stored request file SRC as its source."""
    first = next((text for line in goal.splitlines() if (text := line.strip(_HEADING_MARKS))), "")
    problem = fit_text(first, BACKLOG_PROBLEM_MAX) or REQUEST_ENTRY_PROBLEM.format(feature=feature)
    return Entry(REQUEST_ENTRY_ID, today, BACKLOG_FEATURE_KIND, problem, REQUEST_ENTRY_DONE, (src,), origin)


def ensure(root: str, feature: str, folder: str, goal: str, today: str = "") -> list[Entry]:
    """Write the entries file of FEATURE (work folder FOLDER, project ROOT) from its request text GOAL when it has none: the entries GOAL lists, else one for
    the whole request. -> the entries written; [] when the file is there, the request is empty or the project turned REQUEST_ENTRIES_KEY off."""
    if os.path.exists(entries_path(folder)) or not goal.strip() or not project(root).get(REQUEST_ENTRIES_KEY):
        return []
    root = os.path.abspath(root)
    src = os.path.relpath(os.path.join(folder, REQUEST_FILE), root)
    day = today or datetime.now(UTC).date().isoformat()
    entries = listed(goal) or [_whole(goal, feature, src, os.path.basename(root), day)]
    write_text(entries_path(folder), "".join(f"{render_line(entry)}\n" for entry in entries))
    return entries


def planner_rules(root: str, folder: str) -> str:
    """-> the planner's rules for the entries of the feature in FOLDER: the card rules, and for two or more entries the rule that a task names its entry."""
    entries = folder_entries(folder)
    note = REQUEST_PLAN_NOTE.format(ids=", ".join(e.id for e in entries), path=os.path.relpath(entries_path(folder), os.path.abspath(root)))
    return card_rules(root, folder) + (note if len(entries) > 1 else "")
