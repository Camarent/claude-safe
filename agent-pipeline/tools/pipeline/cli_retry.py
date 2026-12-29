"""Retry refresh and sync-stage: the code cli_orch.py hands its `retry` and `sync-stage` subcommands. Moved out of cli_orch.py unchanged; cli_orch imports the names it uses back, so its subcommand table and its callers keep their paths. This module never imports cli_orch."""

import os
import re
import sys

from . import driver_probe, gitx, rebase_fix, shared_lists, worktree_refresh
from .configuration import BLOCKED, RETRY_DISCARD_FLAG, WHY_MAX, project, repo_dir, tool_cmd, work_branch
from .entry import resolve_open_phase
from .util import append_event, jprint, paths, read_jsonl, stage_root, work_path, write_text

REFRESH_PROGRESS = "orch: retry {step}: rebasing the job branch onto the stage branch (a slow rebase can take a while)"


def next_retry_id(evs) -> str:
    """-> the next `retry-N` report id after the retry reports in EVS."""
    nums = [int(m.group(1)) for e in evs if (m := re.fullmatch(r"retry-(\d+)", str(e.get("id", ""))))]
    return f"retry-{max(nums, default=0) + 1}"


def _resolve_line(a, e) -> str:
    """The by-hand way out of the rebase conflict E."""
    return (
        f"rebase onto {e.base} conflicts in {', '.join(e.files) or 'none listed (timeout)'}; resolve: git -C {e.path} rebase {e.base}, "
        f"fix the files, git add them, git rebase --continue; then retry {a.step}"
    )


def _record_conflict(a, log, e):
    """retry hit a rebase conflict: record the step BLOCKED (a dev report, so the next retry and the lead see it) with the conflicting files and the resolve command. -> the reason text."""
    evs = read_jsonl(log)
    rid = next_retry_id(evs)
    if e.rebasing:  # the abort failed: the job worktree is mid-rebase, so no commit list and no rebuild line
        lines = [f"rebase still in progress in {e.path} (abort failed); git -C {e.path} rebase --abort, then retry {a.step}"]
    else:
        lines = [_resolve_line(a, e)]
        if e.commits:  # the job's own commits: the lead picks the ones to keep; nothing is dropped here
            lines.append(f"own commits not on {e.base} (oldest first):")
            lines += [f"  {c['sha']} {c['subject']}" + (" [doc-only]" if c["doc_only"] else "") for c in e.commits]
            shas = " ".join(c["sha"] for c in e.commits)  # the lead deletes a sha from the printed line to leave that commit out; the code drops none itself
            lines.append(f"rebuild: git -C {e.path} reset --hard {e.base}")  # first move the job branch onto base
            lines.append(f"rebuild: git -C {e.path} cherry-pick {shas}")  # then re-apply the job's own commits on it
            lines.append(f"then retry: orch.py retry {a.stage} --step {a.step}")
        elif e.commits_unknown:
            lines.append(f"own commits not on {e.base}: unknown (git timed out); run git -C {e.path} log {e.base}..HEAD")
        else:
            lines.append(f"own commits not on {e.base}: none")
    reason = "\n".join(lines)
    f = work_path(paths(a)[0], f"report-{rid}.md", create=True)
    write_text(f, f"VERDICT: BLOCKED\n{reason}\n")
    append_event(log, {"ev": "report", "id": rid, "task": a.step, "role": "dev", "verdict": BLOCKED, "reason": reason, "why": reason[:WHY_MAX], "file": f})
    return reason


def _moved_or_pick(a, picks):
    """retry: the --pick rebuild, or the refresh. A rebase that conflicts on a moved stage is rebuilt here in the same call: the job's own commits are cherry-picked onto the stage tip (the steps the BLOCKED note prints). A failed re-apply leaves the branch on its old tip and raises the rebase conflict, so the note is unchanged."""
    if picks:
        return worktree_refresh.pick_commits(a.dir, a.stage, a.step, picks)
    try:
        return worktree_refresh.refresh(a.dir, a.stage, a.step, discard=True)
    except worktree_refresh.RefreshConflictError as e:
        if not e.commits:  # no own commit listed (none, or the list timed out): nothing to rebuild from
            raise
        try:
            return worktree_refresh.pick_commits(a.dir, a.stage, a.step, [c["sha"] for c in e.commits])
        except RuntimeError as pe:
            print(f"orch: retry {a.step}: rebuild on {e.base} failed, branch kept on its old tip: {pe}", file=sys.stderr, flush=True)
            raise e from pe


def refuse_dirty(a) -> None:
    """retry, before any write: refuse when a job worktree has uncommitted tracked edits and the step was not given RETRY_DISCARD_FLAG (the refresh would reset them). Untracked files do not count. A rebase left in progress is aborted first: its conflicts are no edits of the dev."""
    worktree_refresh.abort_leftovers(a.dir, a.stage, a.step)
    edits = worktree_refresh.dirty_tracked(a.dir, a.stage, a.step)
    if edits and not getattr(a, "discard", False):
        sys.exit(
            f"orch: retry {a.step} BLOCKED: uncommitted edits would be discarded: {'; '.join(edits)}. "
            f"Keep them: commit with {tool_cmd('wt.py')} commit, or pass {RETRY_DISCARD_FLAG} to drop them."
        )


def refresh_job(a, log):
    """retry: rebase the job branch onto the stage branch; drop uncommitted leftovers of the dead dev (logged, commits kept). A conflict is rebuilt from the stage tip with the job's own commits; if that conflicts too, `a.conflict` is set for the retry event (rebase_fix: the merger resolves it). When no merger can take it, the step is recorded BLOCKED and the retry stops with the resolve command."""
    refuse_dirty(a)
    print(REFRESH_PROGRESS.format(step=a.step), file=sys.stderr, flush=True)
    picks = getattr(a, "pick", [])
    try:
        res = _moved_or_pick(a, picks)
    except worktree_refresh.RefreshConflictError as e:
        a.conflict = rebase_fix.record(a, e, _resolve_line(a, e))
        if a.conflict:
            print(f"orch: retry {a.step}: rebase conflicts in {', '.join(e.files)}; the merger resolves it first (merge-fix-{a.step})", file=sys.stderr)
            return
        reason = _record_conflict(a, log, e)
        sys.exit(f"orch: retry {a.step} BLOCKED: {reason}")
    except RuntimeError as e:
        sys.exit(f"orch: retry {a.step} BLOCKED: {e}")
    if "picked" in res:  # a --pick rebuild, or the rebuild a moved stage needed (its rebase conflicted)
        append_event(log, {"ev": "retry_refresh", "task": a.step, **res})
        jprint({"picked": a.step, **res})
        return
    if res["rebased"] or res["discarded"]:
        append_event(log, {"ev": "retry_refresh", "task": a.step, **res})
        jprint({"refreshed": a.step, **res})


def target_stage(a) -> tuple[str, str]:
    """-> (stage, stage root) of a retry/skip: NAME or the --stage option; a feature with phases maps to its first open phase."""
    name = a.stage or getattr(a, "name", "")  # NAME (the feature, or a phase path) or the old --stage form
    if not name:
        sys.exit(f"orch: {a.cmd} needs NAME (the feature, e.g. `orch.py {a.cmd} F --step task-1`) or --stage <stage>")
    root = stage_root(a.dir, name)
    if root is None:  # a typo or a wrong cwd must not create a fresh .work/<stage>/orch.jsonl somewhere
        sys.exit(f"orch: {a.cmd} refused: no .work/{name} in {os.path.abspath(a.dir)} or any parent folder (cwd {os.getcwd()}); pass --dir <stage root>")
    try:
        return resolve_open_phase(root, name), root  # a feature with phases: its first open phase
    except ValueError as e:
        sys.exit(f"orch: {a.cmd} refused: {e}")


def cmd_sync_stage(a) -> None:
    """sync-stage: merge the release branch into the stage's work branch in the stage checkout. Refused while a driver runs; a conflict is aborted and its files listed: the branch tip stays as it was."""
    a.stage, a.dir = target_stage(a)
    if rival := driver_probe.other_driver(a.dir, None):  # any live driver: it may switch branches in this checkout
        sys.exit(f"orch: sync-stage refused: driver of {rival} running")
    cfg = project(a.dir)
    repo = repo_dir(a.dir, cfg)
    stage_br = work_branch(cfg, a.stage)
    main_br = cfg["branch_release"]
    prev = (gitx.try_out(repo, "symbolic-ref", "--short", "-q", "HEAD") or "").strip()
    home = prev or gitx.out(repo, "rev-parse", "HEAD")  # restored after the merge: branch name, or the commit when detached
    if gitx.try_out(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD") is not None:  # a merge this command did not start: never abort it
        sys.exit(f"orch: sync-stage refused: merge already in progress in {stage_br}, nothing changed")
    try:
        gitx.out(repo, "checkout", stage_br)
    except RuntimeError as e:
        sys.exit(f"orch: sync-stage refused: {e}")
    try:
        before = gitx.out(repo, "rev-parse", "HEAD")
        r = gitx.run(repo, "merge", "--no-edit", main_br)
        if r.returncode and shared_lists.resolve(repo):
            gitx.out(repo, "commit", "--no-edit", "-q")
        elif r.returncode:
            if gitx.try_out(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD") is None:  # no merge started: git refused it
                sys.exit(f"orch: sync-stage: merge of {main_br} into {stage_br} refused by git, nothing changed: {(r.stderr or r.stdout).strip()}")
            files = (gitx.try_out(repo, "diff", "--name-only", "--diff-filter=U") or "").split()
            gitx.run(repo, "merge", "--abort")
            sys.exit(f"orch: sync-stage: merge of {main_br} into {stage_br} conflicts, aborted, nothing changed; files: {', '.join(files) or 'none listed'}")
        after = gitx.out(repo, "rev-parse", "HEAD")
    finally:
        gitx.run(repo, "checkout", home)
    jprint({"synced": stage_br, "from": main_br, "before": before, "after": after})
