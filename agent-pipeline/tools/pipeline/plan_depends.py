"""Depends check: the `Depends:` line of each task file must name the same ids as its TASKS.md entry."""

import os
import re

from .configuration import NEEDS_SEP
from .plan_files import paths_in
from .plan_rules_gates import transitive_deps
from .task_text import lines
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


def _closure_problems(d, e, universe) -> list[str]:
    """-> messages for each path task E reads that a task outside E's transitive depends closure predicts. UNIVERSE is every entry of the stage."""
    f = os.path.join(d, e["id"] + ".md")
    if not os.path.isfile(f):
        return []
    used = _used_paths(read_text(f))
    closure = transitive_deps(universe, e["id"])
    probs: list[str] = []
    for other in universe:
        of = os.path.join(d, other["id"] + ".md")
        if other["id"] == e["id"] or other["id"] in closure or not os.path.isfile(of):
            continue
        probs.extend(
            f"{e['id']}: reads {p}, which {other['id']} produces, but {other['id']} is not in {e['id']}'s depends closure: add it to Depends"
            for p in sorted(used & set(paths_in(read_text(of))))
        )
    return probs


def depends_line_problems(d, ents, all_ents=None) -> list[str]:
    """-> messages for entries whose task file `Depends:` ids differ from their TASKS.md depends (both sides compared as sets), and for a path an entry reads that a task outside its depends closure produces. ALL_ENTS (default ENTS) is the whole stage: the closure walk needs every dependency."""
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
            probs.append(f"{e['id']}: TASKS.md depends on {_fmt(md)} but {e['id']}.md has no Depends line")
        elif tf and not md:
            probs.append(f"{e['id']}: {e['id']}.md depends on {_fmt(tf)} but TASKS.md has no depends")
        else:
            probs.append(f"{e['id']}: TASKS.md depends on {_fmt(md)} but {e['id']}.md depends on {_fmt(tf)}")
    for e in ents:
        probs += _closure_problems(d, e, universe)
    return probs
