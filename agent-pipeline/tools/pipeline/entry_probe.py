"""The probe of a backlog entry: one session that runs the real code before anybody plans, and writes the entry card the later briefs carry.

The card is a field of its report: one list of points per section. A script marks what it did not prove, so a guess never reads as a fact."""

import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import claude, metrics
from . import session as session_mod
from .backlog_file import Entry, render_line
from .briefs_text import BASH_NOTE, report_ask
from .configuration import DONE, ENV_SCRATCH_DIR, SCRATCH_DIR, SCRATCH_ENV, project
from .configuration.entry_flow import (
    CARD_DECISIONS,
    CARD_FINISH,
    CARD_KEY,
    CARD_NOT_CHECKED,
    CARD_NOT_WALKED,
    CARD_RAN,
    CARD_REPRODUCTION,
    CARD_REQUIRED,
    CARD_RESEARCH_KEY,
    CARD_RESEARCH_LINE,
    CARD_SEAMS,
    CARD_SECTIONS,
    CARDS_DIR,
    ENTRY_PROBE_KEY,
    PROBE_EFFORT,
    PROBE_MODEL_KEY,
    PROBE_PARALLEL,
    PROBE_SKIP_KINDS,
    PROBE_STEP_PREFIX,
    SUGGESTION_FIELD,
)
from .configuration.verdicts import EXAMINER
from .entry_cards import card_path, card_sections, folder_entries, heading_of, is_research, is_research_line, plain_headings, probed, read_card
from .plan_entries import CARD_RULES
from .plan_files import feature_dir
from .project_commands import commands_clause
from .turn_caps import probe_cap
from .util import read_text, write_text

_BULLET = "- "
_START_RE = re.compile(r"^(?:## |Status:)", re.M)  # the card starts here: words before it are chat
_FENCE_RE = re.compile(r"\n```json status\n.*", re.S)

_WALK = {
    CARD_SECTIONS[0]: "what the owner wants to be true, in one paragraph, and the incident behind it",
    CARD_SECTIONS[
        1
    ]: "the command that shows the incident or the missing behaviour, and its real output; when you could not reproduce it, what you tried; when "
    f"the code cannot run here, the command, its error and {CARD_NOT_CHECKED}",
    CARD_SECTIONS[2]: "six or more, each as input and expected result, with boundary values, wrong input, and cases where the change meets existing code",
    CARD_SEAMS: "every existing mechanism that consumes, filters, counts or rewrites what the change will make: file and symbol, and what goes wrong there "
    "when the change ignores it",
    CARD_FINISH: "follow the result to the close of the work: the last phase, the re-run after a stop, the final report. Name each step there that reads it, "
    "or `none` with what you looked at",
    CARD_SECTIONS[5]: "each place where a list would stand for a class: name the class, not the list",
    CARD_DECISIONS: f"the choices the entry leaves open, your recommendation and its reason. Run the case of each one, and end its line with {CARD_RAN}; "
    f"a line you did not run ends with {CARD_NOT_CHECKED}",
}


def probe_prompt(a, cfg: dict, entry: Entry) -> str:
    """-> the brief of the probe of ENTRY in the project with settings CFG."""
    scratch = os.path.abspath(os.path.join(feature_dir(a), SCRATCH_DIR))
    report = os.path.abspath(_reply_path(feature_dir(a), entry))
    shape = "\n".join(f'"{name}": {what}' for name, what in _WALK.items())
    return (
        f"Mode: probe. Project dir: {os.path.abspath(a.dir)}. You run before anybody plans or builds backlog entry {entry.id}. Change nothing and design "
        "nothing: run the real code and write the entry card that the planner, the developer and the reviewer will work from.\n"
        f"{render_line(entry)}\n"
        f'The card is the key "{CARD_KEY}" of your report: an object with these sections in this order, each a list of texts, one text per point, about 40 to '
        "60 points in all:\n"
        f"{shape}\n"
        f'Add the key "{CARD_RESEARCH_KEY}": true when the cause is not the one the entry names, or when the code ran and did '
        f"not show the problem: the plan then finds the facts before it designs. Code that cannot run here is no reason for it.\n"
        f"{commands_clause(cfg, scratch).strip()}\n"
        f"Scratchpad for temp files: {scratch}/ (write nothing elsewhere).{BASH_NOTE} "
        + report_ask("your report", DONE, report, keys="It has no other key and no text after the object: every word goes into the card. ")
        + "Then reply with exactly: REPORT"
    )


def _points_fault(points: object) -> str:
    if not isinstance(points, list) or not points or not all(isinstance(point, str) and point.strip() for point in points):
        return " takes a list of texts, one per point"
    if any(heading_of(line) for point in points for line in point.splitlines()):
        return " holds a heading: start no line of a point with `#`"
    return ""


def card_fault(card: object) -> str:
    """-> what is wrong with the CARD field of a probe report, by the name of its section; "" when card_of takes it."""
    if not isinstance(card, dict):
        return f"the field {CARD_KEY} is missing"
    unknown = [name for name in card if name not in CARD_SECTIONS]
    if unknown:
        return f"unknown section {', '.join(unknown)}; the sections are {', '.join(CARD_SECTIONS)}"
    missing = next((name for name in CARD_REQUIRED if name not in card), "")
    if missing:
        return f"{CARD_KEY}.{missing} is missing"
    return next((f"{CARD_KEY}.{name}{fault}" for name, points in card.items() if (fault := _points_fault(points))), "")


def card_text(card: dict[str, list[str]], research: bool) -> str:
    """-> the well-formed CARD field of a probe report (card_fault) as the text card_of reads. RESEARCH puts the research line above it."""
    parts = [f"{CARD_RESEARCH_LINE}\n"] if research else []
    parts += ["\n".join([f"## {name}", *(_BULLET + point.strip() for point in card[name])]) + "\n" for name in CARD_SECTIONS if name in card]
    return "\n".join(parts)


def _marked(line: str) -> str:
    """-> the Decisions LINE, with the not-checked mark when it has no mark of its own."""
    return line if not line.startswith(_BULLET) or line.rstrip().endswith((CARD_RAN, CARD_NOT_CHECKED)) else f"{line.rstrip()} {CARD_NOT_CHECKED}"


def card_of(reply: str) -> str:
    """-> the card in a probe's report REPLY, "" when it is none (a CARD_REQUIRED section is missing). A decision without a mark was not checked, and a missing
    finish section says so."""
    text = plain_headings(_FENCE_RE.sub("", f"\n{reply}").strip())
    text = "\n".join(CARD_RESEARCH_LINE if is_research_line(line) else line for line in text.splitlines())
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
    cap = probe_cap(cfg)
    prompt = probe_prompt(a, cfg, entry)
    args = cap.args(claude.claude_args(EXAMINER, cfg.get(PROBE_MODEL_KEY), PROBE_EFFORT, prompt, a.dir, max_turns=cap.turns, scratch=scratch))
    env = {ENV_SCRATCH_DIR: scratch, SCRATCH_ENV: scratch, **session_mod.report_env(EXAMINER, _reply_path(feature_dir(a), entry), PROBE_STEP_PREFIX + entry.id)}
    return session_mod.session_of(a)(args, a.dir, env_extra=env, role=EXAMINER)


def _reply_path(folder: str, entry: Entry) -> str:
    """-> the report file of the probe of ENTRY; it stays only when no card could be made from it."""
    return os.path.join(folder, SCRATCH_DIR, f"{PROBE_STEP_PREFIX}{entry.id}-reply.md")


def _save(folder: str, entry: Entry, card: str) -> None:
    """Write the CARD of ENTRY; the spec findings a script already put in its file stay, below it."""
    found = read_card(folder, entry.id).strip()
    write_text(card_path(folder, entry.id), f"{card.rstrip()}\n\n{found}\n" if found else card)


def _no_card(folder: str, entry: Entry, reply: str) -> None:
    """Tell the user that the probe of ENTRY gave no card, and keep its REPLY, so the next plan run does not pay for the same one again."""
    where = "its session failed or gave no reply, the next cs-plan run probes it again"
    if reply.strip():
        path = _reply_path(folder, entry)
        write_text(path, reply)
        where = f"its reply lacks one of the sections {', '.join(CARD_REQUIRED)}: see {path} (delete it to probe again, or write {card_path(folder, entry.id)})"
    print(f"cs-plan: the probe of {entry.id} gave no card, so the entry is planned from its line alone; {where}", file=sys.stderr, flush=True)


def _tell_not_run(entry: Entry, card: str) -> None:
    """Tell the user when the probe of ENTRY could not run the project's code, so its CARD holds what was read, not what was seen."""
    lines = [line for line in card_sections(card).get(CARD_REPRODUCTION, "").splitlines() if CARD_NOT_CHECKED in line]
    if lines:
        print(f"cs-plan: the probe of {entry.id} could not run the code: {lines[0].removeprefix(_BULLET)}", file=sys.stderr, flush=True)


def _report_of(folder: str, entry: Entry, used: dict) -> str:
    """-> the report the probe of ENTRY wrote, else the last words of its session USED; "" when that failed."""
    return read_text(_reply_path(folder, entry)) or ("" if used["error"] else used["result"] or "")


def _kept_reply(folder: str, entry: Entry) -> bool:
    """-> True when an earlier run already paid for a probe of ENTRY and kept its reply. The reply is read again first: it may give a card now."""
    reply = read_text(_reply_path(folder, entry))
    if card := card_of(reply):
        _save(folder, entry, card)
    elif reply:
        _no_card(folder, entry, reply)
    return bool(reply)


def seam_count(card: str) -> int:
    """-> the number of points in the Seams section of CARD: the measure a later model choice by seams needs."""
    return sum(line.startswith(_BULLET) for line in card_sections(card).get(CARD_SEAMS, "").splitlines())


def probe_entries(a, c) -> None:
    """Write the card of each entry of the feature that has none. An entry whose probe gave no card is planned from its line alone,
    and the user is told."""
    cfg, folder = project(a.dir), feature_dir(a)
    if not cfg.get(ENTRY_PROBE_KEY):
        return
    todo = [e for e in folder_entries(folder) if e.kind not in PROBE_SKIP_KINDS and not probed(read_card(folder, e.id)) and not _kept_reply(folder, e)]
    with ThreadPoolExecutor(max_workers=PROBE_PARALLEL) as pool:
        for entry, used in zip(todo, pool.map(lambda e: _probe_one(a, cfg, e), todo), strict=True):
            report = _report_of(folder, entry, used)
            card = card_of(report)
            if card:
                _save(folder, entry, card)
                Path(_reply_path(folder, entry)).unlink(missing_ok=True)  # a card that somebody deletes is probed again
                _tell_not_run(entry, card)
            else:
                _no_card(folder, entry, report)
            metrics.session_line(c, f"{PROBE_STEP_PREFIX}{entry.id}", EXAMINER, cfg.get(PROBE_MODEL_KEY), used, verdict="DONE" if card else "BLOCKED")
            metrics.event(c, "probe", entry=entry.id, card=bool(card), seams=seam_count(card), research=is_research(card))


def card_rules(root: str, feature_folder: str) -> str:
    """-> the planner's rules for a feature whose entries have cards, "" when none has."""
    if not any(probed(read_card(feature_folder, e.id)) for e in folder_entries(feature_folder)):
        return ""
    where = os.path.relpath(os.path.join(feature_folder, CARDS_DIR), os.path.abspath(root))
    return CARD_RULES.format(folder=where, suggestion=SUGGESTION_FIELD, research=CARD_RESEARCH_LINE, unchecked=CARD_NOT_CHECKED)
