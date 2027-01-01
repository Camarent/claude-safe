#!/usr/bin/env python3
"""Check step after the architect corrected one task file in the middle of a stage (steps_dispatch.plan_fix): no model call. The other task files must be
the ones the dispatch event recorded (EVENT_TASK_FILES_KEY), the plan rules must find no error that the task file did not have before, and its Test
lines run once. Rules and lines read a throwaway checkout of the job's commit, so they know what the job made. Prints `VERDICT: DONE`, or
`VERDICT: FAIL` plus the problems: the lead decides then.

    python3 -I /root/.claude/tools/pipeline/plan_fix_check.py --stage S --task task-N [--dir D]

Imported by steps.py for the dispatch line; run as a script by the driver."""

import argparse
import os
import re
import shutil
import sys
import tempfile

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]  # -I drops the script dir; the imports below need the tools dir
from pipeline import gitx, worktree_base
from pipeline.configuration import ARCHITECT, DONE, EV_DISPATCH, EV_REPORT, EV_RETRY, EVENT_TASK_FILES_KEY, FAIL, TASKS_FILE, tool_cmd
from pipeline.plan_files import task_digests
from pipeline.util import paths, read_jsonl, read_text, work_path, write_text

COPY_PREFIX = "plan-fix-check-"  # the copy of the plan inside the stage folder, where the rules still find the project
NUMBER_RE = re.compile(r"\d+")


def command(a, task_id: str) -> str:
    """The shell command of the check step for task TASK_ID of stage A."""
    return f"{tool_cmd('pipeline/plan_fix_check.py')} --stage {a.stage} --task {task_id} --dir {getattr(a, 'dir', '.')}"


def text_before(w: str, rid: str) -> str:
    """-> the file in stage folder W with the task text before the architect round RID (written by steps_dispatch.plan_fix)."""
    return work_path(w, f"plan-before-{rid}.md", create=True)


def _last_round(evs: list[dict], task: str) -> int:
    """-> the position in EVS of the last architect dispatch of TASK, -1 without one."""
    return max((i for i, e in enumerate(evs) if e["ev"] == EV_DISPATCH and e.get("task") == task and e.get("role") == ARCHITECT), default=-1)


def _had_own_edit(evs: list[dict], at: int, tid: str) -> bool:
    """True when task TID may have been edited for its own sake since the event AT of EVS: an architect round of its own ran or still runs, or the lead or the
    fixer retried it."""
    mine = [(i, e) for i, e in enumerate(evs) if e.get("task") == tid]
    if any(i > at and ((e["ev"] == EV_RETRY and not e.get("auto")) or e.get("role") == ARCHITECT) for i, e in mine):
        return True
    rounds = [e["id"] for _, e in mine if e["ev"] == EV_DISPATCH and e.get("role") == ARCHITECT]
    return bool(rounds) and not any(e["ev"] == EV_REPORT and e["id"] == rounds[-1] for _, e in mine)


def other_files_changed(w: str, evs: list[dict], task: str) -> list[str]:
    """-> a problem per task file of stage folder W, other than that of TASK, that differs from the state the last architect dispatch of TASK in EVS recorded
    and that had no edit of its own since (_had_own_edit)."""
    at = _last_round(evs, task)
    before = evs[at].get(EVENT_TASK_FILES_KEY, {}) if at >= 0 else {}
    now = task_digests(w)
    changed = [tid for tid in sorted(before) if tid != task and now.get(tid) != before[tid]]
    return [f"{tid}: this task file changed in the round that may edit {task} only" for tid in changed if not _had_own_edit(evs, at, tid)]


def new_rule_problems(w: str, task: str, before: str, repo: str) -> list[str]:
    """-> the errors of the plan rules for TASK of stage folder W that its text BEFORE the round did not have, read against the checkout REPO. Both texts are
    checked in one copy of the plan, so that the messages differ only by the text; numbers (a line that moved) are not compared."""
    from pipeline import plan_check, plan_check_stage  # lazy: steps.py needs the command line only

    with tempfile.TemporaryDirectory(dir=w, prefix=COPY_PREFIX) as copy:
        for name in [TASKS_FILE, *(f"{tid}.md" for tid in task_digests(w))]:
            shutil.copy(os.path.join(w, name), copy)
        now = plan_check.errors_of(plan_check_stage.task_problems(copy, task, repo))
        if not now or not before:
            return now
        write_text(os.path.join(copy, f"{task}.md"), before)
        old = {NUMBER_RE.sub("", p) for p in plan_check.errors_of(plan_check_stage.task_problems(copy, task, repo))}
    return [p for p in now if NUMBER_RE.sub("", p) not in old]


def _job_commit(a, task: str, repo: str) -> str:
    """-> the commit of the job of TASK when REPO holds it (the finished work is in it), else HEAD."""
    job = worktree_base.live_job(a.dir, a.stage, task)
    sha = (gitx.try_out(job["root"], "rev-parse", "HEAD") or "").strip() if job else ""
    return sha if sha and gitx.run(repo, "cat-file", "-e", sha).returncode == 0 else "HEAD"


def run(a, task: str) -> tuple[str, str]:
    """-> (verdict, text) of the check of TASK of stage A."""
    from pipeline import plan_check_task, plan_testrun  # lazy, as above

    w, log = paths(a)
    evs = read_jsonl(log)
    repo = plan_check_task.repo_of(w)
    at = _last_round(evs, task)
    before = read_text(text_before(w, evs[at]["id"])) if at >= 0 else ""
    probs = other_files_changed(w, evs, task)
    try:
        with plan_testrun.checkout(w, repo, _job_commit(a, task, repo)) as wt:  # the finished work of the job is no error of the plan
            probs += new_rule_problems(w, task, before, wt)
            probs += plan_testrun.run_lines(w, repo, wt, sync_cmd=plan_testrun.sync_cmd_of(repo), only=task)[1]
    except plan_testrun.CheckoutError as e:
        probs.append(f"{task}: the check could not run: {e}")
    return (FAIL, "\n".join(probs)) if probs else (DONE, "the corrected task file holds")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True)
    ap.add_argument("--task", required=True)
    ap.add_argument("--dir", default=".")
    a = ap.parse_args(argv)
    a.dir = os.path.abspath(a.dir)
    verdict, text = run(a, a.task)
    print(f"VERDICT: {verdict}\n{text}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
