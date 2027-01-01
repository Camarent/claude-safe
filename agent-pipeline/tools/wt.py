#!/usr/bin/env python3
"""Job worktrees for dev tasks, created by script so the dev only has to work in the paths it is given.

    wt.py create --stage S --task task-3 [--dir .]   -> JSON {branch, root, repos: {relpath: worktree path}}
    wt.py add-repo --stage S --task T --repo workspace/x  -> a nested repo the task does not list gets a worktree in the task's job worktree (the dev needs to change it); commit, review and merge then cover it
    wt.py list   --stage S [--dir .]                  -> JSON list of the stage's job worktrees
    wt.py show   --stage S [--dir .]                  -> the persisted structure: {task: {branch, base, root, repos}}
    wt.py remove --stage S --task task-3 [--dir .]    -> removes the task's worktrees and branches (after the merge; refuses when work is uncommitted or unmerged, --force discards)
    wt.py clean  --stage S [--dir .]                  -> removes all of the stage's job worktrees and branches, prunes records (stage end)
    wt.py commit --stage S --task T --subject "<type>(<area>): <what>"  -> runs the project's `dev_fix_cmd` on the changed files,
                                                      commits in every worktree (the dev's last step), then runs its
                                                      `dev_end_check_cmd` there: red = exit 5 with the findings, the commit stays
    wt.py merge  --stage S --task T [--dir .]         -> squash-merges the job branch into the work branch (`branch_work`, default stage/<feature>) in every repo; exit 2 on a conflict, 3 when blocked
    wt.py mark-merged --stage S --task T              -> after a hand merge: merge skips the task, remove stops guarding it
    wt.py diff   --stage S --task T [--dir .]         -> the task's stat + diff per repo (the reviewer's context)
    wt.py review-begin --stage S --task T [--dir .]   -> before the reviewer: refuses (exit 3) when the job worktree is dirty, else records HEAD in .wt/<stage>/<task>.review-base
    wt.py review-reset --stage S --task T [--dir .]   -> after the reviewer: back to the recorded HEAD (reset --hard, clean -fd; ignored files stay), verified; exit 4 when not clean

Layout: <dir>/.wt/<stage>/<task>/<repo>/ is a worktree of the main repo on branch `job/<stage>-<task>`,
cut from `branch_work` (else HEAD). A git repo nested in the main repo (e.g. a private repo in <dir>/<name>, ignored by the
main repo) gets its own worktree at the same relative path inside it when the task file names that path. node_modules is linked in; `target/` is not shared (_seed_build).
create is idempotent.
"""

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from pipeline import dev_fix, worktree, worktree_base, worktree_check, worktree_marks, worktree_merge
from pipeline.configuration import DEV_END_CHECK_CMD_KEY, project
from pipeline.tool_entry import exit_code
from pipeline.util import stage_root

END_CHECK_RED = 5  # exit code of `commit` when the work is committed and the project's end check is red


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "cmd", choices=["create", "add-repo", "list", "show", "remove", "clean", "commit", "merge", "mark-merged", "diff", "review-begin", "review-reset"]
    )
    ap.add_argument("--stage", required=True)
    ap.add_argument("--task", default="")
    ap.add_argument("--dir", default=".")
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--subject", default="")
    ap.add_argument("--repo", default="", help="add-repo: the nested repo, relative to the main repo")
    a = ap.parse_args(argv)
    _check_args(ap, a)
    a.dir = stage_root(a.dir, a.stage) or a.dir  # run from inside a job worktree, `.` holds no manifest: use the stage root
    try:
        out = _run(a)
    except worktree_merge.ConflictError as e:
        sys.exit(_fail(e, 2))
    except worktree_marks.BlockedError as e:
        sys.exit(_fail(e, 3))
    except RuntimeError as e:
        if not a.cmd.startswith("review-"):
            raise
        sys.exit(_fail(e, 4))
    if a.cmd == "commit" and not out:
        _nothing_committed(a, out)
    print(out if isinstance(out, str) else json.dumps(out))
    if a.cmd == "commit" and (findings := _end_check(a)):
        print(findings, file=sys.stderr)
        sys.exit(END_CHECK_RED)


def _end_check(a) -> str:
    """-> the text for the dev when the project's `dev_end_check_cmd` is red in the job worktree, "" when it is green or not set. It runs after the
    commit, so a red check never loses work: the dev fixes the lines and commits again."""
    cmd = project(a.dir)[DEV_END_CHECK_CMD_KEY]
    info = worktree_base.live_job(a.dir, a.stage, a.task) if cmd else None
    if not info:
        return ""
    passed, tail = worktree_check.run_check(cmd, info["root"])
    if passed:
        return ""
    return (
        f"wt.py commit: the work is committed, but the end check `{cmd}` is red. The task gates run it too: fix each finding in a file you changed, "
        f"then commit again. A finding in a file you did not change is not yours.\n{tail}"
    )


def _commit(a) -> dict:
    """Autofix the changed files of the job worktree (dev_fix.autofix), then commit. -> the result of worktree_merge.commit."""
    if info := worktree_base.live_job(a.dir, a.stage, a.task):
        nested = [rel for rel, path in worktree_base.job_worktrees(info).items() if os.path.abspath(path) != os.path.abspath(info["root"])]
        if said := dev_fix.autofix(a.dir, info["root"], nested):
            print(said, file=sys.stderr)
    return worktree_merge.commit(a.dir, a.stage, a.task, a.subject)


def _check_args(ap, a):
    if a.cmd in ("create", "add-repo", "remove", "commit", "merge", "mark-merged", "diff", "review-begin", "review-reset") and not a.task:
        ap.error("--task is required")
    if a.cmd == "add-repo" and not a.repo:
        ap.error("--repo is required")


def _fail(e, code):
    """Print the error as JSON and return the exit code for the caller to pass to sys.exit."""
    print(json.dumps({"error": str(e)}))
    return code


def _nothing_committed(a, out):
    print(
        f"wt.py commit: task {a.task} has no job worktree in stage {a.stage}, nothing was committed (worked in place? commit with commit.py). "
        "The command may have run from inside the job worktree: pass --dir <main repo> (the main checkout) to fix.",
        file=sys.stderr,
    )
    print(json.dumps(out))
    sys.exit(3)


def _run(a):
    return {
        "create": lambda: worktree.create(a.dir, a.stage, a.task),
        "add-repo": lambda: worktree.add_repo(a.dir, a.stage, a.task, a.repo.rstrip("/")),
        "remove": lambda: worktree_merge.remove(a.dir, a.stage, a.task, a.force),
        "list": lambda: worktree_marks.list_wt(a.dir, a.stage),
        "show": lambda: worktree_base.read_manifest(a.dir, a.stage),
        "clean": lambda: worktree_merge.clean(a.dir, a.stage),
        "commit": lambda: _commit(a),
        "merge": lambda: worktree_merge.merge(a.dir, a.stage, a.task),
        "mark-merged": lambda: worktree_marks.mark_merged(a.dir, a.stage, a.task),
        "diff": lambda: worktree_merge.diff(a.dir, a.stage, a.task),
        "review-begin": lambda: worktree_marks.review_begin(a.dir, a.stage, a.task),
        "review-reset": lambda: worktree_marks.review_reset(a.dir, a.stage, a.task),
    }[a.cmd]()


if __name__ == "__main__":
    sys.exit(exit_code("wt", main))
