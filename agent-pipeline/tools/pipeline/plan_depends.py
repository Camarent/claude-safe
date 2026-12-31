"""Depends check: the `Depends:` line of each task file must name the same ids as its TASKS.md entry, and a task waits for the
task that makes a file it reads."""

import os
import re

from .configuration import NEEDS_SEP, TASKS_FILE
from .plan_files import PATH_FILE, paths_in
from .plan_rules_gates import transitive_deps
from .shared_lists import is_shared_list
from .task_text import done_block, field_block, lines
from .util import read_text

DEPENDS_LINE_RE = re.compile(r"^\s*depends\s*:\s*(.*)", re.I)
TASK_ID_RE = re.compile(r"task-\d+|ops-\d+", re.I)
GOAL_PATH_PREFIX = "goal-path: "  # a warning line: never fails a check (plan_problem.KIND_LEVELS)


def _needed_paths(text):
    """-> repo paths of the `Needs:` lines of a task file: it reads them as an earlier task leaves them, new or not."""
    return {p for _, v in lines(text, "Needs") if (p := v.partition(NEEDS_SEP)[0].strip().strip("`"))}


def _verified_paths(text):
    """-> repo paths a task file names in its `Pattern:` line (the first word) and its `Test:` and `Done:` blocks, continuation lines included
    (path-shaped tokens, backticks not needed)."""
    patterns = {v.split()[0].strip("`") for _, v in lines(text, "Pattern") if v.strip()}
    return patterns | {p for v in field_block(text, "Test") + done_block(text) for p in re.findall(PATH_FILE, v)}


def _goal_paths(text):
    """-> repo paths the `Goal:` block of a task file names."""
    return {p for v in field_block(text, "Goal") for p in re.findall(PATH_FILE, v)}


def _file_depends(text):
    """-> set of task ids on the `Depends:` lines of a task file (line start, case-insensitive)."""
    ids = set()
    for line in text.splitlines():
        m = DEPENDS_LINE_RE.match(line)
        if m:
            ids |= {t.lower() for t in TASK_ID_RE.findall(m.group(1))}
    return ids


def _fmt(ids):
    return ", ".join(sorted(ids)) if ids else "nothing"


def _on_base(repo, path) -> bool:
    """-> True when PATH exists in REPO (the base checkout). REPO None: nothing exists on the base."""
    return repo is not None and os.path.exists(os.path.join(repo, path))


def _closure_problems(d, e, universe, repo=None) -> list[str]:
    """-> messages for each path task E reads that a task outside E's transitive depends closure predicts. UNIVERSE is every entry of the stage. A path
    of a Needs line is always a problem; one only the Pattern, Test or Done names is one when it is missing on the base and E does not write it itself
    (two tasks that write one file are plan_edges.task_conflict) and it is no shared list, which orders nothing; one only the Goal names gives a `goal-path:` warning. No finding on a named path when
    the other task depends on E (a Depends line on it would cycle)."""
    f = os.path.join(d, e["id"] + ".md")
    if not os.path.isfile(f):
        return []
    text = read_text(f)
    own = set(paths_in(text))
    used = _needed_paths(text)
    verified = {p for p in _verified_paths(text) - used - own if not _on_base(repo, p) and not is_shared_list(p)}
    goal = {p for p in _goal_paths(text) - used - own - verified if not _on_base(repo, p)}  # a file on the base may be named for orientation only
    closure = transitive_deps(universe, e["id"])
    probs: list[str] = []
    for other in universe:
        of = os.path.join(d, other["id"] + ".md")
        if other["id"] == e["id"] or other["id"] in closure or not os.path.isfile(of):
            continue
        theirs = set(paths_in(read_text(of)))
        named = {"read": verified & theirs, "goal": goal & theirs} if e["id"] not in transitive_deps(universe, other["id"]) else {"read": set(), "goal": set()}
        probs.extend(
            f"{e['id']}: reads {p}, which {other['id']} produces, but {other['id']} is not in {e['id']}'s depends closure: add it to Depends"
            for p in sorted(used & theirs) + sorted(named["read"])
        )
        probs.extend(
            f"{GOAL_PATH_PREFIX}{e['id']}: the Goal names {p}, which {other['id']} makes, and {e['id']} does not depend on it: fine for a mention; a task "
            f"that reads the file names it on its `Inputs:` line and depends on {other['id']}"
            for p in sorted(named["goal"])
        )
    return probs


def depends_line_problems(d, ents, all_ents=None, repo=None) -> list[str]:
    """-> messages for entries whose task file `Depends:` ids differ from their TASKS.md depends (both sides compared as sets), and for a path an entry reads that a task outside its depends closure produces. ALL_ENTS (default ENTS) is the whole stage: the closure walk needs every dependency. REPO is the base checkout the paths of the Test and Done lines are looked up in."""
    universe = ents if all_ents is None else all_ents
    probs = []
    for e in ents:
        f = os.path.join(d, e["id"] + ".md")
        if not os.path.isfile(f):
            continue  # a missing task file is reported by the task-file check
        md = set(e.get("depends", []))
        tf = _file_depends(read_text(f))
        if md == tf:
            continue
        if md and not tf:
            probs.append(f"{e['id']}: {TASKS_FILE} depends on {_fmt(md)} but {e['id']}.md has no Depends line")
        elif tf and not md:
            probs.append(f"{e['id']}: {e['id']}.md depends on {_fmt(tf)} but {TASKS_FILE} has no depends")
        else:
            probs.append(f"{e['id']}: {TASKS_FILE} depends on {_fmt(md)} but {e['id']}.md depends on {_fmt(tf)}")
    for e in ents:
        probs += _closure_problems(d, e, universe, repo)
    return probs
