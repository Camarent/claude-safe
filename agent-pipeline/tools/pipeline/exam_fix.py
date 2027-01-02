"""The fix task of a finding an examiner proved by script: a script writes it, no architect plans it.

A proved finding says all a plan would say: the entry, the fault in words, the files it is in, and a script that tells a fixed fault from one that is
there. So each gets one task whose Test line runs that script on the files of the job (`exam_rerun.py check`). What still needs an architect: a finding
without such a script, one about the task text (`kind: spec`, a design decision), and a round that holds findings of other audits too, as tasks of two
planners for the same files would collide."""

import os
import re
import shlex
import time
from collections.abc import Iterable, Sequence
from pathlib import Path

from . import gate_hide, gitx
from .configuration import DONE, EV_DISPATCH, GATE_TIMEOUT_S, SCRIPT, WORK_DIR, project, repo_dir, tool_cmd
from .configuration.entry_flow import EXAM_KIND_CODE, EXAM_RERUN_MARGIN_S, EXAM_SCRIPT_SHA_KEY, RERUN_NOT_RUN
from .configuration.event_causes import EVENT_ASKED_KEY, EVENT_FINDINGS_ONLY_KEY, FIRST_FIX_PLAN
from .configuration.exam_batches import PATCHES_DIR
from .configuration.exam_fixes import FIX_TASK_RUN, FIX_TASK_TEXT, FIX_TASK_TITLE, FIX_TASK_TRIED
from .exam_again import TOOL, looked
from .exam_pack import read_packs
from .exam_proof import Ground
from .exam_scripts import Shown, run_again, script_of, script_sha
from .feature_entries import entry_of_step
from .fix_cover import answered_by, round_texts
from .last_resort import dev_rungs, devs_of
from .open_findings import ref
from .plan_files import write_tasks
from .plan_rows import entries_to_write
from .steps_phase import step
from .task_text import task_ids
from .util import paths, read_jsonl, write_text

_NUMBER_RE = re.compile(r"-(\d+)$")  # the number of a task id; a task file may have a name without one


def _stage_dir(a) -> str:
    return os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage)


def _tied(path: str, root: str) -> bool:
    """-> True when the script PATH or a helper file of it names the checkout of the project ROOT by its path: in a job it would test the wrong files."""
    helpers = Path(os.path.splitext(path)[0])
    files = [Path(path), *(p for p in helpers.rglob("*") if p.is_file())]
    return any(os.path.abspath(root).encode() in p.read_bytes() for p in files)


def proved(a, row: dict) -> bool:
    """-> True when the finding ROW (open_findings) of an examiner is about the code and has the very script that proved it, which runs in any checkout."""
    finding = looked(a, row["audit"]).get(row["id"], {})
    if finding.get("kind") != EXAM_KIND_CODE or not finding.get(EXAM_SCRIPT_SHA_KEY):
        return False
    path, why = script_of(_stage_dir(a), entry_of_step(row["audit"]), row["id"])
    return not why and script_sha(path) == finding[EXAM_SCRIPT_SHA_KEY] and not _tied(path, a.dir)


def all_proved(a, rows: Sequence[dict]) -> bool:
    """-> True when there are ROWS and each is an examiner's proved finding: then a script plans the round."""
    return bool(rows) and all(entry_of_step(row["audit"]) and proved(a, row) for row in rows)


def plan_step(a, sid: str, asked: list[dict], why: str) -> dict:
    """-> the script step SID that writes one fix task per finding of ASKED. It is a fix-plan round like one of the architect: the same checks read it."""
    command = f"{tool_cmd(TOOL)} plan --dir {shlex.quote(os.path.abspath(a.dir))} --stage {shlex.quote(a.stage)} --step {sid}"
    return {**step(sid, SCRIPT, None, command, {DONE}, None, why), EVENT_ASKED_KEY: asked, EVENT_FINDINGS_ONLY_KEY: True}


def finding_files(stage_dir: str, entry: str, text: str, more: Iterable[str] = ()) -> list[str]:
    """-> the files of the finding TEXT of ENTRY, named from the workspace: those of the entry's pack and of MORE that the text names, else all of the pack."""
    pack = read_packs(stage_dir).get(entry, {}).get("files", [])
    named = [name for name in dict.fromkeys([*pack, *more]) if Ground(frozenset([name]), frozenset()).holds(text)]
    return named or list(pack)


def _check(a, look: str, finding: str) -> str:
    """-> the Test line of the fix task for FINDING of first look LOOK."""
    return f"{tool_cmd(TOOL)} check --dir {shlex.quote(os.path.abspath(a.dir))} --stage {shlex.quote(a.stage)} --finding {shlex.quote(finding)} {look}"


def _after(new: list[dict], entry: str, files: list[str]) -> list[str]:
    """-> the ids of the tasks NEW of this round that a task of ENTRY on FILES waits for: the last one of the same entry, and the last one per shared file."""
    near = [[t["id"] for t in new if t["entry"] == entry], *([t["id"] for t in new if name in t["files"]] for name in files)]
    return list(dict.fromkeys(ids[-1] for ids in near if ids))


def _tried(stage_dir: str, evs: list[dict], sid: str, row: dict) -> str:
    """-> the text on what the first fix round did about the finding ROW, for a task of a later round SID; "" for the first."""
    if sid == FIRST_FIX_PLAN:
        return ""
    runs = []
    for tid, text in round_texts(stage_dir, evs, FIRST_FIX_PLAN).items():
        devs = devs_of(evs, tid)
        if answered_by(text, [row]):
            patch = os.path.join(stage_dir, PATCHES_DIR, f"{tid}.patch")
            rungs = dev_rungs(evs, devs, {str(e.get("id")) for e in devs})
            runs += [FIX_TASK_RUN.format(task=tid, model=r.name, said=r.said, patch=patch) for r in rungs if r.ran]
    return FIX_TASK_TRIED.format(runs="\n".join(runs)) if runs else ""


def write_plan(a, sid: str) -> list[str]:
    """Write the fix tasks of the fix-plan round SID, one per finding its dispatch event asks for; one that a task of the round answers already gets no
    second one, so a run that was cut can run again. -> the ids of the new tasks."""
    stage_dir, evs = _stage_dir(a), read_jsonl(paths(a)[1])
    asked = next(e[EVENT_ASKED_KEY] for e in reversed(evs) if e.get("ev") == EV_DISPATCH and e.get("task") == sid)
    answered = set().union(*(answered_by(text, asked) for text in round_texts(stage_dir, evs, sid).values()))
    left = [row for row in asked if ref(row) not in answered]
    if not left:
        return []
    entries = entries_to_write(stage_dir)
    numbers = [_NUMBER_RE.search(tid) for tid in (*task_ids(stage_dir), *(e["id"] for e in entries))]
    number = max((int(found[1]) for found in numbers if found), default=0)
    new: list[dict] = []
    for n, row in enumerate(left, number + 1):
        entry, tid = entry_of_step(row["audit"]), f"task-{n}"
        text = " ".join(looked(a, row["audit"]).get(row["id"], row)["text"].split())
        files, title = finding_files(stage_dir, entry, text), FIX_TASK_TITLE.format(entry=entry, finding=row["id"])
        brief = FIX_TASK_TEXT.format(
            task=tid,
            title=title,
            entry=entry,
            ref=ref(row),
            paths=", ".join(files),
            text=text,
            check=_check(a, row["audit"], row["id"]),
            tried=_tried(stage_dir, evs, sid, row),
        )
        write_text(os.path.join(stage_dir, f"{tid}.md"), gate_hide.masked(brief))
        new.append({"id": tid, "title": title, "depends": _after(new, entry, files), "entry": entry, "files": files})
    write_tasks(stage_dir, [*entries, *new])
    return [t["id"] for t in new]


def _checkout(a, cwd: str) -> str:
    """-> the repo of the project in the checkout that holds CWD: a job worktree, or the main one."""
    top = gitx.try_text(cwd, "rev-parse", "--show-toplevel").strip() or cwd
    repo = os.path.abspath(repo_dir(top, project(a.dir)))
    return repo if os.path.isdir(repo) else top


def check(a, look: str, name: str, cwd: str) -> Shown:
    """Run the proof script of finding NAME of first look LOOK on the checkout that holds CWD. -> what it showed."""
    finding = looked(a, look).get(name)
    if finding is None:
        return Shown(RERUN_NOT_RUN, f"no report of {look} holds a finding {name}")
    until = time.monotonic() + GATE_TIMEOUT_S - EXAM_RERUN_MARGIN_S  # a Test line has that long
    return run_again(_stage_dir(a), entry_of_step(look), finding, a.dir, until, _checkout(a, cwd))
