"""Plan.md phase rows and the NN-name phase folders: read, check, insert, renumber and write them (the folder rules the phase commands share)."""

import os
import re

from .configuration import (
    PHASES_DIR,
    PLAN_FILE,
    PLAN_FINISH_GOAL,
    PLAN_MAX_PHASES,
    PLAN_PHASE_NO_WIDTH,
    PLAN_PHASE_ROW_TASKS_COLS,
    TASKS_FILE,
    WORK_DIR,
)
from .util import read_text, write_text

PHASE_HEAD = "| phase | goal | done_when | depends | paths | status | tasks |\n|---|---|---|---|---|---|---|\n"
PHASE_ROW_COLS = (6, PLAN_PHASE_ROW_TASKS_COLS)  # 6 columns = a Plan.md written before the tasks estimate
CELL_PIPE_RE = re.compile(r"(\\*)\|")  # a pipe with the backslashes before it: an odd count escapes the pipe
QUOTED_SPAN_RE = re.compile(r'`[^`]*`|"[^"]*"')  # a code span or a quoted text of a hand-written row
PHASE_HEAD_CELL = "phase"  # the first cell of the header row of the phase table
ROW_PREVIEW = 80  # characters of a broken row shown in its message
PHASE_PREFIX = re.compile(r"^\d{2}-")  # the NN- a phase name may carry before the command adds its own


class PlanError(Exception):
    """Invalid plan input; the CLI prints it and exits 2."""


def feature_dir(a) -> str:
    return os.path.join(a.dir, WORK_DIR, a.feature)


def csv(s) -> list[str]:
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def cell(s) -> str:
    """-> the text S as one table cell: line breaks become spaces, each `|` is written `\\|` (a backslash before it is doubled), so split_row reads S back."""
    return CELL_PIPE_RE.sub(lambda m: m[1] * 2 + "\\|", " ".join(str(s).split("\n"))).strip()


def split_row(line) -> list[str]:
    """-> the cells of a table row, each as it was before `cell` escaped it: a `|` after an odd number of backslashes belongs to its cell."""
    cells, text, pos = [], "", 0
    for m in CELL_PIPE_RE.finditer(line):
        slashes = m[1]
        text += line[pos : m.start()] + "\\" * (len(slashes) // 2)
        pos = m.end()
        if len(slashes) % 2:
            text += "|"
        else:
            cells.append(text)
            text = ""
    cells.append(text + line[pos:])
    if cells and not cells[0].strip():
        cells = cells[1:]  # the pipe that opens the row
    if cells and not cells[-1].strip():
        cells = cells[:-1]  # the pipe that closes it
    return [c.strip() for c in cells]


def plan_path(a) -> str:
    return os.path.join(feature_dir(a), PLAN_FILE)


def read_phases(a) -> list[dict]:
    """-> list of {dir, goal, done_when, depends[], paths[], status, tasks} from the Plan.md table (tasks = the architect's estimate, 0 = unknown)."""
    return parse_phase_rows(read_text(plan_path(a)))


def _is_phase_dir(name):
    """`NN-name`: two digits, a dash, then a non-empty single-line rest."""
    return (
        len(name) > PLAN_PHASE_NO_WIDTH + 1
        and name[:PLAN_PHASE_NO_WIDTH].isdecimal()
        and name[PLAN_PHASE_NO_WIDTH] == "-"
        and "\n" not in name[PLAN_PHASE_NO_WIDTH + 1 :]
    )


def _phase_cells(line) -> list[str]:
    """-> the cells of the phase row LINE. When the plain cut gives no phase row, a `|` inside backticks or double quotes is read as text of its cell."""
    cells = split_row(line)
    if not cells or not _is_phase_dir(cells[0]) or not _row_problem(cells):
        return cells
    quoted = split_row(QUOTED_SPAN_RE.sub(lambda m: CELL_PIPE_RE.sub(lambda p: p[0] if len(p[1]) % 2 else p[1] + "\\|", m[0]), line))
    return cells if _row_problem(quoted) else quoted


def _row_problem(cells) -> str:
    """-> why CELLS (a row that starts with a phase folder name) are no phase row, "" when they are one."""
    if len(cells) not in PHASE_ROW_COLS:
        return f"{len(cells)} columns, needs {PLAN_PHASE_ROW_TASKS_COLS}"
    if len(cells) == PLAN_PHASE_ROW_TASKS_COLS and cells[-1].isalpha():  # a 6-column row cut once more by a `|` in a cell: the status sits in the tasks column
        return f"the tasks column holds `{cells[-1]}`, not a number"
    return ""


def parse_phase_rows(plan_md_text) -> list[dict]:
    out = []
    for line in plan_md_text.splitlines():
        c = _phase_cells(line)
        if c and _is_phase_dir(c[0]) and not _row_problem(c):
            est = int(c[6]) if len(c) == PLAN_PHASE_ROW_TASKS_COLS and c[6].isdigit() else 0
            out.append({"dir": c[0], "goal": c[1], "done_when": c[2], "depends": csv(c[3]), "paths": csv(c[4]), "status": c[5], "tasks": est})
    return out


def broken_phase_rows(plan_md_text) -> list[str]:
    """-> one text per phase row that parse_phase_rows cannot read: a row that starts with a phase folder name and has wrong columns,
    or a row of the phase table (the lines right under its header) whose first cell is no phase folder name."""
    out = []
    in_table = False
    for line in plan_md_text.splitlines():
        c = _phase_cells(line) if line.lstrip().startswith("|") else []
        if not c or c[0] == PHASE_HEAD_CELL:
            in_table = bool(c)
        elif not _is_phase_dir(c[0]):
            if in_table and c[0].strip("-: "):
                out.append(f"{PLAN_FILE}: the row `{line.strip()[:ROW_PREVIEW]}` is broken: its first cell `{c[0]}` is no `NN-name` phase folder")
        elif why := _row_problem(c):
            out.append(f"{PLAN_FILE}: the row of phase {c[0]} is broken: {why}; write a `|` inside a cell as `\\|` (cs-plan amend does it)")
    return out


def is_mid_phase(tasks_md) -> bool:
    """True when `tasks_md` sits in `.work/<feature>/phases/NN-name/` and that phase is not the last row of the feature's Plan.md. Decided from Plan.md at run time, so phases added after the stage was created still count."""
    folder = os.path.dirname(os.path.abspath(tasks_md))
    parent = os.path.dirname(folder)
    if os.path.basename(parent) != "phases":
        return False
    names = [p["dir"] for p in parse_phase_rows(read_text(os.path.join(os.path.dirname(parent), PLAN_FILE)))]
    return os.path.basename(folder) in names and names[-1] != os.path.basename(folder)


def is_last_phase(folder) -> bool:
    """True when `folder` is `.work/<feature>/phases/NN-name/` and that phase is the last row of the feature's Plan.md (the finish phase when there is one)."""
    parent = os.path.dirname(os.path.abspath(folder))
    if os.path.basename(parent) != PHASES_DIR:
        return False
    names = [p["dir"] for p in parse_phase_rows(read_text(os.path.join(os.path.dirname(parent), PLAN_FILE)))]
    return bool(names) and names[-1] == os.path.basename(os.path.abspath(folder))


FINISH_RE = re.compile(r"\d\d-finish")


def is_finish_dir(name) -> bool:
    """True for the closing phase of a feature (`NN-finish`): no tasks of its own; it runs tests, audits, master merge, push, index, cleanup and the feature retro."""
    return bool(FINISH_RE.fullmatch(name))


def is_finish_phase(tasks_md) -> bool:
    """True when `tasks_md` sits in a `.work/<feature>/phases/NN-finish/` folder."""
    folder = os.path.dirname(os.path.abspath(tasks_md))
    return os.path.basename(os.path.dirname(folder)) == "phases" and is_finish_dir(os.path.basename(folder))


def is_later_phase(tasks_md) -> bool:
    """True when `tasks_md` sits in `.work/<feature>/phases/NN-name/` and a Plan.md row comes before that phase (phase 2 and later, the finish phase too)."""
    folder = os.path.dirname(os.path.abspath(tasks_md))
    parent = os.path.dirname(folder)
    if os.path.basename(parent) != PHASES_DIR:
        return False
    names = [p["dir"] for p in parse_phase_rows(read_text(os.path.join(os.path.dirname(parent), PLAN_FILE)))]
    return os.path.basename(folder) in names and names.index(os.path.basename(folder)) > 0


def earlier_phase_tasks_mds(finish_tasks_md) -> list[str]:
    """TASKS.md paths of the phases before the finish phase, in Plan.md order (the audits look at their tasks)."""
    folder = os.path.dirname(os.path.abspath(finish_tasks_md))
    phases_dir = os.path.dirname(folder)
    names = [p["dir"] for p in parse_phase_rows(read_text(os.path.join(os.path.dirname(phases_dir), PLAN_FILE)))]
    out = [os.path.join(phases_dir, n, TASKS_FILE) for n in names if not is_finish_dir(n)]
    return [t for t in out if os.path.exists(t)]


def next_phase_no(phases) -> int:
    """Number of the phase after the last one. 99 is the last: `100-` breaks the NN- folder names."""
    n = int(phases[-1]["dir"][:2]) + 1
    if n > PLAN_MAX_PHASES:
        raise ValueError(f"{PLAN_FILE} has phase {phases[-1]['dir']}: no NN- number left for the finish phase (phases end at 99)")
    return n


def ensure_finish(a) -> bool:
    """Append the `NN-finish` row to Plan.md when the feature has task phases and none yet. -> True when it added the row."""
    phases = read_phases(a)
    if not phases or any(is_finish_dir(p["dir"]) for p in phases):
        return False
    n = next_phase_no(phases)
    phases.append(
        {
            "dir": f"{n:02d}-finish",
            "goal": PLAN_FINISH_GOAL,
            "done_when": "true",
            "depends": [phases[-1]["dir"]],
            "paths": [],
            "status": "todo",
            "tasks": 0,
        }
    )
    write_phases(a, phases)
    return True


def _refuse_started(root, later):
    for p in later:
        folder = os.path.join(root, p["dir"])
        if p["status"] != "todo" or (os.path.isdir(folder) and os.listdir(folder)):
            raise PlanError(f"cannot insert before {p['dir']}: it has started (status {p['status']} or files in its folder)")


def _place(a, phases, new, pos, num):
    """Put `new` at index `pos` with number `num` (its `dir` is set here) and renumber phases[pos:]: rows, folders, depends. A closing `NN-finish` phase also depends on `new`. Refuses when one of them has started (not `todo`, or files in its folder). -> the new list."""
    root = os.path.join(feature_dir(a), "phases")
    later = phases[pos:]
    _refuse_started(root, later)
    new["dir"] = f"{num:02d}-{new['dir']}"
    ren = {p["dir"]: f"{num + 1 + i:02d}-{p['dir'][3:]}" for i, p in enumerate(later)}
    for p in reversed(later):  # highest number first: no target name is taken yet
        if os.path.isdir(os.path.join(root, p["dir"])):
            os.rename(os.path.join(root, p["dir"]), os.path.join(root, ren[p["dir"]]))
    for p in phases:
        p["depends"] = [ren.get(d, d) for d in p["depends"]]
    for p in later:
        p["dir"] = ren.get(p["dir"], p["dir"])
        if is_finish_dir(p["dir"]) and new["dir"] not in p["depends"]:
            p["depends"] = [*p["depends"], new["dir"]]
    return [*phases[:pos], new, *later]


def insert_phase(a, phases, new, after) -> list[dict]:
    """Put `new` after phase `after` and renumber the later phases (see `_place`). -> the new list."""
    pos = next((i for i, p in enumerate(phases) if after in (p["dir"], p["dir"][3:])), None)
    if pos is None:
        raise PlanError(f"--after: unknown phase {after}")
    return _place(a, phases, new, pos + 1, int(phases[pos]["dir"][:2]) + 1)


def insert_before(a, phases, new, before) -> list[dict]:
    """Put `new` ahead of phase `before` and renumber it and the later phases (see `_place`): `new` takes the number after the phase before it (00 when first) and `before` gets the new phase in its depends. -> the new list."""
    pos = next((i for i, p in enumerate(phases) if before in (p["dir"], p["dir"][3:])), None)
    if pos is None:
        raise PlanError(f"--before: unknown phase {before}")
    out = _place(a, phases, new, pos, int(phases[pos - 1]["dir"][:2]) + 1 if pos else 0)
    out[pos + 1]["depends"] = [*out[pos + 1]["depends"], new["dir"]]  # `before` waits for the new phase
    return out


def write_phases(a, phases) -> None:
    """Write the phase table of Plan.md from PHASES. PlanError when a row of the present table is broken:
    read_phases left it out, so the write would drop it."""
    old = read_text(plan_path(a))
    if broken := broken_phase_rows(old):
        raise PlanError("; ".join(broken))
    txt = old.split("## Phases")[0]
    rows = "".join(
        "| "
        + " | ".join([p["dir"], cell(p["goal"]), cell(p["done_when"]), ",".join(p["depends"]), cell(",".join(p["paths"])), p["status"], str(p.get("tasks", 0))])
        + " |\n"
        for p in phases
    )
    write_text(plan_path(a), txt + "## Phases\n" + PHASE_HEAD + rows)


def phase_ref(phases, name) -> dict | None:
    """-> phase whose folder is `name` or `NN-name`'s suffix is `name`, else None."""
    return next((p for p in phases if name in (p["dir"], p["dir"][3:])), None)


def _depends_reach(phases, src, dst):
    """True when phase SRC reaches phase DST by following depends (transitively)."""
    target = phase_ref(phases, dst)
    seen, todo = set(), [src]
    while todo:
        p = phase_ref(phases, todo.pop())
        if p is None or p["dir"] in seen:
            continue
        if p is target:
            return True
        seen.add(p["dir"])
        todo.extend(p["depends"])
    return False


def phases_ordered(phases, x_dir, y_dir) -> bool:
    """-> True when one phase reaches the other through depends (transitively; names match like phase_ref), so their paths never run at once."""
    return _depends_reach(phases, x_dir, y_dir) or _depends_reach(phases, y_dir, x_dir)


def next_open_phase(phases) -> dict | None:
    """The first phase that is not done and whose dependencies are all done, else None."""
    return next((p for p in phases if p["status"] != "done" and all((phase_ref(phases, d) or {}).get("status") == "done" for d in p["depends"])), None)
