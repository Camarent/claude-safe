"""The allowance of a rework brief to fix a red outside the Predicted paths, and its check by script. A red opens it only when it was reproduced on the stage
branch, and only for the files that the output of that run names. The newest red brief of the task alone decides; testrun.py and taskgates.py run the check
before anything else, so the reviewer sees no such file that no proof covers."""

import glob
import os

from . import red_record, worktree_marks
from .configuration import EV_DISPATCH, EV_REPORT, ORCH_LOG, WORK_DIR
from .configuration.red_brief import RED_BRIEF_NAME, RED_UNPROVED
from .configuration.verdicts import REVIEWER
from .fix_round import since_lead_reset
from .generated import marker
from .red_brief import names_file
from .run import Run
from .scopeguard import changed_paths, unplanned
from .util import read_jsonl, read_text
from .worktree_merge import task_predicted

REFUSAL_HEAD = RED_UNPROVED.split("{", 1)[0]  # the first words of the line that unproved gives


def _task_log(stage_dir: str, task: str) -> list[dict]:
    log = os.path.join(stage_dir, ORCH_LOG)
    return [e for e in read_jsonl(log) if e.get("task") == task] if os.path.isfile(log) else []


def _dispatched(events: list[dict], task: str) -> set[str]:
    """-> the names of the red briefs that the dispatches in EVENTS can have."""
    return {RED_BRIEF_NAME.format(task=task, id=e["id"]) for e in events if e["ev"] == EV_DISPATCH}


def newest(stage_dir: str, task: str) -> tuple[str, red_record.Origin] | None:
    """-> (path, record) of the newest red brief of TASK when it allows a fix outside the Predicted paths, else None. One from before the lead or the fixer
    reset the task holds no more: what they changed is not the work of the dev that got it."""
    events = _task_log(stage_dir, task)
    over = _dispatched(events, task) - _dispatched(since_lead_reset(events, task), task)
    briefs = glob.glob(os.path.join(glob.escape(stage_dir), RED_BRIEF_NAME.format(task=task, id="*")))
    found = red_record.newest(path for path in briefs if os.path.basename(path) not in over)
    return found if found and found[1].reproduced else None


def _reviews_since(stage_dir: str, task: str, brief: str) -> str:
    """-> the text of the reviewer reports of TASK after the dev run that got BRIEF: a file one of them names is judged, and may be what it asks for."""
    events = _task_log(stage_dir, task)
    names = [RED_BRIEF_NAME.format(task=task, id=e["id"]) if e["ev"] == EV_DISPATCH else "" for e in events]
    at = names.index(os.path.basename(brief)) if os.path.basename(brief) in names else len(events)
    return "\n".join(read_text(e.get("file") or "") for e in events[at:] if e["ev"] == EV_REPORT and e.get("role") == REVIEWER)


def unproved(d: str, stage: str, task: str) -> str:
    """-> the line that fails TASK for the files it changed outside its Predicted paths under the allowance that no reproduced red names, "" without one.
    What the task had changed before the brief, what its text or a later review names, and the output of a generator are not such files."""
    stage_dir = os.path.join(d, WORK_DIR, stage)
    found = newest(stage_dir, task)
    if not found:
        return ""
    brief, origin = found
    changed, generated = changed_paths(Run(dir=d, stage=stage), task, marker(d))
    text = read_text(os.path.join(stage_dir, f"{task}.md")) + _reviews_since(stage_dir, task, brief)
    outside = unplanned(changed, task_predicted(d, stage, task), text, (), "", generated)
    rels = [rel for rel, _repo, _wt in worktree_marks.task_parts(d, stage, task)[2] if rel]
    left = []
    for path in outside:
        names = [path, *(path.removeprefix(f"{rel}/") for rel in rels)]  # a run names its files from its repo
        if path not in origin.changed and not any(names_file(line, names) for line in origin.reproduced):
            left.append(path)
    return RED_UNPROVED.format(files=", ".join(left)) if left else ""
