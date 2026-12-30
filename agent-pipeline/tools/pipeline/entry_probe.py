"""The probe of a backlog entry: one session that runs the real code before anybody plans, and writes the entry card the later briefs carry.

The session has no Write tool: its reply is the card. A script marks what it did not prove, so a guess never reads as a fact."""

import os
import re
from concurrent.futures import ThreadPoolExecutor

from . import claude, metrics
from . import session as session_mod
from .backlog_file import Entry, render_line
from .briefs_text import NAV
from .configuration import ENV_SCRATCH_DIR, SCRATCH_DIR, SCRATCH_ENV, project
from .configuration.entry_flow import (
    CARD_DECISIONS,
    CARD_FINISH,
    CARD_NOT_CHECKED,
    CARD_NOT_WALKED,
    CARD_RAN,
    CARD_REQUIRED,
    CARD_RESEARCH_LINE,
    CARD_SEAMS,
    CARD_SECTIONS,
    CARDS_DIR,
    ENTRY_PROBE_KEY,
    PROBE_BUDGET_KEY,
    PROBE_EFFORT,
    PROBE_MODEL_KEY,
    PROBE_PARALLEL,
    PROBE_SKIP_KINDS,
    PROBE_STEP_PREFIX,
    SUGGESTION_FIELD,
)
from .configuration.verdicts import EXAMINER
from .entry_cards import card_path, card_sections, folder_entries, is_research, read_card
from .plan_entries import CARD_RULES
from .plan_files import feature_dir
from .util import write_text

_BULLET = "- "
_START_RE = re.compile(r"^(?:## |Status:)", re.M)  # the card starts here: words before it are chat
_FENCE_RE = re.compile(r"\n```json status\n.*", re.S)

_WALK = {
    CARD_SECTIONS[0]: "what the owner wants to be true, in one paragraph, and the incident behind it",
    CARD_SECTIONS[1]: "the command that shows the incident or the missing behaviour, and its real output; when you could not reproduce it, what you tried",
    CARD_SECTIONS[2]: "six or more, each as input and expected result, with boundary values, wrong input, and cases where the change meets existing code",
    CARD_SEAMS: "every existing mechanism that consumes, filters, counts or rewrites what the change will make: file and symbol, and what goes wrong there "
    "when the change ignores it",
    CARD_FINISH: "follow the result to the close of the work: the last phase, the re-run after a stop, the final report. Name each step there that reads it, "
    "or `none` with what you looked at",
    CARD_SECTIONS[5]: "each place where a list would stand for a class: name the class, not the list",
    CARD_DECISIONS: f"the choices the entry leaves open, your recommendation and its reason. Run the case of each one, and end its line with {CARD_RAN}; "
    f"a line you did not run ends with {CARD_NOT_CHECKED}",
}


def probe_prompt(a, entry: Entry) -> str:
    """-> the brief of the probe of ENTRY."""
    shape = "\n".join(f"## {name}\n{what}" for name, what in _WALK.items())
    return (
        f"Mode: probe. Project dir: {os.path.abspath(a.dir)}. You run before anybody plans or builds backlog entry {entry.id}. Change nothing and design "
        "nothing: run the real code and write the entry card that the planner, the developer and the reviewer will work from.\n"
        f"{render_line(entry)}\n"
        "Your reply is the card, about 40 to 60 lines, with these sections in this order, one `- ` line per point:\n"
        f"{shape}\n"
        f"Put the line `{CARD_RESEARCH_LINE}` above the first section when the cause is not the one the entry names, or when you could not reproduce the "
        f"problem: the plan then finds the facts before it designs.\n"
        f"Scratchpad for temp files: {os.path.join(feature_dir(a), SCRATCH_DIR)}/ (write nothing elsewhere).{NAV}"
    )


def _marked(line: str) -> str:
    """-> the Decisions LINE, with the not-checked mark when it has no mark of its own."""
    return line if not line.startswith(_BULLET) or line.rstrip().endswith((CARD_RAN, CARD_NOT_CHECKED)) else f"{line.rstrip()} {CARD_NOT_CHECKED}"


def card_of(reply: str) -> str:
    """-> the card in a probe's REPLY, "" when it is none (a CARD_REQUIRED section is missing). A decision without a mark was not checked, and a missing
    finish section says so."""
    text = _FENCE_RE.sub("", f"\n{reply}").strip()
    start = _START_RE.search(text)
    card = text[start.start() :].strip() if start else ""
    sections = card_sections(card)
    if not all(sections.get(name) for name in CARD_REQUIRED):
        return ""
    lines, inside = [], False
    for line in card.splitlines():
        if line.startswith("## "):
            inside = line.strip() == f"## {CARD_DECISIONS}"
        lines.append(_marked(line) if inside else line)
    if not sections.get(CARD_FINISH):
        lines = [line for line in lines if line.strip() != f"## {CARD_FINISH}"]
        lines += ["", f"## {CARD_FINISH}", CARD_NOT_WALKED]
    return "\n".join(lines) + "\n"


def _probe_one(a, cfg: dict, entry: Entry) -> dict:
    """Run the probe session of ENTRY. -> its usage dict."""
    scratch = os.path.join(feature_dir(a), SCRATCH_DIR)
    os.makedirs(scratch, exist_ok=True)
    args = claude.claude_args(EXAMINER, cfg.get(PROBE_MODEL_KEY), PROBE_EFFORT, probe_prompt(a, entry), a.dir, scratch=scratch)
    args = claude.with_budget(args, cfg.get(PROBE_BUDGET_KEY))
    return session_mod.session_of(a)(args, a.dir, env_extra={ENV_SCRATCH_DIR: scratch, SCRATCH_ENV: scratch}, role=EXAMINER)


def seam_count(card: str) -> int:
    """-> the number of points in the Seams section of CARD: the measure a later model choice by seams needs."""
    return sum(line.startswith(_BULLET) for line in card_sections(card).get(CARD_SEAMS, "").splitlines())


def probe_entries(a, c) -> None:
    """Write the card of each entry of the feature that has none. An entry whose probe gave no card is planned from its line alone."""
    cfg, folder = project(a.dir), feature_dir(a)
    if not cfg.get(ENTRY_PROBE_KEY):
        return
    todo = [e for e in folder_entries(folder) if e.kind not in PROBE_SKIP_KINDS and not read_card(folder, e.id)]
    with ThreadPoolExecutor(max_workers=PROBE_PARALLEL) as pool:
        for entry, used in zip(todo, pool.map(lambda e: _probe_one(a, cfg, e), todo), strict=True):
            card = "" if used["error"] else card_of(used["result"] or "")
            if card:
                write_text(card_path(folder, entry.id), card)
            metrics.session_line(c, f"{PROBE_STEP_PREFIX}{entry.id}", EXAMINER, cfg.get(PROBE_MODEL_KEY), used, verdict="DONE" if card else "BLOCKED")
            metrics.event(c, "probe", entry=entry.id, card=bool(card), seams=seam_count(card), research=is_research(card))


def card_rules(root: str, feature_folder: str) -> str:
    """-> the planner's rules for a feature whose entries have cards, "" when none has."""
    if not any(read_card(feature_folder, e.id) for e in folder_entries(feature_folder)):
        return ""
    where = os.path.relpath(os.path.join(feature_folder, CARDS_DIR), os.path.abspath(root))
    return CARD_RULES.format(folder=where, suggestion=SUGGESTION_FIELD, research=CARD_RESEARCH_LINE, unchecked=CARD_NOT_CHECKED)
