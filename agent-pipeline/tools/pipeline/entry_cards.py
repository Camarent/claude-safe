"""The backlog entries of a feature and their cards: which entry a task closes, and the text that carries both into a brief.

A feature made from backlog entries keeps them in its feedback file (backlog_batch). A probe may add one card per entry
(`cards/<id>.md`, entry_probe). A feature without that file has no entries: every function here then gives nothing."""

import os
import re
from collections.abc import Collection, Iterable

from .backlog_file import Entry, parse_line, render_line
from .configuration import BACKLOG_BATCH_ENTRIES_FILE, BACKLOG_BATCH_FEEDBACK_DIR, PHASES_DIR, WORK_DIR, project
from .configuration.entry_flow import (
    CARD_MAX_CHARS,
    CARD_RESEARCH_LINE,
    CARD_SCENARIOS,
    CARD_SECTIONS,
    CARD_SPEC_FINDINGS,
    CARDS_DIR,
    ENTRY_BRIEFS_KEY,
    ENTRY_HEADER,
    ENTRY_ID_PATTERN,
    EXAMINER_STEP_PREFIX,
    PAIRS_STEP,
)
from .nits_store import split_stage
from .plan_files import is_finish_dir
from .task_text import field
from .util import read_text, write_text

_ID_RE = re.compile(ENTRY_ID_PATTERN)
_HEADING_RE = re.compile(r"^(#{2,3})\s+(.+?)\s*$")
_HEADING_LEAD_RE = re.compile(r"^(?:\d+\s*[.):]\s*)?")  # `2. Reproduction`
_MARKUP_RE = re.compile(r"[*_`]")
_FENCE = "```"


def feature_folder(root: str, stage: str) -> str:
    """-> the work folder of the feature of STAGE (a phase stage gives the folder of its feature)."""
    return os.path.join(os.path.abspath(root), WORK_DIR, split_stage(stage)[0])


def folder_entries(feature_dir: str) -> list[Entry]:
    """-> the backlog entries of the feature in FEATURE_DIR, in file order; [] when it was not made from entries."""
    text = read_text(os.path.join(feature_dir, BACKLOG_BATCH_FEEDBACK_DIR, BACKLOG_BATCH_ENTRIES_FILE))
    return [entry for line in text.splitlines() if (entry := parse_line(line)) is not None]


def stage_entries(root: str, stage: str) -> list[Entry]:
    """-> the backlog entries of the feature of STAGE."""
    return folder_entries(feature_folder(root, stage))


def feature_of_stage_dir(stage_dir: str) -> str:
    """-> the feature folder of a stage folder path (`.work/F` or `.work/F/phases/NN-x`)."""
    head, sep, _ = os.path.abspath(stage_dir).partition(f"/{PHASES_DIR}/")
    return head if sep else os.path.abspath(stage_dir)


def last_phase(stage: str) -> bool:
    """-> True for a plain stage (its name or folder) and for the finish phase of a feature: every task of the feature is merged there."""
    head, sep, _ = stage.rpartition(f"/{PHASES_DIR}/")
    return not (head and sep) or is_finish_dir(stage.rsplit("/", 1)[-1])


def examiner_count(stage_dir: str) -> int:
    """-> the most examiner sessions of the stage in STAGE_DIR: a first and a second look per entry, and at the entry pairs; 0 before the last phase."""
    entries = folder_entries(feature_of_stage_dir(stage_dir)) if last_phase(stage_dir) else []
    return 2 * (len(entries) + 1) if entries else 0


def entry_of_step(step_id: str) -> str:
    """-> the entry id an examiner step judges (`audit-exam-L7-2` -> L7); "" for the pairs step and for any other step."""
    if not step_id.startswith(EXAMINER_STEP_PREFIX) or step_id.startswith(PAIRS_STEP):
        return ""
    return step_id.removeprefix(EXAMINER_STEP_PREFIX).split("-", 1)[0]


def entries_of_text(entries: Iterable[Entry], text: str) -> list[Entry]:
    """-> the ENTRIES a task file TEXT closes: the ids of its `Entry:` header, else those of its title line, else the only entry of the feature.
    A word of the title that looks like an id but is no entry (`L2 cache`) does not count."""
    entries = list(entries)
    title = text.lstrip().split("\n", 1)[0]
    named = set(_ID_RE.findall(" ".join(field(text, ENTRY_HEADER)))) or set(_ID_RE.findall(title)) & {e.id for e in entries}
    return [e for e in entries if e.id in named] if named else entries if len(entries) == 1 else []


def task_entries(root: str, stage: str, task_id: str) -> list[Entry]:
    """-> the entries task TASK_ID of STAGE closes."""
    return entries_of_text(stage_entries(root, stage), read_text(os.path.join(os.path.abspath(root), WORK_DIR, stage, f"{task_id}.md")))


def card_path(feature_dir: str, entry_id: str) -> str:
    """-> the card file of entry ENTRY_ID, which may not exist."""
    return os.path.join(feature_dir, CARDS_DIR, f"{entry_id}.md")


def read_card(feature_dir: str, entry_id: str) -> str:
    """-> the card text of entry ENTRY_ID, "" when it has none."""
    return read_text(card_path(feature_dir, entry_id))


def is_research(card: str) -> bool:
    """-> True when the CARD says its entry needs a research task before its design."""
    return any(is_research_line(line) for line in card.splitlines())


def is_research_line(line: str) -> bool:
    """-> True for the CARD_RESEARCH_LINE, also in bold, as a list item, in other case or with a full stop."""
    return " ".join(_MARKUP_RE.sub("", line).strip(" -.").lower().split()) == CARD_RESEARCH_LINE.lower()


def heading_of(line: str) -> tuple[str, str] | None:
    """-> (section name, the words after it) of a card heading LINE, None for any other line. A known section is found under a number, markup, other case
    or words behind its name (`### 3. **Scenarios** (runnable):`); an unknown `## ` heading keeps its text, an unknown `### ` one is part of its section."""
    m = _HEADING_RE.match(line)
    if not m:
        return None
    text = _HEADING_LEAD_RE.sub("", _MARKUP_RE.sub("", m[2]))
    for name in (*CARD_SECTIONS, CARD_SPEC_FINDINGS):
        if re.match(rf"{re.escape(name)}(?!\w)", text, re.I):
            return name, text[len(name) :].strip(" :-\u2013\u2014")
    return (m[2], "") if m[1] == "##" else None


def plain_headings(text: str) -> str:
    """-> card TEXT with each known section under its plain heading; words that stood behind the name become the first line of the section. Code fences stay."""
    lines, fenced = [], False
    for line in text.splitlines():
        fenced ^= line.lstrip().startswith(_FENCE)
        found = None if fenced else heading_of(line)
        lines += [line] if found is None else [f"## {found[0]}", *([found[1]] if found[1] else [])]
    return "\n".join(lines)


def probed(card: str) -> bool:
    """-> True when CARD holds more than the spec findings a script added: a probe or a person wrote it."""
    return bool(without_section(card, CARD_SPEC_FINDINGS))


def card_sections(card: str) -> dict[str, str]:
    """-> {heading: body} of the `## ` sections of CARD, in order; the text before the first one is left out."""
    found: dict[str, list[str]] = {}
    body: list[str] | None = None
    for line in card.splitlines():
        if heading := heading_of(line):
            body = found.setdefault(heading[0], [])
        elif body is not None:
            body.append(line)
    return {name: "\n".join(lines).strip() for name, lines in found.items()}


def without_section(card: str, name: str) -> str:
    """-> CARD without its `## NAME` section."""
    kept, skip = [], False
    for line in card.splitlines():
        if heading := heading_of(line):
            skip = heading[0] == name
        if not skip:
            kept.append(line)
    return "\n".join(kept).strip()


def add_spec_findings(feature_dir: str, entry_id: str, findings: Collection[str]) -> bool:
    """Add the FINDINGS an examiner made about the spec to the card of ENTRY_ID, under their own heading; one already there is not added again.
    -> True when the card changed. An entry without a card gets one that holds them."""
    card = read_card(feature_dir, entry_id).rstrip()
    new = [line for text in findings if (line := f"- {' '.join(text.split())}") not in card.splitlines()]
    if not new:
        return False
    heading = f"## {CARD_SPEC_FINDINGS}"
    if heading not in card.splitlines():
        card = f"{card}\n\n{heading}".lstrip()
    write_text(card_path(feature_dir, entry_id), "\n".join([card, *new]) + "\n")
    return True


def _card_text(feature_dir: str, entry_id: str, hidden: Collection[str]) -> str:
    card = read_card(feature_dir, entry_id)
    for name in hidden:
        card = without_section(card, name)
    if not card.strip():
        return ""
    where = "" if hidden else f" (from {card_path(feature_dir, entry_id)})"
    cut = f"\n... cut: read the rest in {card_path(feature_dir, entry_id)}" if len(card) > CARD_MAX_CHARS and not hidden else ""
    return f"\nCard of {entry_id}{where}:\n{card[:CARD_MAX_CHARS].strip()}{cut}"


def entries_text(feature_dir: str, entries: Iterable[Entry], hidden: Collection[str] = ()) -> str:
    """-> the line of each entry, unchanged, with its card below it. HIDDEN card sections are left out, and the card file is then not named."""
    return "\n".join(f"{render_line(e)}{_card_text(feature_dir, e.id, hidden)}" for e in entries)


def briefs_on(root: str) -> bool:
    """-> True when the project's briefs carry the entries (ENTRY_BRIEFS_KEY)."""
    return bool(project(root).get(ENTRY_BRIEFS_KEY))


def task_note(root: str, stage: str, task_id: str, use: str) -> str:
    """-> the brief text with the entries of a task and their cards, after the sentence USE that says what they are for; "" when it has none."""
    entries = task_entries(root, stage, task_id) if briefs_on(root) else []
    if not entries:
        return ""
    return f"\n{use}\n{entries_text(feature_folder(root, stage), entries)}\n"


DEV_USE = (
    "Backlog entry of this task: the owner's own words, which the task file serves. Build what the entry asks for; when the task file misses or "
    "contradicts it, say so in your report (ESCALATE when it changes what you build):"
)
REVIEW_USE = (
    "Backlog entry of this task: judge the diff against the entry too, not only against the Done lines. A diff that meets the Done lines and leaves "
    f"the entry's own case or a card scenario ({CARD_SCENARIOS}) broken is a FAIL:"
)
