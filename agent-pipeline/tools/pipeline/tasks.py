"""TASKS.md parsing: the task table / bullets with the Graph, and the `flags:` line."""

import os
import re
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Any

from .configuration import TASK_ROW_CELLS, TASKS_FILE
from .plan_phases import is_mid_phase
from .util import read_text

TASKS_HEADING = re.compile(r"##\s+Tasks\s*$")
SECTION_HEADING = re.compile(r"##\s+(.*)")
REVIEW_FIELD = re.compile(r"\s[-\u2013\u2014]\s*review\b")  # the field a planned task row carries
ROW_TYPE = re.compile(r" - type: (\w+)")  # the Type a TASKS.md row keeps after cleanup deletes the task file


def task_row(line):
    """-> the task dict of one TASKS.md line (table row or bullet), or None."""
    c = [x.strip() for x in line.strip().strip("|").split("|")]
    if len(c) >= TASK_ROW_CELLS and re.fullmatch(r"task-\d+", c[0]):
        return {
            "id": c[0],
            "owner_sonnet": False,
            "review_sonnet": False,
        }  # models are chosen by the driver (Haiku first); a plan cell saying sonnet is ignored
    m = re.match(
        r"\s*[-*]\s*(?:\[[ xX]\]\s*)?(ops-\d+)\b\s*manual:\s*(.*)", line, re.I
    )  # a manual step: a person does it, then `orch.py skip --step ops-N`; the box is optional (old files)
    if m:
        text = re.split(r"\s-\s*depends\s*:", m.group(2), maxsplit=1, flags=re.I)[0]  # the ` - depends: ...` tail is read by add_depends, not kept in the text
        return {"id": m.group(1), "manual": text.strip(), "owner_sonnet": False, "review_sonnet": False}
    b = re.match(r"\s*[-*]\s*(?:\[[ xX]\]\s*)?(task-\d+)\b(.*)", line)  # bullet form (architect.md), '-' or em-dash separators; the box is optional (old files)
    if not b:
        return None
    row = {
        "id": b.group(1),
        "owner_sonnet": False,
        "review_sonnet": False,
    }
    kind = ROW_TYPE.search(line)  # the Type the planner wrote into the row; kept when cleanup deletes the task file
    if kind:
        row["type"] = kind.group(1).lower()
    return row


def _graph_order(rows, tasks_md):
    """{task id: None} in Graph order; sets the `wave` field of each task the Graph names."""
    order: dict = {}
    for m in re.finditer(r"wave\s*(\d+):\s*([^|\n]+)", Path(tasks_md).read_text(encoding="utf-8")):
        for t in re.findall(r"(?:task|ops)-\d+", m.group(2).split("(")[0]):
            if t in rows and t not in order:
                rows[t]["wave"] = int(m.group(1))
                order[t] = None
    return order


def add_depends(row, line):
    """Adds the ids of a `Depends:` line to the row's depends, no duplicates."""
    dep = re.search(r"\bDepends\s*:\s*(.*)", line, re.I)
    if dep:
        row.setdefault("depends", [])
        row["depends"] += [t for t in re.findall(r"(?:task|ops)-\d+", dep.group(1)) if t not in row["depends"]]


def task_lines(text, sections=("Tasks",), preamble=False) -> list[str]:
    """-> the lines of TASKS.md TEXT under the `## ` headings named in SECTIONS, or every line when it has no `## Tasks` heading
    (the old table form). PREAMBLE also keeps the lines before the first heading (an old table kept by a rewrite). A note in
    another section that starts like a task line is not a task."""
    lines = text.splitlines()
    if not any(TASKS_HEADING.match(line) for line in lines):
        return lines
    out, inside = [], preamble
    for line in lines:
        if heading := SECTION_HEADING.match(line):
            inside = heading.group(1).strip() in sections
        elif inside:
            out.append(line)
    return out


def row_lines(text) -> list[str]:
    """-> the lines of TASKS.md TEXT that define tasks: the `## Tasks` and `## Graph` sections and, for old files that keep
    table rows there, the lines before the first heading."""
    return task_lines(text, ("Tasks", "Graph"), preamble=True)


def stray_problem(tasks_md) -> str | None:
    """-> a message when a `- task-N ... - review` row of an id no read section defines sits under another heading (it would
    be dropped without a word), else None."""
    text = read_text(tasks_md)
    known = {row["id"] for line in row_lines(text) if (row := task_row(line))}
    stray = sorted({row["id"] for line in text.splitlines() if REVIEW_FIELD.search(line) and (row := task_row(line)) and row["id"] not in known})
    return f"{', '.join(stray)}: task row outside the `## Tasks` section of {TASKS_FILE}; move it there" if stray else None


def duplicate_problem(tasks_md) -> str | None:
    """-> a message when one task id is defined on two lines of TASKS.md, else None."""
    text = read_text(tasks_md)
    if not any(TASKS_HEADING.match(line) for line in text.splitlines()):
        return None
    ids = [row["id"] for line in task_lines(text) if (row := task_row(line))]
    twice = sorted({i for i in ids if ids.count(i) > 1})
    return f"{', '.join(twice)}: defined more than once in {TASKS_FILE}" if twice else None


def parse_tasks(tasks_md) -> list[dict[str, Any]]:
    """-> ordered list of {id, owner_sonnet, review_sonnet} from the TASKS.md table (Graph order if a Graph line exists)."""
    if not os.path.exists(tasks_md):
        return []  # brief-only stage: the architect writes TASKS.md later
    rows, cur = {}, None
    for line in row_lines(Path(tasks_md).read_text(encoding="utf-8")):
        row = task_row(line)
        if row:
            rows[row["id"]] = cur = row
        if cur:  # on the task's own line or on a line after it, until the next task
            add_depends(cur, line)
    for t, row in rows.items():  # the task file next to TASKS.md may also say `Depends:`; its ids join the TASKS.md ones
        tf = os.path.join(os.path.dirname(tasks_md), t + ".md")
        if os.path.exists(tf):
            for line in read_text(tf).splitlines():
                add_depends(row, line)
    order = _graph_order(rows, tasks_md)
    top = max((rows[t]["wave"] for t in order), default=0)
    for t in rows:  # not in the Graph: each gets its own later number, after the planned ones (sequential, as before)
        if t not in order:
            top += 1
            rows[t]["wave"] = top
            order[t] = None
    return [rows[t] for t in order]


def depends_problem(tasks) -> str | None:
    """-> a message when the `Depends:` lines are unusable (unknown task, itself, or a cycle), else None.

    No Graph order is checked: a task waits for its ids.
    """
    by = {t["id"]: t for t in tasks}
    for t in tasks:
        for d in t.get("depends", []):
            if d == t["id"]:
                return f"{t['id']} depends on itself"
            if d not in by:
                return f"{t['id']} depends on {d}, which is not in {TASKS_FILE}"
    try:
        TopologicalSorter({tid: t.get("depends", []) for tid, t in by.items()}).prepare()
    except CycleError as err:
        return f"Depends cycle: {' -> '.join(err.args[1])}"
    return None


def parse_flags(tasks_md) -> dict[str, Any]:
    """`flags: ui docs no-merge no-test no-audit no-publish no-e2e` anywhere in TASKS.md. Default: merge, test, audit, release, e2e on; ui, docs off. `no-e2e` exempts a ui stage from the e2e task rule."""
    f: dict[str, Any] = {
        "ui": False,
        "docs": False,
        "index": True,
        "live": True,
        "push": True,
        "merge": True,
        "test": True,
        "audit": True,
        "retro": True,
        "clean": True,
        "release": True,
        "publish": True,
        "e2e": True,
        "effort": None,
    }
    txt = read_text(tasks_md)
    toks = [t for m in re.finditer(r"^\s*flags\s*:(.*)$", txt, re.I | re.M) for t in m.group(1).lower().split()]
    why = re.search(r"^\s*high-because\s*:\s*(\S.*)$", txt, re.I | re.M)
    if re.search(r"^\s*UI\s*:\s*yes\b", txt, re.I | re.M):
        toks.append("ui")  # `UI: yes` in the TASKS.md header or any task entry = same as flag ui (web-tester + ux audit)
    for tok in toks:
        if tok in ("ui", "docs", "index"):
            f[tok] = True
        elif tok == "audit-low":
            f["effort"] = "low"
        elif tok == "audit-high" and why:  # high only with a one-line reason (ORCHESTRATOR.md); without it the default stays
            f["effort"] = "high"
            f["why"] = why.group(1).strip()
        elif tok.startswith("no-") and tok[3:] in f:
            f[tok[3:]] = False
    if is_mid_phase(
        tasks_md
    ):  # a phase that is not the last of its plan only merges into the work branch: the master merge, push, publish, index, live check and cleanup run once, in the last phase
        f.update(push=False, index=False, live=False, clean=False, release=False)
    return f
