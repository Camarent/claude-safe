"""Depends check: the `Depends:` line of each task file must name the same ids as its TASKS.md entry."""

import os
import re

from .configuration import NEEDS_SEP, TASKS_FILE
from .plan_files import PATH_FILE, paths_in
from .plan_rules_gates import transitive_deps
from .task_text import done_block, field_block, lines
from .util import read_text

DEPENDS_LINE_RE = re.compile(r"^\s*depends\s*:\s*(.*)", re.I)
TASK_ID_RE = re.compile(r"task-\d+|ops-\d+", re.I)


def _used_paths(text):
    """-> repo paths a task file reads: the path of each `Needs:` line and the first word of its `Pattern:` line."""
    out = [v.partition(NEEDS_SEP)[0].strip().strip("`") for _, v in lines(text, "Needs")]
    for _, v in lines(text, "Pattern"):
        words = v.split()
        if words:
            out.append(words[0].strip("`"))
    return {p for p in out if p}


def _verified_paths(text):
    """-> repo paths a task file names in its `Test:` and `Done:` blocks, continuation lines included (path-shaped tokens, backticks not needed)."""
    return {p for v in field_block(text, "Test") + done_block(text) for p in re.findall(PATH_FILE, v)}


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
    """-> messages for each path task E reads that a task outside E's transitive depends closure predicts. UNIVERSE is every entry of the stage. A path only the Test or Done line names is a problem when it is missing on the base or E predicts it too (both edit), a path only the Goal names when it is missing on the base and E does not predict it; no such finding when the other task depends on E (a Depends line on it would cycle)."""
    f = os.path.join(d, e["id"] + ".md")
    if not os.path.isfile(f):
        return []
    text = read_text(f)
    used = _used_paths(text)
    verified = _verified_paths(text) - used
    own = set(paths_in(text))
    verified |= {p for p in _goal_paths(text) - used - own if not _on_base(repo, p)}  # a file on the base may be named for orientation only
    closure = transitive_deps(universe, e["id"])
    probs: list[str] = []
    for other in universe:
        of = os.path.join(d, other["id"] + ".md")
        if other["id"] == e["id"] or other["id"] in closure or not os.path.isfile(of):
            continue
        theirs = set(paths_in(read_text(of)))
        flagged = sorted(used & theirs)
        if e["id"] not in transitive_deps(universe, other["id"]):
            flagged += sorted(p for p in verified & theirs if p in own or not _on_base(repo, p))
        probs.extend(
            f"{e['id']}: reads {p}, which {other['id']} produces, but {other['id']} is not in {e['id']}'s depends closure: add it to Depends" for p in flagged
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
