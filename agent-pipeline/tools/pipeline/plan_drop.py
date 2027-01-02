"""cs-plan drop-task: remove a task that nobody started, so a plan that is written again can put several tasks into one. Once a stage runs, only a task that a
fix plan added can go. What the task answers moves into the task that stays, with its Done items and paths. A task that answers no finding of its round,
such as one of small notes, goes without a word: nothing of it belongs into another task."""

import os
import re

from . import plan_files as pf
from . import plan_rows
from .configuration import ORCH_LOG
from .configuration.entry_flow import ANSWERS_HEADER
from .fix_cover import answered_by, asked_of_task
from .steps_fields import fix_plan_known
from .task_text import done_block, field, has_fix_origin
from .util import read_jsonl, read_text, write_text

_CRITERION_RE = re.compile(r"\bC(\d+):")


def _fix_task(d: str, ents: list[dict], n: str) -> str:
    """-> the id of task N of stage folder D. PlanError for a task that is unknown or started, and in a stage that runs for one that is not from a fix plan:
    a running fix plan wrote the tasks that its dispatch did not know (their Origin header comes with its report)."""
    tid = f"task-{int(n)}"
    if tid not in [e["id"] for e in ents]:
        raise pf.PlanError(f"unknown task {tid} in {d}")
    began = pf.started_tasks(d)
    if tid in began:
        raise pf.PlanError(f"{tid} already started: the lead skips a started task, it is not dropped")
    log = os.path.join(d, ORCH_LOG)
    known = fix_plan_known(read_jsonl(log) if os.path.isfile(log) else [], d)
    if began and tid in known and not has_fix_origin(read_text(os.path.join(d, tid + ".md"))):
        raise pf.PlanError(f"{tid} is no task of a fix plan: the stage runs, so only a task that a fix plan added can be dropped")
    return tid


def _answers_finding(d: str, ents: list[dict], tid: str, text: str) -> bool:
    """-> True when task TID of stage folder D, its file TEXT, names a finding of its fix round, or names anything in a round whose findings are not known."""
    asked = asked_of_task(read_jsonl(os.path.join(d, ORCH_LOG)), tid, [e["id"] for e in ents])
    return bool(answered_by(text, asked)) if asked else any(field(text, ANSWERS_HEADER))


def _merged(text: str, gone: str) -> str:
    """-> task file TEXT that also holds the answers, the Done items (numbered on) and the predicted paths of task file GONE."""
    answers = f"{ANSWERS_HEADER}: {', '.join(dict.fromkeys(v for t in (text, gone) for v in field(t, ANSWERS_HEADER) if v))}"
    if field(text, ANSWERS_HEADER):
        text = re.sub(rf"(?m)^{ANSWERS_HEADER}:.*$", lambda _: answers, text, count=1)
    else:
        text = re.sub(r"\A(.*)", lambda m: f"{m[1]}\n{answers}", text, count=1)
    done = done_block(text)
    last = max((int(n) for n in _CRITERION_RE.findall("\n".join(done))), default=0)
    more = [_CRITERION_RE.sub(lambda m: f"C{int(m[1]) + last}:", line.strip()) for line in done_block(gone) if line.strip()]
    text = pf.set_task_field(text, "", "done", "\n".join([line.strip() for line in done] + more))
    paths = dict.fromkeys(path for t in (text, gone) for path in pf.predicted_items(t))
    return pf.set_task_field(text, "", "paths", ", ".join(paths))


def cmd_drop_task(a) -> int:
    """Remove task-N of the stage: its row, its file and the dependencies on it. A task that answers a finding moves into task INTO of the same kind."""
    d = pf.stage_dir(a)
    ents = plan_rows.entries_to_write(d)
    tid = _fix_task(d, ents, a.id)
    path = os.path.join(d, tid + ".md")
    gone = read_text(path)
    into = _fix_task(d, ents, a.into) if a.into else ""
    if into == tid:
        raise pf.PlanError(f"--into {into} is the task to drop")
    if not into and _answers_finding(d, ents, tid, gone):
        raise pf.PlanError(f"{tid} answers {', '.join(field(gone, ANSWERS_HEADER))}: name the task that takes this over with --into N")
    left = [e for e in ents if e["id"] != tid]
    for e in left:
        for key in ("depends", "depends_written"):
            e[key] = [dep for dep in e[key] if dep != tid]
    if into:
        write_text(os.path.join(d, into + ".md"), _merged(read_text(os.path.join(d, into + ".md")), gone))
    os.remove(path)
    pf.write_tasks(d, left)
    print(f"dropped {tid}" + (f": {into} has its answers, Done items and paths; check that its Test covers them" if into else ""))
    return 0
