"""The entries of a feature that was not made from the backlog: `cs-plan run` writes them from its request.

Entry text in the briefs, the cards and the examiners all read the entries file of the feature (entry_cards). A feature that starts from a prompt file
had none, so none of them ran. Here the request gives the file: the backlog lines it holds, unchanged, and one entry that names the stored
request as its source for the rest of its text, or for the whole request when it lists no entry."""

import hashlib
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
from .configuration.entry_flow import (
    REQUEST_ENTRIES_KEY,
    REQUEST_ENTRY_DONE,
    REQUEST_ENTRY_ID,
    REQUEST_ENTRY_PROBLEM,
    REQUEST_MARK,
    REQUEST_PHASE_NOTE,
    REQUEST_PLAN_NOTE,
    REQUEST_REST_DONE,
    REQUEST_REST_KEY,
)
from .entry_cards import folder_entries
from .entry_probe import card_rules
from .util import read_text, write_text

_LIST_MARKS = "-*"
_HEADING_MARKS = "# \t"


def entries_path(folder: str) -> str:
    """-> the entries file of the feature in FOLDER."""
    return os.path.join(folder, BACKLOG_BATCH_FEEDBACK_DIR, BACKLOG_BATCH_ENTRIES_FILE)


def _line_entry(line: str) -> Entry | None:
    """-> the entry a request LINE holds in the form of the backlog file, whatever its indent and list mark; None for any other line."""
    return parse_line("- " + line.strip().lstrip(_LIST_MARKS).strip())


def listed(goal: str) -> list[Entry]:
    """-> the backlog entries the request text GOAL holds, one per id, in its order. A line counts when it is an entry in the form of the backlog file;
    indent and another list mark do not matter. A blocked entry is left out."""
    found: dict[str, Entry] = {}
    for line in goal.splitlines():
        entry = _line_entry(line)
        if entry is not None and entry.blocked is None:  # a blocked entry is held back, as in a batch
            found.setdefault(entry.id, entry)
    return list(found.values())


def _rest(goal: str) -> str:
    """-> the text of request GOAL without its entry lines, the blocked ones too, and without blank lines and heading marks."""
    return "\n".join(text for line in goal.splitlines() if (text := line.strip(_HEADING_MARKS)) and _line_entry(line) is None)


def _prose_entry(goal: str, done: str, feature: str, src: str, origin: str, today: str) -> Entry:
    """-> the entry that stands for the text GOAL of a request: its first line as the problem, DONE, the stored request file SRC as its source."""
    first = next((text for line in goal.splitlines() if (text := line.strip(_HEADING_MARKS))), "")
    problem = fit_text(first, BACKLOG_PROBLEM_MAX) or REQUEST_ENTRY_PROBLEM.format(feature=feature)
    return Entry(REQUEST_ENTRY_ID, today, BACKLOG_FEATURE_KIND, problem, done, (src,), origin)


def _outdated(text: str, mark: str) -> bool:
    """-> True for the TEXT of an entries file that was made from a request other than the one of MARK; a file without such a mark was not made here."""
    first = text.split("\n", 1)[0]
    return first != mark and first.startswith(REQUEST_MARK.split("{", 1)[0])


def ensure(root: str, feature: str, folder: str, goal: str, today: str = "") -> list[Entry]:
    """Write the entries file of FEATURE (work folder FOLDER, project ROOT) from its request text GOAL when it has none, or one made from another text:
    the entries GOAL lists, and one for its other text when it lists none or that text has REQUEST_REST_KEY characters. -> the entries written; [] when the file
    is up to date or was not made here (the backlog loop wrote it), the request is empty or the project turned REQUEST_ENTRIES_KEY off."""
    cfg = project(root)
    path = entries_path(folder)
    mark = REQUEST_MARK.format(digest=hashlib.sha256(goal.encode()).hexdigest())
    if not goal.strip() or not cfg.get(REQUEST_ENTRIES_KEY) or (os.path.exists(path) and not _outdated(read_text(path), mark)):
        return []
    root = os.path.abspath(root)
    src = os.path.relpath(os.path.join(folder, REQUEST_FILE), root)
    day = today or datetime.now(UTC).date().isoformat()
    entries, rest = listed(goal), _rest(goal)
    if not entries or len(rest) >= cfg[REQUEST_REST_KEY]:
        done = REQUEST_REST_DONE if entries else REQUEST_ENTRY_DONE
        entries.append(_prose_entry(rest, done, feature, src, os.path.basename(root), day))
    write_text(path, "".join(f"{line}\n" for line in (mark, *map(render_line, entries))))
    return entries


def planner_rules(root: str, folder: str, one_phase: bool = False) -> str:
    """-> the planner's rules for the entries of the feature in FOLDER: the card rules, and for two or more entries the rule that a task names its entry.
    ONE_PHASE: the brief plans one phase, which covers its own entries only, not every entry."""
    entries = folder_entries(folder)
    note = (REQUEST_PHASE_NOTE if one_phase else REQUEST_PLAN_NOTE).format(
        ids=", ".join(e.id for e in entries), path=os.path.relpath(entries_path(folder), os.path.abspath(root))
    )
    return card_rules(root, folder) + (note if len(entries) > 1 else "")
