"""cs-plan check --fix: repairs the mechanical findings of a stage folder.

A test file that a `mentions` finding names is added to the task's Predicted paths. A task whose Predicted paths would
pass TASK_FILES_FAIL after the add is left unchanged (`split:`). Two tasks whose paths then conflict (plan_edges.task_conflict)
get a dependency (edit-task --depends: the later id depends on the earlier) unless a depends path already orders them.
No edge is ever removed: a `needless-edge:` finding is the planner's to resolve (plan_edges).
"""

import os
import re

from . import plan_files as pf
from .cli_plan_batch import add_depends, after_depends
from .configuration import TASK_FILE_RE, TASK_FILES_FAIL, project
from .plan_check_task import check_test_refs
from .plan_edges import task_conflict, test_commands
from .plan_finding_fmt import MENTIONS_RE
from .plan_phases import PlanError
from .plan_pins import pinning_tests, with_pins
from .plan_rows import entries_to_write
from .plan_rules_gates import predicted_weight, transitive_deps
from .plan_ui import declared_ui, mark_ui
from .stagedir import workspace_of
from .util import read_text, write_text

PREDICTED_LINE_RE = re.compile(r"^(Predicted paths:[ \t]*)(.*)$", re.MULTILINE)  # the first Predicted paths line of a task file


def _task_findings(d, tid, repo) -> list[str]:
    """-> the paths that Predicted paths of TID must list: each test file that a `mentions` finding names."""
    text = read_text(os.path.join(d, tid + ".md"))
    listed = set(pf.paths_in(text))
    added = [m[2] for msg in check_test_refs(d, tid, repo) if (m := MENTIONS_RE.match(msg)) and m[1] == tid and m[2] not in listed]
    return list(dict.fromkeys(added))


def _with_paths(text, paths) -> str:
    """-> TEXT with PATHS appended to its first Predicted paths line (a line that holds no path yet gets just them)."""
    return PREDICTED_LINE_RE.sub(lambda m: m[1] + ", ".join(filter(None, [m[2].strip(), *paths])), text, count=1)


def _shared_depends(d, grown) -> list[str]:
    """A task whose paths conflict with those of an earlier task, one of them GROWN by this fix, and has no depends path to it, gets a dependency on it (edit-task --depends). -> one line per new dependency, and per pair that cannot take one (a cycle)."""
    ents = sorted(entries_to_write(d), key=lambda x: int(x["id"][5:]))
    modes, test_cmd = {e["id"]: pf.task_path_modes(d, e["id"]) for e in ents}, test_commands(workspace_of(d))
    had_deps = any(pf.written_depends(x) for x in ents)
    notes = []
    for i, e in enumerate(ents):
        for earlier in ents[:i]:
            shared = task_conflict(modes[e["id"]], modes[earlier["id"]], test_cmd)
            if not shared or earlier["id"] in transitive_deps(ents, e["id"]) or grown.isdisjoint({e["id"], earlier["id"]}):
                continue
            try:
                add_depends(ents, e, e["id"], earlier["id"])
            except PlanError as exc:
                notes.append(f"note: {e['id']} not made dependent on {earlier['id']} (shared {shared[0]}): {exc}")
                continue
            pf.write_tasks(d, ents)
            after_depends(d, e, had_deps, False)
            had_deps = True
            notes.append(f"depends: {e['id']} now depends on {earlier['id']} (shared {shared[0]})")
    return notes


def _ui_flag(d) -> list[str]:
    """Give stage folder D the `ui` flag that its `UI: yes` tasks need (plan_ui.mark_ui). -> the report line, [] when nothing changed."""
    before, cfg = read_text(pf.tasks_path(d)), project(workspace_of(d))
    for tid in pf.task_file_ids(d):
        text = read_text(os.path.join(d, f"{tid}.md"))
        if declared_ui(text) == "yes":
            mark_ui(d, pf.paths_in(text), cfg, declared=True)
    return [f"flags: the stage now has the ui flag ({pf.TASKS_FILE})"] if read_text(pf.tasks_path(d)) != before else []


def fix_stage_report(d, repo) -> tuple[list[str], list[str]]:
    """-> (ids of the tasks of stage folder D whose Predicted paths grew, in file order; the report lines: `split:`, `depends:` and `note:`). REPO is the repo the tasks run in."""
    fixed, notes = [], []
    for name in sorted(os.listdir(d)):
        if not re.match(TASK_FILE_RE, name):
            continue
        tid = name[: -len(".md")]
        path = os.path.join(d, name)
        if (pinned := with_pins(old := read_text(path), tid, repo)) != old:
            write_text(path, pinned)
            notes.append(f"pins: {tid} now lists the tests that pin its data or setting files")
        paths = _task_findings(d, tid, repo)
        if not paths:
            continue
        grown = _with_paths(read_text(path), paths)
        weight = predicted_weight(grown, pinning_tests(grown, repo))
        if weight > TASK_FILES_FAIL:
            notes.append(
                f"split: {tid} would list {weight} predicted files (> {TASK_FILES_FAIL}) with {', '.join(paths)}: left unchanged, split the task by seam"
            )
            continue
        write_text(path, grown)
        fixed.append(tid)
    depends = _shared_depends(d, set(fixed)) if fixed else []
    notes += depends + _ui_flag(d)
    return fixed, notes


def fix_stage(d, repo) -> list[str]:
    """-> ids of the tasks of stage folder D whose Predicted paths grew, in file order. REPO is the repo the tasks run in."""
    return fix_stage_report(d, repo)[0]
