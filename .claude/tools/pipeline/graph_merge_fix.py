"""Merge-fix side of the Graph: the superset check (the stage already holds the job, so no re-merge) and the Sonnet merge-fix prompt."""

import os
import subprocess

from . import gitx, worktree
from .audit_phases import last_report
from .briefs import tail
from .configuration import BLOCKED, DONE, GIT_ENTRY, allowed, project, repo_dir, tool_cmd, work_branch
from .util import paths, read_jsonl, read_text
from .worktrees import job_info


def _name(a):
    """Feature name of the run, else its stage name: what `work_branch` derives the branch from."""
    return getattr(a, "feature", None) or getattr(a, "stage", "")


MERGE_FIX_HOW = "Resolve each conflicted file with Read then Edit (merge both sides in place), then `git add <file>`; never write helper scripts or run scripts by path (denied, and 27 hunks are still 27 Edits). "


def _superset(a, wave, tag="", members=()):
    """True when every `RESOLVED:` line of the merge-fix report says `superset` (at least one line) AND git confirms it (_stage_holds_jobs): the stage already holds the job, a re-merge would have nothing to commit. A mixed report still re-merges, so the other files' fix is not lost."""
    rep = last_report(read_jsonl(paths(a)[1]), f"merge-fix-w{wave}{tag}")
    lines = [x for x in read_text(rep).splitlines() if x.startswith("RESOLVED:")]
    return bool(lines) and all(": target: superset" in x for x in lines) and _stage_holds_jobs(a, _job_branches(a, members))


def _job_branches(a, members):
    """-> the job branches of MEMBERS (job_info), or None when no member has one (no worktrees): the check then falls back to every branch besides the work and release ones."""
    found = {info["branch"] for info in (job_info(a, t["id"], create=False) for t in members) if info}
    return found or None


def _stage_holds_jobs(a, only=None) -> bool:
    """True when git says the stage holds every job change: in each repo, merging each job branch (the `only` ones, else every branch besides the work and release ones) into HEAD gives HEAD's own tree (`git merge-tree --write-tree`), so a re-merge commits nothing. No job branch, a conflict or any git error -> False: the re-merge runs."""
    plain, roots = _repo_roots(a)
    checked = False
    try:
        for root in roots:
            out = gitx.try_out(root, "branch", "--format=%(refname:short)")
            stage = gitx.try_out(root, "rev-parse", "HEAD^{tree}")
            if out is None or stage is None:
                return False
            names = set(out.split()) - plain if only is None else set(out.split()) & only  # a member's branch absent here: it has no change in this repo
            for b in names:
                merged = gitx.try_out(root, "merge-tree", "--write-tree", "HEAD", b)
                if merged is None or merged.split()[:1] != [stage.strip()]:
                    return False
                checked = True
    except (OSError, subprocess.SubprocessError):
        return False
    return checked


SUPERSET_RULE = "If the job's squash is empty after `--ours` and nothing else is staged, the stage already holds a superset: report DONE with a `RESOLVED: <path>: target: superset` line, no re-merge. "
SUPERSET_RULE_WORKTREE = SUPERSET_RULE + "Worktree mode: no cleanup either, the script removes the worktrees and branches. "


def _merge_fix_prompt(a, wave, rep, parts=(), tasks=()):
    br = work_branch(project(a.dir), _name(a))
    if tasks:  # worktree mode: the script merged what it could; the Sonnet merger finishes the failed task by hand
        wt_ = tool_cmd("wt.py")
        return (
            f"CONFLICT-RESOLVE MODE (Sonnet merger): you MAY edit files to resolve conflicts and fix red tests; the mechanical-only rule of the Haiku merger does not apply. Stage {a.stage}: the script merge of wave {wave} failed (conflict or red tests): read {rep}. Fix it on `{br}` in the main checkout, "
            f"keeping both sides' intent, make the tests pass, commit. {MERGE_FIX_HOW} A conflicting task: merge its branch by hand (`git merge --squash <branch>` in each repo that conflicts, nested repo too), "
            f"commit, then run `{wt_} mark-merged --stage {a.stage} --task <task> --dir {os.path.abspath(a.dir)}`. Tasks and branches: {'; '.join(parts)}. {SUPERSET_RULE_WORKTREE}"
            f"Do NOT merge other tasks and never run `wt.py remove` or `clean`: the script removes the worktrees once the merge is green. "
            + tail(
                a,
                "{rid}",
                allowed(DONE, BLOCKED),
                "one `RESOLVED: <path>: both|dev|target: <why>` line per resolved file, the test result, or (BLOCKED) the files you could not resolve and why; on BLOCKED abort the merge and leave the tree clean",
            )
        )
    return (
        f"CONFLICT-RESOLVE MODE (Sonnet merger): you MAY edit files to resolve conflicts and fix red tests; the mechanical-only rule of the Haiku merger does not apply. Stage {a.stage}: the merge of wave {wave} failed (conflict or red tests): read {rep}. Resolve it on `{br}` "
        f"keeping both sides' intent, make the tests pass, commit. {MERGE_FIX_HOW} {SUPERSET_RULE}"
        + tail(
            a,
            "{rid}",
            allowed(DONE, BLOCKED),
            "one `RESOLVED: <path>: both|dev|target: <why>` line per resolved file, the test result, or (BLOCKED) the files you could not resolve and why; on BLOCKED abort the merge and leave the tree clean",
        )
    )


def _repo_roots(a):
    """-> (plain, roots): the work and release branches of the run, and the git repos to look in: the repo and the git repos nested in it."""
    cfg = project(a.dir)
    repo = repo_dir(a.dir, cfg)
    plain = {work_branch(cfg, _name(a)), cfg["branch_release"]}
    roots = [os.path.join(repo, n) for n in worktree.nested_repos(repo)]  # one definition of "a nested repo" (worktree.nested_repos)
    if os.path.exists(os.path.join(repo, GIT_ENTRY)):
        roots.insert(0, repo)
    return plain, roots
