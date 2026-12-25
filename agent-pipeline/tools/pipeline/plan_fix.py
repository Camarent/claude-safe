"""cs-plan check --fix: repairs the mechanical findings of a stage folder.

A test file that a `mentions` finding names is added to the task's Predicted paths. A task whose Predicted paths would
pass TASK_FILES_FAIL after the add is left unchanged (`split:`). Two tasks of one wave that share a Predicted file get a
dependency (edit-task --depends: the later id depends on the earlier). Then `plan_rewave.rewave` moves the tasks that the
new paths allow earlier.
"""

import os
import re

from . import plan_files as pf
from . import task_text
from .cli_plan_batch import _add_depends, _after_depends
from .configuration import TASK_FILE_RE, TASK_FILES_FAIL
from .plan_check_task import check_test_refs
from .plan_finding_fmt import MENTIONS_RE
from .plan_phases import PlanError
from .plan_pins import pinning_tests
from .plan_rewave import rewave
from .plan_rules_gates import predicted_weight
from .util import read_text, write_text

PREDICTED_LINE_RE = re.compile(r"^(Predicted paths:[ \t]*)(.*)$", re.MULTILINE)  # the first Predicted paths line of a task file


def _task_findings(d, tid, repo) -> list[str]:
    """-> the paths that Predicted paths of TID must list: each test file that a `mentions` finding names."""
    text = read_text(os.path.join(d, tid + ".md"))
    listed = set(" ".join(task_text.field(text, "Predicted paths")).replace(",", " ").split())
    added = [m[2] for msg in check_test_refs(d, tid, repo) if (m := MENTIONS_RE.match(msg)) and m[1] == tid and m[2] not in listed]
    return list(dict.fromkeys(added))


def _with_paths(text, paths) -> str:
    """-> TEXT with PATHS appended to its first Predicted paths line (a line that holds no path yet gets just them)."""
    return PREDICTED_LINE_RE.sub(lambda m: m[1] + ", ".join(filter(None, [m[2].strip(), *paths])), text, count=1)


def _shared_depends(d, grown) -> list[str]:
    """A task of a wave that shares a Predicted file with an earlier task of that wave, one of them GROWN by this fix, gets a dependency on it (edit-task --depends). -> one line per new dependency, and per pair that cannot take one (a cycle)."""
    ents = sorted(pf.read_entries(d), key=lambda x: int(x["id"][5:]))
    files = {e["id"]: set(pf.paths_in(read_text(os.path.join(d, e["id"] + ".md")))) for e in ents}
    had_deps = any(x["depends"] for x in ents)
    notes = []
    for i, e in enumerate(ents):
        for earlier in ents[:i]:
            shared = sorted(files[e["id"]] & files[earlier["id"]])
            if not shared or earlier["wave"] != e["wave"] or earlier["id"] in e["depends"] or grown.isdisjoint({e["id"], earlier["id"]}):
                continue
            try:
                moved = _add_depends(d, ents, e, e["id"], earlier["id"])
            except PlanError as exc:
                notes.append(f"note: {e['id']} not made dependent on {earlier['id']} (shared {', '.join(shared)}): {exc}")
                continue
            pf.write_tasks(d, ents)
            _after_depends(d, ents, e, moved, had_deps, False)
            had_deps = True
            notes.append(f"depends: {e['id']} now depends on {earlier['id']} (shared {', '.join(shared)})")
    return notes


def fix_stage_report(d, repo) -> tuple[list[str], list[str]]:
    """-> (ids of the tasks of stage folder D whose Predicted paths grew, in file order; the report lines: `split:`, `depends:` and `note:`). Then rewave runs on D. REPO is the repo the tasks run in."""
    fixed, notes = [], []
    for name in sorted(os.listdir(d)):
        if not re.match(TASK_FILE_RE, name):
            continue
        tid = name[: -len(".md")]
        paths = _task_findings(d, tid, repo)
        if not paths:
            continue
        path = os.path.join(d, name)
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
    notes += depends
    if fixed or depends:
        rewave(d)
    return fixed, notes


def fix_stage(d, repo) -> list[str]:
    """-> ids of the tasks of stage folder D whose Predicted paths grew, in file order; then rewave runs on D. REPO is the repo the tasks run in."""
    return fix_stage_report(d, repo)[0]
