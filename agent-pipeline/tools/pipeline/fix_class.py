"""Fix tasks cover a class of fault and the entries that failed: the clauses of the fix-plan brief that ask for it, and the start checks that read it back."""

import os

from .configuration import AUDIT_STEP_PREFIX, EV_REPORT, FIXES, ORCH_LOG, project
from .configuration.entry_flow import (
    CARDS_DIR,
    ENTRY_HEADER,
    EXAMINER_STEP_PREFIX,
    FAULT_CLASS_HEADER,
    FIX_CLASS_KEY,
    FIX_CLASS_PREFIX,
    FIX_SCOPE_PREFIX,
    OFF_ENTRY_HEADING,
    OTHER_SITES_HEADER,
)
from .entry_cards import briefs_on, entries_of_text, entries_text, entry_of_step, feature_folder, feature_of_stage_dir, folder_entries, stage_entries
from .plan_check_task import workspace
from .plan_files import paths_in
from .task_text import done_block, field, has_fix_origin
from .util import read_jsonl, read_text

SITE_SEP = ";"
NO_SITES = "none"

_CLASS_CLAUSE = (
    " Fix the class of a fault, not the one instance: for each finding name the class (the rule that was broken, in one line), then search the "
    "whole repo for every other site of that class: the sibling script, the second entry point, the other mode, the copy of the list. Every fix task "
    f"file gets two more header lines: `{FAULT_CLASS_HEADER}: <the rule that was broken>` and `{OTHER_SITES_HEADER}: <path symbol>; <path symbol>` "
    f"(or `{OTHER_SITES_HEADER}: none - <the search that found no other>`). The task covers each site it lists: its path is in the task's Done or "
    "Predicted paths. A script checks both lines."
)


def class_clause(root: str) -> str:
    """-> the fix-plan brief text on the fault class and its other sites; "" when the project turned it off."""
    return _CLASS_CLAUSE if project(root).get(FIX_CLASS_KEY) else ""


def entries_clause(root: str, stage: str) -> str:
    """-> the fix-plan brief text with the entries of the feature and their cards, and the rule that a spec fault replans its entry only."""
    entries = stage_entries(root, stage) if briefs_on(root) else []
    if not entries:
        return ""
    return (
        f" A fix task for a backlog entry gets the header line `{ENTRY_HEADER}: <id>`. When a finding is about the spec (the card or the task text asked "
        f"for the wrong thing), replan that entry only: correct its card under `{CARDS_DIR}/`, write new tasks for it, and leave the tasks and the "
        f"cards of every other entry as they are. Skip the report section `{OFF_ENTRY_HEADING}`: a script filed it to the backlog."
        f" The entries of this feature:\n{entries_text(feature_folder(root, stage), entries)}\n"
    )


def _exam_verdicts(d: str) -> tuple[dict[str, str], bool]:
    """-> ({entry id: the last first-look verdict of its examiner}, whether another audit asked for fixes too) of stage folder D; ({}, False) once a second
    look ran: a later fix plan is not about the examiners."""
    looks: dict[str, str] = {}
    others: dict[str, str] = {}
    for e in read_jsonl(os.path.join(d, ORCH_LOG)):
        task = str(e.get("task") or "")
        if e.get("ev") != EV_REPORT or not task.startswith(AUDIT_STEP_PREFIX):
            continue
        entry = entry_of_step(task)
        if entry and task != EXAMINER_STEP_PREFIX + entry:
            return {}, False
        (looks if entry else others)[entry or task] = e.get("verdict", "")
    return looks, FIXES in others.values()


def fix_scope_problems(d: str, ents: list[dict], fix_plan: bool = False) -> list[str]:
    """-> the `fix-scope:` problems of the fix-plan round after the examiners: an entry they failed that no fix task names, and, when only examiners asked
    for fixes, a fix task for an entry they found met."""
    looks, others = _exam_verdicts(d) if fix_plan else ({}, False)
    failed = {entry for entry, verdict in looks.items() if verdict == FIXES}
    if not failed:
        return []
    entries = folder_entries(feature_of_stage_dir(d))
    texts = {e["id"]: read_text(os.path.join(d, f"{e['id']}.md")) for e in ents}
    planned = {tid: {e.id for e in entries_of_text(entries, text)} for tid, text in texts.items() if has_fix_origin(text)}
    probs = [
        f"{FIX_SCOPE_PREFIX} the examiner failed {entry}, but no fix task has the header line `{ENTRY_HEADER}: {entry}`"
        for entry in sorted(failed - set().union(*planned.values()))
    ]
    if not others:
        probs += [
            f"{FIX_SCOPE_PREFIX} {tid} plans {', '.join(sorted(ids))}, which the examiners did not fail: replan only {', '.join(sorted(failed))}"
            for tid, ids in planned.items()
            if ids and not ids & failed
        ]
    return probs


def _sites(text: str) -> list[str] | None:
    """-> the sites of the task's other-sites header, [] for `none - <search>`, None when the header is missing, empty or gives no search."""
    values = [v for v in field(text, OTHER_SITES_HEADER) if v]
    if not values:
        return None
    sites = [s.strip() for v in values for s in v.split(SITE_SEP) if s.strip()]
    if len(sites) == 1 and sites[0].lower().startswith(NO_SITES):
        return [] if sites[0][len(NO_SITES) :].strip(" -:.") else None
    return sites


def _task_problems(tid: str, text: str) -> list[str]:
    probs = []
    if not any(field(text, FAULT_CLASS_HEADER)):
        probs.append(f"{FIX_CLASS_PREFIX} {tid}: no `{FAULT_CLASS_HEADER}:` header line: name the rule that was broken, not the one instance")
    sites = _sites(text)
    if sites is None:
        probs.append(f"{FIX_CLASS_PREFIX} {tid}: no `{OTHER_SITES_HEADER}:` header line: list each other site as `path symbol`, or `none - <the search>`")
        return probs
    covered = "\n".join([*done_block(text), *paths_in(text)])
    probs += [
        f"{FIX_CLASS_PREFIX} {tid}: `{OTHER_SITES_HEADER}:` names {site}, but neither Done nor Predicted paths covers {site.split()[0].strip('`')}"
        for site in sites
        if site.split()[0].strip("`") not in covered
    ]
    return probs


def fix_class_problems(d: str, ents: list[dict], fix_plan: bool = False) -> list[str]:
    """-> one `fix-class:` problem per fix task of stage folder D that names no fault class or no other sites, or leaves a site it names out.
    Only a fix-plan round (FIX_PLAN) is checked, and only the tasks it wrote (their Origin header)."""
    if not fix_plan or not project(workspace(d)).get(FIX_CLASS_KEY):
        return []
    texts = {e["id"]: read_text(os.path.join(d, f"{e['id']}.md")) for e in ents}
    return [p for tid, text in texts.items() if has_fix_origin(text) for p in _task_problems(tid, text)]
