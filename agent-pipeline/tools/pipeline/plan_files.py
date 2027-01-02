"""Plan.md / TASKS.md / task-N.md formats written by plan.py (parsed by tasks.parse_tasks and brieflint) and the folder rules."""

import glob
import hashlib
import os
import re
from typing import Any

from .configuration import (
    EV_PLANNED,
    ORCH_LOG,
    STARTED_EVENTS,
    TASKS_FILE,
    WORK_DIR,
)
from .plan_checklist import (
    BULLET_PREFIX as BULLET_PREFIX,
)
from .plan_checklist import (
    CHECKLIST_HEAD as CHECKLIST_HEAD,
)
from .plan_checklist import (
    acceptance_items as acceptance_items,
)
from .plan_checklist import (
    checklist_items as checklist_items,
)
from .plan_checklist import (
    checklist_with as checklist_with,
)
from .plan_checklist import (
    none_line_reason as none_line_reason,
)
from .plan_checklist import (
    section_body as section_body,
)
from .plan_marks import (
    ANNOT_RE as ANNOT_RE,
)
from .plan_marks import (
    mark_item,
    split_mark,
)
from .plan_phases import (
    FINISH_RE as FINISH_RE,
)
from .plan_phases import (
    PHASE_HEAD as PHASE_HEAD,
)
from .plan_phases import (
    PlanError as PlanError,
)
from .plan_phases import (
    cell as cell,
)
from .plan_phases import (
    csv as csv,
)
from .plan_phases import (
    earlier_phase_tasks_mds as earlier_phase_tasks_mds,
)
from .plan_phases import (
    ensure_finish as ensure_finish,
)
from .plan_phases import (
    feature_dir as feature_dir,
)
from .plan_phases import (
    insert_before as insert_before,
)
from .plan_phases import (
    insert_phase as insert_phase,
)
from .plan_phases import (
    is_finish_dir as is_finish_dir,
)
from .plan_phases import (
    is_finish_phase as is_finish_phase,
)
from .plan_phases import (
    is_last_phase as is_last_phase,
)
from .plan_phases import (
    is_later_phase as is_later_phase,
)
from .plan_phases import (
    is_mid_phase as is_mid_phase,
)
from .plan_phases import (
    next_open_phase as next_open_phase,
)
from .plan_phases import (
    next_phase_no as next_phase_no,
)
from .plan_phases import (
    parse_phase_rows as parse_phase_rows,
)
from .plan_phases import (
    phase_ref as phase_ref,
)
from .plan_phases import (
    phases_ordered as phases_ordered,
)
from .plan_phases import (
    plan_path as plan_path,
)
from .plan_phases import (
    read_phases as read_phases,
)
from .plan_phases import (
    write_phases as write_phases,
)
from .plan_task_fields import (
    MODE_RE as MODE_RE,
)
from .plan_task_fields import (
    NO_CHANGE_VALUE as NO_CHANGE_VALUE,
)
from .plan_task_fields import (
    QRUN as QRUN,
)
from .plan_task_fields import (
    QRUN_HEAD as QRUN_HEAD,
)
from .plan_task_fields import (
    TASK_FIELDS as TASK_FIELDS,
)
from .plan_task_fields import (
    add_test_line as add_test_line,
)
from .plan_task_fields import (
    depends_line as depends_line,
)
from .plan_task_fields import (
    field_key as field_key,
)
from .plan_task_fields import (
    mode_line as mode_line,
)
from .plan_task_fields import (
    set_depends_line as set_depends_line,
)
from .plan_task_fields import (
    with_qrun as with_qrun,
)
from .shared_lists import is_shared_list, ordered_modes
from .stagedir import resolve_stage
from .task_text import task_ids
from .tasks import FORM_LINE, ROW_TYPE, form_problem
from .util import append_event, read_jsonl, read_text, work_path, write_text


def plan_digest(w) -> str:
    """-> a digest of the stage plan (TASKS.md) of stage dir W now: a fix-plan dispatch records it, so its report shows whether the round wrote a task."""
    return hashlib.sha256(read_text(os.path.join(w, TASKS_FILE)).encode()).hexdigest()


def task_digests(w) -> dict[str, str]:
    """-> {task id: digest} of the task files of stage dir W now."""
    return {tid: hashlib.sha256(read_text(os.path.join(w, f"{tid}.md")).encode()).hexdigest() for tid in task_ids(w)}


def stage_of(feature, phase) -> str:
    return f"{feature}/phases/{phase['dir']}"


def stage_dir(a) -> str:
    """`.work/S`, else `.work/*/phases/S` (S may also be `F/phases/NN-name`)."""
    return resolve_stage(a.dir, a.stage, strict=False, phases=True)


def overlap(p1, p2) -> tuple[str, str] | None:
    """-> first (a, b) pair of paths of two lists that are equal or nested, else None."""
    for a in p1:
        for b in p2:
            x, y = a.rstrip("/"), b.rstrip("/")
            if x == y or x.startswith(y + "/") or y.startswith(x + "/"):
                return a, b
    return None


# ---- Plan.md -------------------------------------------------------------


def init_plan(a) -> None:
    os.makedirs(os.path.join(feature_dir(a), "phases"), exist_ok=True)
    write_text(plan_path(a), f"# Plan: {a.feature}\n\n## Goal\n{a.goal.strip()}\n\n{CHECKLIST_HEAD}\n\n## Phases\n{PHASE_HEAD}")


PATH_DIRS = r"(?:[\w.-]+/)"  # the path-token pieces the plan and request scanners share: directory run, file name
PATH_NAME = r"[\w.-]+"
PATH_FILE = rf"{PATH_DIRS}*{PATH_NAME}\.\w{{1,6}}"  # optional directories, a name, an extension of 1-6 word characters


# ---- TASKS.md --------------------------------------------------------------


def started_tasks(d) -> set[str]:
    """-> ids of the tasks with a dispatch or skip event in the stage's orch.jsonl."""
    return {e["task"] for e in read_jsonl(os.path.join(d, ORCH_LOG)) if e.get("ev") in STARTED_EVENTS and e.get("task")}


def next_task_number(d) -> int:
    """-> the number after the highest one that a row or a task file of the stage has."""
    return 1 + max((int(i.rpartition("-")[2]) for i in [*(e["id"] for e in read_entries(d)), *task_file_ids(d)] if i.startswith("task-")), default=0)


def task_file_ids(d) -> list[str]:
    """-> `task-N` of every task-N.md in the stage folder."""
    return [f.removesuffix(".md") for f in os.listdir(d) if re.fullmatch(r"task-\d+\.md", f)]


def tasks_path(d) -> str:
    return os.path.join(d, TASKS_FILE)


# `review: wave W<N>` is the bullet of a plan written before `Graph: depends`: a finished phase keeps its tasks, the driver never runs one (tasks.form_problem)
BULLET = re.compile(
    r"^- (?:\[[ xX]\] )?(task-\d+) (.*?)(?: - owner: (\w+))? - review: (?:wave W\d+(?:, \w+)?|task)(?:"
    + ROW_TYPE.pattern
    + r")?(?: - depends: ([^\s,]+(?:\s*,\s*[^\s,]+)*))?\s*$"
)


def depth_of(rows: list[dict]) -> dict[str, int]:
    """-> {task id: depth} of the tasks ROWS (dicts with `id` and `depends`): 1 plus the largest depth of its depends; a task with no depends is depth 1.
    A depends on a task outside the rows is ignored. A cycle is left at the depth its known depends give, so check_stage flags it."""
    known = {r["id"] for r in rows}
    pending = {r["id"]: [x for x in r["depends"] if x in known] for r in rows}
    depths: dict[str, int] = {}
    while pending:
        ready = [t for t, ds in pending.items() if all(x in depths for x in ds)]
        if not ready:
            ready = list(pending)  # a cycle: take what the known depends give
        for t in ready:
            depths[t] = 1 + max((depths[x] for x in pending.pop(t) if x in depths), default=0)
    return depths


def read_entries(d) -> list[dict]:
    """-> ordered list of {id, title, owner, review, type, depends[], depends_written[]} from the TASKS.md bullets plan.py wrote.
    The depends are the ids of the bullet and of the task file's Depends line; `depends_written` is what `write_tasks` persists in the bullet."""
    from .tasks import add_task_file_depends  # local: tasks imports this module, so a top-level import is a cycle

    rows: list[dict[str, Any]] = []
    for line in read_text(tasks_path(d)).splitlines():
        m = BULLET.match(line)
        if m:
            row: dict[str, Any] = {"id": m[1], "title": m[2], "owner": m[3] or "", "review": "", "type": (m[4] or "").lower(), "depends": csv(m[5])}
            add_task_file_depends(row, d)
            row["depends_written"] = list(row["depends"])
            rows.append(row)
    return rows


def written_depends(e) -> list:
    """-> the depends ids the TASKS.md bullet of entry E carries (the explicit ones); entries built in memory fall back to `depends`."""
    return e.get("depends_written", e["depends"])


def bullet(e) -> str:
    kind = f" - type: {e['type']}" if e.get("type") else ""  # the row keeps the Type after cleanup deletes the task file
    deps = written_depends(e)
    dep = f" - depends: {','.join(deps)}" if deps else ""
    return f"- {e['id']} {e['title']} - review: task{kind}{dep}"


def _sections_after_graph(text):
    """-> the `## ...` sections that follow the Graph section of TASKS.md (for example `## Carried from earlier phases`), "" when none; `write_tasks`
    keeps them."""
    at = text.find("## Graph")
    if at < 0:
        return ""
    nxt = re.search(r"(?m)^## ", text[at + len("## Graph") :])
    return text[at + len("## Graph") + nxt.start() :].rstrip() + "\n" if nxt else ""


OPS_ROW = re.compile(r"^- (?:\[[ xX]\] )?ops-\d+ manual:.*$", re.M)


def ops_rows(text) -> list[str]:
    """-> the manual step rows (`- ops-N manual: ...`) of the Tasks section of TASKS.md TEXT, verbatim and in order. Task entries do not hold them."""
    at = text.find("## Tasks")
    if at < 0:
        return []
    body = text[at + len("## Tasks") :]
    nxt = re.search(r"(?m)^## ", body)
    return OPS_ROW.findall(body[: nxt.start()] if nxt else body)


def write_tasks(d, entries, new_ops=()) -> None:
    """Rewrite TASKS.md from ENTRIES. The Graph section stays empty (the depends are the graph).
    The head gets the `Graph: depends` line when it stood elsewhere or the file had no tasks yet; a file with tasks and without the line never gains it.
    The manual step rows of the file are kept after the task bullets, and NEW_OPS rows are added after them."""
    old = read_text(tasks_path(d))
    head = old.split("## Tasks")[0].rstrip()
    if not form_problem(tasks_path(d)) and not FORM_LINE.search(head):
        head = f"{head}\nGraph: depends".lstrip()
    head += "\n\n"
    body = "".join(bullet(e) + "\n" for e in sorted(entries, key=lambda e: int(e["id"][5:])))
    body += "".join(row + "\n" for row in [*ops_rows(old), *new_ops])
    tail = _sections_after_graph(old)
    write_text(tasks_path(d), head + "## Tasks\n" + body + "\n## Graph\n" + ("\n" + tail if tail else ""))
    for e in entries:  # each task file's Depends line follows its bullet
        _sync_depends_line(d, e)


def _sync_depends_line(d, e) -> None:
    """Keep the `Depends:` line of task-N.md equal to the TASKS.md bullet depends of entry E; the file is written only when the line changes."""
    f = os.path.join(d, e["id"] + ".md")
    if os.path.exists(f):
        txt = read_text(f)
        new = set_depends_line(txt, written_depends(e))
        if new != txt:
            write_text(f, new)


ARCHIVED_RE = re.compile(r"-\d{8}-\d{6}")  # what archive_stage_dir adds to the name, by the stamp plan_stage_finished.guard gives it


def archive_stage_dir(d, stamp) -> str:
    """Move the stage folder `d` to the sibling `<d>-<stamp>` and -> the new path. Used when a finished stage's name is reused with --archive."""
    dest = f"{d.rstrip(os.sep)}-{stamp}"
    os.rename(d, dest)
    return dest


def times_replanned(d) -> int:
    """-> how often `archive_stage_dir` moved a finished plan of the stage folder D aside. The new plan numbers its tasks from 1 again; one in the same folder
    gets new numbers, because `cs-plan task` refuses an id its log holds."""
    d = d.rstrip(os.sep)
    return sum(1 for folder in glob.glob(f"{glob.escape(d)}-*") if ARCHIVED_RE.fullmatch(folder[len(d) :]))


def init_stage(d, stage, goal, flags, pr_title="") -> None:
    """Write the empty plan of STAGE to its folder D. The log of an earlier plan that is still there gets the event that separates the two."""
    log = os.path.join(d, ORCH_LOG)
    if os.path.exists(log):
        append_event(log, {"ev": EV_PLANNED})
    title = f"pr-title: {pr_title.strip()}\n" if pr_title.strip() else ""
    write_text(tasks_path(d), f"# Stage: {stage}\nGoal: {goal.strip()}\n{title}flags: {flags.strip()}\nGraph: depends\n\n## Tasks\n\n## Graph\n")


PATH_ITEM_RE = re.compile(r"\s*(?:\"([^\"]*)\"|'([^']*)'|([^,]+))")  # a comma list where a quoted item may hold commas


LINE_EXTS = (".jsonl", ".ndjson", ".tsv", ".csv")  # line-based data files: git merges disjoint row edits cleanly


def path_modes(text) -> list[tuple[str, str]]:
    """The `Predicted paths:` list of a task file's text -> [(path, mode)], mode `rows`, `mass` or "" (whole file, the default). Backticks dropped."""
    m = re.search(r"(?im)^Predicted paths:[ \t]*(.*)$", text)
    if not m:
        return []
    out = []
    for a, b, c in PATH_ITEM_RE.findall(m[1]):
        path, mode = split_mark((a or b or c).strip().strip("` "))
        if path:
            out.append((path, mode))
    return out


def paths_in(text) -> list[str]:
    """The `Predicted paths:` list of a task file's text (backticks and `(rows)`/`(mass)` marks dropped), [] when absent."""
    return [p for p, _ in path_modes(text)]


NO_CHANGE_RE = re.compile(r"(?m)^No-change: " + NO_CHANGE_VALUE + r"[ \t]*$")


def no_change_allowed(text) -> bool:
    """True when the task header (the lines before the Done line) holds the exact line `No-change: allowed`.
    A DONE dev may then end with no commit. Words in the Done text do not count."""
    header = re.split(r"(?m)^Done: ", text, maxsplit=1)[0]
    return NO_CHANGE_RE.search(header) is not None


def may_end_without_commit(d, stage, tid) -> bool:
    """True when task TID of stage STAGE in repo D may end with no commit (no_change_allowed on its task file). The one rule for it: the empty-diff check,
    the ask after a rework without a commit and `retry --verify` read it here."""
    return no_change_allowed(read_text(work_path(os.path.join(d, WORK_DIR, stage), tid + ".md")))


def predicted_items(text) -> list[str]:
    """The `Predicted paths:` list of a task file's text as path items: each path keeps its `(rows)`/`(mass)` mark."""
    return [mark_item(p, m) for p, m in path_modes(text)]


def is_line_based(path) -> bool:
    return path.lower().endswith(LINE_EXTS)


def phase_overlap(p1, p2) -> tuple[str, str] | None:
    """`overlap` of two phase path lists, shared list files excepted unless marked `(mass)`."""
    return wave_conflict(*([split_mark(p) for p in paths] for paths in (p1, p2)))


def wave_conflict(m1, m2, is_free=lambda _path: False) -> tuple[str, str] | None:
    """-> first (a, b) overlapping path pair of two path_modes lists that may NOT run side by side, else None. Allowed: the same line-based file with
    `(rows)` on both sides, and shared list files (is_shared_list) and the files IS_FREE takes that neither side rewrites (`(mass)`). Two tasks are
    compared by plan_edges.task_conflict, which gives IS_FREE."""
    for a, ma in m1:
        for b, mb in m2:
            if "mass" not in (ma, mb) and all(is_shared_list(p) or is_free(p) for p in (a, b)):
                continue
            if overlap([a], [b]) and not (a.rstrip("/") == b.rstrip("/") and is_line_based(a) and ma == mb == "rows"):
                return a, b
    return None


AFFECTED_RE = re.compile(r"(?im)^Affected tests:[ \t]*(.*)$")


def task_affected_tests(text) -> str:
    """The `Affected tests:` line of a task file's text (tests that probably assert the old behavior), "" when absent."""
    m = AFFECTED_RE.search(text)
    v = m[1].strip() if m else ""
    return "" if v.lower().rstrip(".") == "none" else v


TASK_TYPES = ("code", "report", "webtest", "research")


def task_type(text) -> str:
    """The `Type:` (or `Kind:`) header of a task file's text, lowercased; `code` when absent. `report` = the deliverable is a file outside any repo (no
    diff); `webtest` = a browser check the web-tester agent runs (no dev, no worktree: the task's `Test:` validates its report on the stage branch
    checkout); `research` = a read-only investigation task."""
    m = re.search(r"(?im)^(?:Type|Kind):[ \t]*(\S*)", text)
    return m[1].lower() if m else "code"


def task_type_of(d, stage, tid) -> str:
    """The Type of task TID of stage STAGE in repo D: its task file's header while the file exists; else the `type` of its TASKS.md row (cleanup
    deletes the task file and keeps TASKS.md); `code` when neither says."""
    sd = os.path.join(d, WORK_DIR, stage)
    text = read_text(work_path(sd, tid + ".md"))
    if text:
        return task_type(text)
    row = next((r for r in read_entries(sd) if r["id"] == tid), None)
    return row["type"] if row and row["type"] else "code"


def task_inputs(text) -> list[str]:
    """The `Inputs:` header lines of a task file's text, comma separated: [] when absent."""
    return [x.strip("` ") for m in re.finditer(r"(?im)^Inputs:[ \t]*(.*)$", text) for x in m[1].split(",") if x.strip("` ")]


def task_outputs(text) -> list[str]:
    """The `Outputs:` header lines of a task file's text, comma separated: [] when absent."""
    return [x.strip("` ") for m in re.finditer(r"(?im)^Outputs:[ \t]*(.*)$", text) for x in m[1].split(",") if x.strip("` ")]


def task_paths(d, tid) -> list[str]:
    return paths_in(read_text(os.path.join(d, f"{tid}.md")))


def task_path_modes(d, tid) -> list[tuple[str, str]]:
    text = read_text(os.path.join(d, f"{tid}.md"))
    return ordered_modes(text, path_modes(text))


def set_mode_line(txt, path, line) -> str:
    """-> task-N.md text with the Mode line of PATH set to LINE: the lines of that path are replaced, else LINE follows the last Mode line (or the
    Predicted paths line)."""
    same_path = re.compile(r"(?m)^Mode:[ \t]*" + re.escape(path) + r"[ \t]+[0-7]{3,4}[ \t]*$")
    if same_path.search(txt):
        return same_path.sub(lambda m: line, txt)
    last = list(re.finditer(r"(?m)^Mode: .*$", txt))
    if last:
        return txt[: last[-1].end()] + "\n" + line + txt[last[-1].end() :]
    return re.sub(r"(?m)^(Predicted paths: .*)$", lambda m: m[1] + "\n" + line, txt, count=1)


def set_task_field(txt, tid, field, value) -> str:
    """-> task-N.md text with one field replaced (title also updates the Goal line; mode sets the Mode line of its path)."""
    if field == "title":
        txt = re.sub(r"(?m)^# " + tid + r": .*$", lambda m: f"# {tid}: {value}", txt, count=1)
        txt = re.sub(r"(?m)^Goal: .*$", lambda m: f"Goal: {value}", txt, count=1)
        return re.sub(r"(?m)^Goal: " + re.escape(value) + r"\n", "", txt, count=1)  # a Goal equal to the title is not written
    if field == "mode":
        return set_mode_line(txt, *mode_line(value))
    if field == "test":
        value = with_qrun(value)
    if field == "no_change" and value != NO_CHANGE_VALUE:
        raise PlanError(f"no_change {value!r} is refused: the only value is {NO_CHANGE_VALUE!r} (the header of a task whose Done allows no commit)")
    pre = TASK_FIELDS[field] or ""  # None only for "title", handled above
    if field == "affected" and not AFFECTED_RE.search(txt):  # no line yet: it goes right after the Predicted paths line
        return re.sub(r"(?m)^(Predicted paths: .*)$", lambda m: m[1] + "\n" + pre + value, txt, count=1)
    if field in ("inputs", "pinned", "also", "no_change") and not re.search(
        r"(?im)^" + re.escape(pre.strip()), txt
    ):  # no line yet: it goes right after the Predicted paths line
        return re.sub(r"(?m)^(Predicted paths: .*)$", lambda m: m[1] + "\n" + pre + value, txt, count=1)
    if field == "done":  # the Done value may span lines: the block ends at the turns line
        txt, found = re.subn(r"(?m)^Done: [^\n]*(?:\n(?!turns <= )[^\n]*)*(?=\nturns <= )", lambda m: pre + value, txt, count=1)
        if found:
            return txt
    pat = r"Predicted paths: " if field == "paths" else re.escape(pre)
    return re.sub(r"(?m)^" + pat + r".*$", lambda m: pre + value, txt, count=1)
