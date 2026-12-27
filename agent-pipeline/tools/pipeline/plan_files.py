"""Plan.md / TASKS.md / task-N.md formats written by plan.py (parsed by tasks.parse_tasks and brieflint) and the folder rules."""

import hashlib
import os
import re
from typing import Any

from .configuration import (
    ACCEPTANCE_CMD_TAG,
    ACCEPTANCE_EYES_TAG,
    ACCEPTANCE_NONE_TAG,
    ORCH_LOG,
    PINNED_TESTS_FIELD,
    QRUN_PATTERN,
    STARTED_EVENTS,
    TASKS_FILE,
    WORK_DIR,
    is_ui_path,
    tool_cmd,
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
from .stagedir import resolve_stage
from .util import read_jsonl, read_text, work_path, write_text


def plan_digest(w) -> str:
    """-> a digest of the stage plan (TASKS.md) of stage dir W now: a fix-plan dispatch records it, so its report shows whether the round wrote a task."""
    return hashlib.sha256(read_text(os.path.join(w, TASKS_FILE)).encode()).hexdigest()


QRUN = f"{tool_cmd('qrun.py')} -- "
QRUN_HEAD = re.compile(rf"\s*{QRUN_PATTERN}(?:\s|$)")  # a command that already starts with qrun, in the path form or as the cs- wrapper
CHECKLIST_HEAD = "## Acceptance checklist"  # `plan-init` writes it empty; `check` fails until it holds `- cmd:` / `- eyes:` lines
SECTION_PREFIX = "## "  # the start of any level-2 heading
BULLET_PREFIX = "- "  # the start of a checklist line


def section_body(text, is_head, stop_prefix) -> str | None:
    """The text after the first line `is_head` accepts (that line must end with a newline), up to the next line that starts with `stop_prefix`; None
    when there is no such heading."""
    lines = text.split("\n")
    for i, line in enumerate(lines[:-1]):
        if is_head(line):
            body = []
            for nxt in lines[i + 1 :]:
                if nxt.startswith(stop_prefix):
                    break
                body.append(nxt)
            return "\n".join(body)
    return None


def checklist_items(plan_md_text) -> list[str]:
    """Bullet lines under `## Acceptance checklist` (up to the next `## `); [] when the section is missing or empty."""
    body = section_body(plan_md_text, lambda ln: ln.rstrip(" \t") == CHECKLIST_HEAD, "## ")
    return [ln for ln in (body or "").splitlines() if re.match(r"\s*[-*] \S", ln)]


def checklist_with(plan_md_text, lines) -> str:
    """plan_md_text with the body of `## Acceptance checklist` replaced by LINES, then one blank line before the next `## ` heading; a plan without the
    section gets it appended. Same input gives the same text."""
    all_lines = plan_md_text.split("\n")
    body = [*lines, ""]
    for i, ln in enumerate(all_lines):
        if ln.rstrip(" \t") == CHECKLIST_HEAD:
            end = next((k for k in range(i + 1, len(all_lines)) if all_lines[k].startswith(SECTION_PREFIX)), len(all_lines))
            return "\n".join([*all_lines[:i], CHECKLIST_HEAD, *body, *all_lines[end:]])
    base = plan_md_text.rstrip("\n")
    return (base + "\n\n" if base else "") + "\n".join([CHECKLIST_HEAD, *body])


_EXPECTED_RE = re.compile(r"\s+\([^()]*\)\s*$")  # trailing `(expected result)` of a cmd line


def acceptance_items(plan_md_text) -> list[tuple[str, str]]:
    """-> [(tag, text)] of the checklist lines, tag = `cmd:`, `eyes:` or "" for a line with neither. A cmd text loses surrounding backticks and a
    trailing `(expected result)`."""
    out = []
    for ln in checklist_items(plan_md_text):
        body = re.sub(r"^\s*[-*] ", "", ln).strip()
        tag = next((t for t in (ACCEPTANCE_CMD_TAG, ACCEPTANCE_EYES_TAG) if body.startswith(t)), "")
        text = body[len(tag) :].strip()
        if tag == ACCEPTANCE_CMD_TAG:
            text = (_EXPECTED_RE.sub("", text) or text).strip("` ")
        out.append((tag, text if tag else body))
    return out


def none_line_reason(line) -> str | None:
    """The reason of a `- none: <reason>` checklist line (stripped, "" when blank); None when LINE is not a none line."""
    body = re.sub(r"^\s*[-*] ", "", line).strip()
    if not body.startswith(ACCEPTANCE_NONE_TAG):
        return None
    return body[len(ACCEPTANCE_NONE_TAG) :].strip()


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


def tasks_path(d) -> str:
    return os.path.join(d, TASKS_FILE)


ROW_TYPE = re.compile(r" - type: (\w+)")  # the Type a TASKS.md row keeps after cleanup deletes the task file
# the review marker is `wave W<N>[, kind]` in the old form and `task` in the new form (`Graph: depends`), which carries no wave
BULLET = re.compile(
    r"^- (?:\[[ xX]\] )?(task-\d+) (.*?)(?: - owner: (\w+))? - review: (?:wave W(\d+)(?:, (\w+))?|task)(?:" + ROW_TYPE.pattern + r")?(?: - depends: (\S+))?\s*$"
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
    """-> ordered list of {id, title, owner, review, type, depends[], depends_written[]} (and `wave` when the bullet
    has a wave token) from the TASKS.md bullets plan.py wrote.
    The depends are the explicit ids; in the old form they are graph_legacy.effective_depends instead. `depends_written` is what the bullet carries:
    the explicit ids, which `write_tasks` persists; the old-form derived depends stay in memory only. No wave is derived: order is the depends."""
    from .graph_legacy import effective_depends, is_new_form  # local: tasks imports this module, so a top-level import is a cycle
    from .tasks import parse_tasks

    text = read_text(tasks_path(d))
    rows: list[dict[str, Any]] = []
    for line in text.splitlines():
        m = BULLET.match(line)
        if m:
            row: dict[str, Any] = {
                "id": m[1],
                "title": m[2],
                "owner": m[3] or "",
                "review": m[5] or "",
                "type": (m[6] or "").lower(),
                "depends": csv(m[7]),
                "depends_written": csv(m[7]),
            }
            if m[4]:
                row["wave"] = int(m[4])  # the old form's written wave token; a task of a new-form stage or added since has none
            rows.append(row)
    if not is_new_form(text):
        legacy = effective_depends(parse_tasks(tasks_path(d)))
        for r in rows:
            r["depends"] = list(legacy.get(r["id"], ()))
    return rows


def written_depends(e) -> list:
    """-> the depends ids the TASKS.md bullet of entry E carries (the explicit ones); entries built in memory fall back to `depends`."""
    return e.get("depends_written", e["depends"])


def bullet(e, new_form=False) -> str:
    kind = f" - type: {e['type']}" if e.get("type") else ""  # the row keeps the Type after cleanup deletes the task file
    deps = written_depends(e)
    dep = f" - depends: {','.join(deps)}" if deps else ""
    review = f"wave W{e['wave']}" if "wave" in e and not new_form else "task"  # an old-form bullet keeps its wave token; any other task has none
    return f"- {e['id']} {e['title']} - review: {review}{kind}{dep}"


def _graph_text(text) -> str:
    """-> the lines of the `## Graph` section of TASKS.md TEXT as written ("" when there is none), without the next `## ` section."""
    at = text.find("## Graph")
    if at < 0:
        return ""
    body = text[at + len("## Graph") :]
    nxt = re.search(r"(?m)^## ", body)
    return body[: nxt.start()] if nxt else body


def _sections_after_graph(text):
    """-> the `## ...` sections that follow the Graph section of TASKS.md (for example `## Carried from earlier phases`), "" when none; `write_tasks`
    keeps them."""
    at = text.find("## Graph")
    if at < 0:
        return ""
    nxt = re.search(r"(?m)^## ", text[at + len("## Graph") :])
    return text[at + len("## Graph") + nxt.start() :].rstrip() + "\n" if nxt else ""


def _adds_first_depends(old, entries) -> bool:
    """True when the old-form TASKS.md text has no explicit `- depends:` and an entry now has one."""
    on_disk = any(m and m[7] for m in (BULLET.match(line) for line in old.splitlines()))
    return not on_disk and any(written_depends(e) for e in entries)


def write_tasks(d, entries) -> None:
    """Rewrite TASKS.md from ENTRIES. An old-form stage keeps its Graph text and wave tokens and never gains the `Graph: depends` line; a new-form
    Graph section stays empty (the depends are the graph). The first explicit depends on an old-form plan turns the waves of every task into depends first."""
    from .graph_legacy import is_new_form  # local: see read_entries

    old = read_text(tasks_path(d))
    new = is_new_form(old)
    if not new and _adds_first_depends(old, entries):
        for e in entries:  # the wave-derived depends of the old form, so the engine order of the other tasks does not change
            if "wave" in e:
                e["depends_written"] = list(e["depends"])
    head = old.split("## Tasks")[0].rstrip() + "\n\n"
    body = "".join(bullet(e, new) + "\n" for e in sorted(entries, key=lambda e: int(e["id"][5:])))
    tail = _sections_after_graph(old)
    graph_body = "" if new else _graph_text(old).strip("\n")
    graph = "\n## Graph\n" + (graph_body + "\n" if graph_body else "")
    write_text(tasks_path(d), head + "## Tasks\n" + body + graph + ("\n" + tail if tail else ""))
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


FLAGS_LINE_RE = re.compile(r"^([ \t]*flags[ \t]*:.*)$", re.I | re.M)  # same line parse_flags reads
UI_TOKEN_RE = re.compile(r"(?<![\w-])ui(?![\w-])", re.I)  # a standalone `ui` token; `no-ui` is not one
NO_UI_RE = re.compile(r"(?<![\w-])no-ui(?![\w-])", re.I)  # the owner's opt-out: a `no-ui` token on any flags line
UI_YES_RE = re.compile(r"^[ \t]*UI[ \t]*:[ \t]*yes\b", re.I | re.M)  # `UI: yes` is the other spelling of the ui flag
UI_NO_RE = re.compile(r"^[ \t]*UI[ \t]*:[ \t]*no\b", re.I | re.M)  # `UI: no` opts a task out of the ui flag
TITLE_UI_YES_RE = re.compile(
    r"\b" + UI_YES_RE.pattern.removeprefix(r"^[ \t]*"), re.I
)  # UI_YES_RE without its line anchor, with a leading word boundary: a title may hold the token mid-text, but not inside a word like GUI


def declared_ui(text) -> str | None:
    """-> 'yes' or 'no' for the task file `UI:` line in text, None when it has none."""
    if UI_YES_RE.search(text):
        return "yes"
    if UI_NO_RE.search(text):
        return "no"
    return None


def title_says_ui(title) -> bool:
    """True when a task title carries the `UI: yes` token anywhere in it."""
    return TITLE_UI_YES_RE.search(title) is not None


def mark_ui(d, paths, cfg) -> None:
    """Set the `ui` flag and a `UI: yes` line in the TASKS.md head when a path matches a ui_paths glob of cfg. Idempotent. A `no-ui` token leaves the
    head as it is."""
    if not any(is_ui_path(p, cfg) for p in paths):
        return
    head, sep, tail = read_text(tasks_path(d)).partition("## Tasks")
    if any(NO_UI_RE.search(f.group(1)) for f in FLAGS_LINE_RE.finditer(head)):
        return
    m = FLAGS_LINE_RE.search(head)
    if m is None:
        head = f"flags: ui\n{head}"
    elif not UI_TOKEN_RE.search(m.group(1)):
        head = head[: m.end()] + " ui" + head[m.end() :]
    if not UI_YES_RE.search(head):
        head = head.rstrip() + "\nUI: yes\n\n"
    write_text(tasks_path(d), head + sep + tail)


def archive_stage_dir(d, stamp) -> str:
    """Move the stage folder `d` to the sibling `<d>-<stamp>` and -> the new path. Used when a finished stage's name is reused with --archive."""
    dest = f"{d.rstrip(os.sep)}-{stamp}"
    os.rename(d, dest)
    return dest


def init_stage(d, stage, goal, flags, pr_title="") -> None:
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


def predicted_items(text) -> list[str]:
    """The `Predicted paths:` list of a task file's text as path items: each path keeps its `(rows)`/`(mass)` mark."""
    return [mark_item(p, m) for p, m in path_modes(text)]


def is_line_based(path) -> bool:
    return path.lower().endswith(LINE_EXTS)


def wave_conflict(m1, m2) -> tuple[str, str] | None:
    """-> first (a, b) overlapping path pair of two path_modes lists that may NOT share a wave, else None. Allowed: the same line-based file with
    `(rows)` on both sides."""
    for a, ma in m1:
        for b, mb in m2:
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
    return path_modes(read_text(os.path.join(d, f"{tid}.md")))


TASK_FIELDS = {
    "title": None,
    "paths": "Predicted paths: ",
    "also": "Also: ",
    "pattern": "Pattern: ",
    "test": "Test: ",
    "done": "Done: ",
    "turns": "turns <= ",
    "affected": "Affected tests: ",
    "inputs": "Inputs: ",
    "mode": "Mode: ",
    "pinned": f"{PINNED_TESTS_FIELD}: ",
}
MODE_RE = re.compile(r"^Mode:[ \t]*(\S+)[ \t]+([0-7]{3,4})[ \t]*$", re.M)  # one `Mode: <repo-path> <octal>` line; preflight.mode_lines reads it back


def with_qrun(cmd) -> str:
    """-> CMD run through qrun once: unchanged when it already starts with `python3 -I .../qrun.py` or the `cs-qrun` wrapper."""
    return cmd if QRUN_HEAD.match(cmd) else QRUN + cmd


def mode_line(value) -> tuple[str, str]:
    """VALUE `<repo-path> <octal>` -> (repo-path, the `Mode: ` line); a PlanError when VALUE is not one path and one octal mode."""
    line = f"Mode: {value}"
    found = MODE_RE.fullmatch(line)
    if found is None:
        raise PlanError(f"mode {value!r} is not `<repo-path> <octal mode>` (for example `tools/run.sh 755`)")
    return found[1], line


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
    pre = TASK_FIELDS[field] or ""  # None only for "title", handled above
    if field == "affected" and not AFFECTED_RE.search(txt):  # no line yet: it goes right after the Predicted paths line
        return re.sub(r"(?m)^(Predicted paths: .*)$", lambda m: m[1] + "\n" + pre + value, txt, count=1)
    if field in ("inputs", "pinned", "also") and not re.search(
        r"(?im)^" + re.escape(pre.strip()), txt
    ):  # no line yet: it goes right after the Predicted paths line
        return re.sub(r"(?m)^(Predicted paths: .*)$", lambda m: m[1] + "\n" + pre + value, txt, count=1)
    if field == "done":  # the Done value may span lines: the block ends at the turns line
        txt, found = re.subn(r"(?m)^Done: [^\n]*(?:\n(?!turns <= )[^\n]*)*(?=\nturns <= )", lambda m: pre + value, txt, count=1)
        if found:
            return txt
    pat = r"Predicted paths: " if field == "paths" else re.escape(pre)
    return re.sub(r"(?m)^" + pat + r".*$", lambda m: pre + value, txt, count=1)


def add_test_line(txt, value) -> str:
    """-> task-N.md text with one more `Test: ` line after the last existing one (a task may run several test commands); a PlanError when it has no
    Test line to follow."""
    found = list(re.finditer(r"(?m)^Test: .*$", txt))
    if not found:
        raise PlanError("cs-plan edit-task: a second --field test value needs a Test line in the task to follow")
    end = found[-1].end()
    return txt[:end] + "\nTest: " + with_qrun(value) + txt[end:]


def depends_line(deps) -> str:
    """-> the `Depends:` line of a task file (task ids, comma and space), or '' when the task has no dependency."""
    return f"Depends: {', '.join(deps)}\n" if deps else ""


def set_depends_line(txt, deps) -> str:
    """-> task-N.md text whose `Depends:` line equals DEPS: the old line goes, the new one follows the `Wave:` line
    when the file has one, else the `UI:` line."""
    head, *rest = re.split(r"(?m)^(?=## ADDENDUM)", txt, maxsplit=1)  # a retry addendum is the lead's note, never edited here
    head = re.sub(r"(?m)^Depends: .*\n", "", head, count=1)
    if re.search(r"(?m)^Wave: W\d+\n", head):
        head = re.sub(r"(?m)^Wave: W\d+\n", lambda m: m[0] + depends_line(deps), head, count=1)
    else:  # a task with no wave (the depends-only form, or an old-form task added since): its line follows UI
        head = re.sub(r"(?m)^UI: [^\n]*\n", lambda m: m[0] + depends_line(deps), head, count=1)
    return head + "".join(rest)
