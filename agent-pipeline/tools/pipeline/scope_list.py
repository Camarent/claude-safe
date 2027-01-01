#!/usr/bin/env python3
"""scope_list: the files a job changed outside its task's `Predicted paths:`, one line each with its diff stat, written to the stage's scope report.

A soft scope: a listed file is no finding by itself. The reviewer reads the report and judges each file. The script never fails a task: it always prints `VERDICT: DONE` and exits 0.

    python3 -I /root/.claude/tools/pipeline/scope_list.py --stage STAGE --task TASK [--dir DIR]

Imports `changed_paths` from scopeguard for the changed paths; the diff stat comes from `git diff --numstat` per repo of the job."""

import argparse
import os
import sys

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]  # -I drops the script dir; the imports below need the tools dir
from pipeline import worktree_base, worktree_marks, worktree_merge
from pipeline.configuration import (
    DONE,
    REPORTS_DIR,
    SCOPE_EMPTY_NOTE,
    SCOPE_ERROR_NOTE,
    SCOPE_REPORT_NAME,
    VERDICT_PREFIX,
    WORK_DIR,
    work_branch,
)
from pipeline.plan_files import paths_in
from pipeline.run import Run
from pipeline.scopeguard import changed_paths
from pipeline.tool_entry import exit_code
from pipeline.util import read_text


def _stats(a, task_id) -> dict[str, str]:
    """-> {workspace-relative changed path: "+added -deleted"} for every repo of the job."""
    cfg, branch, parts = worktree_marks.task_parts(a.dir, a.stage, task_id)
    want = work_branch(cfg, a.stage)
    out = {}
    for rel, r, w in parts:
        for line in worktree_base.git(w, "diff", "--numstat", f"{worktree_base.base_branch(r, want)}...{branch}", check=False).split("\n"):
            try:
                added, deleted, name = line.split("\t")
            except ValueError:  # not a numstat row: a blank line, or a path with a tab
                continue
            out[os.path.join(rel, name) if rel else name] = f"+{added} -{deleted}"
    return out


def _body(a, task_id, predicted) -> str:
    """-> the report text: one `- path: +added -deleted` line per changed file outside PREDICTED, or SCOPE_EMPTY_NOTE when there is none."""
    changed = changed_paths(a, task_id)[0]
    outside = [p for p in changed if not worktree_merge.predicted_match(p, predicted, "")]
    if not outside:
        return SCOPE_EMPTY_NOTE
    stats = _stats(a, task_id)
    return "\n".join(f"- {p}: {stats.get(p, '')}".rstrip() for p in outside)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Scope list by script: the files a job changed outside its task's Predicted paths.")
    p.add_argument("--stage", required=True)
    p.add_argument("--task", required=True)
    p.add_argument("--dir", default=".")
    a = p.parse_args(argv)
    d = os.path.abspath(a.dir)
    predicted = paths_in(read_text(os.path.join(d, WORK_DIR, a.stage, f"{a.task}.md")))
    try:
        body = _body(Run(dir=d, stage=a.stage), a.task, predicted)
    except (RuntimeError, OSError) as e:
        body = SCOPE_ERROR_NOTE.format(error=e)
    report = os.path.join(d, WORK_DIR, a.stage, REPORTS_DIR, SCOPE_REPORT_NAME.format(task=a.task))
    os.makedirs(os.path.dirname(report), exist_ok=True)
    with open(report, "w", encoding="utf-8") as f:
        f.write(body + "\n")
    print(f"{VERDICT_PREFIX}{DONE}")
    print(report)
    return 0


if __name__ == "__main__":
    sys.exit(exit_code("scope_list", main, verdict=True))
