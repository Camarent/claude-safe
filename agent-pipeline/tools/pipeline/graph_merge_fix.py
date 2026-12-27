"""Merge-fix side of the Graph: the superset check (the stage already holds the job, so no re-merge) and the Sonnet merge-fix prompt."""

import os
import subprocess

from . import gitx, worktree_base
from .audit_phases import last_report
from .briefs import tail
from .configuration import (
    BLOCKED,
    DONE,
    EV_REPORT,
    FAIL,
    FIX_GATE_STEP_PREFIX,
    GIT_ENTRY,
    MERGE_CONFLICT_MARK,
    MERGE_FIX_TRIES,
    MERGE_RED_MARK,
    MODEL_SONNET,
    allowed,
    project,
    repo_dir,
    tool_cmd,
    work_branch,
)
from .e1 import model_for
from .steps_history import history
from .steps_phase import last_verdict, run_phase, step
from .util import append_event, paths, read_jsonl, read_text
from .worktrees import job_info, tasks_merged


def stage_name(a):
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


def _only_stage_deleted(root, branch) -> bool:
    """True when every path the job branch changes (against its merge base) is gone from HEAD: the stage already deleted it, so a modify/delete merge conflict adds nothing. No change, or any git error -> False."""
    base = gitx.try_out(root, "merge-base", "HEAD", branch)
    if base is None:
        return False
    # --no-renames: a rename lists both the old and the new path, so the added side is never hidden
    diff = gitx.try_out(root, "diff", "--name-only", "--no-renames", base.strip(), branch)
    paths_ = diff.splitlines() if diff else []
    # a path is covered only when the base had it and HEAD no longer does (the stage deleted it)
    return bool(paths_) and all(
        gitx.try_out(root, "cat-file", "-e", f"{base.strip()}:{p}") is not None and gitx.try_out(root, "cat-file", "-e", f"HEAD:{p}") is None for p in paths_
    )


def _stage_holds_jobs(a, only=None) -> bool:
    """True when git says the stage holds every job change: in each repo, merging each job branch (the `only` ones, else every branch besides the work and release ones) into HEAD gives HEAD's own tree (`git merge-tree --write-tree`), so a re-merge commits nothing. A merge that conflicts only because the job modifies or deletes files the stage already deleted (`_only_stage_deleted`) also counts. No job branch, another conflict or any git error -> False: the re-merge runs."""
    plain, roots = repo_roots(a)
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
                if merged is None and not _only_stage_deleted(root, b):
                    return False
                if merged is not None and merged.split()[:1] != [stage.strip()]:
                    return False
                checked = True
    except (OSError, subprocess.SubprocessError):
        return False
    return checked


def _all_ancestors(a, members) -> bool:
    """True when every job branch of the wave is an ancestor of the stage branch (`git merge-base --is-ancestor <branch> HEAD`) in each root of `repo_roots`: the merger's DONE can be trusted. A branch absent from a root has no change there. No job branch, no root, no branch found or any git error -> False: the report is not trusted, the script merge runs again."""
    branches = _job_branches(a, members)
    if not branches:
        return False
    checked = False
    try:
        for root in repo_roots(a)[1]:
            out = gitx.try_out(root, "branch", "--format=%(refname:short)")
            if out is None:
                return False
            for b in set(out.split()) & branches:  # a member's branch absent here: it has no change in this repo
                checked = True
                if gitx.try_out(root, "merge-base", "--is-ancestor", b, "HEAD") is None:
                    return False
    except (OSError, subprocess.SubprocessError):
        return False
    return checked


SUPERSET_RULE = "Before calling a squash empty, compare the job branch file list (`git diff -z --no-renames --name-only <target>...<job>`, NUL-separated so non-ASCII names stay unquoted, no renames so the old name is listed) with the target: a file the job changed that the target lacks makes it non-empty, and a conflicted file kept `--ours` is non-empty unless that file's content equals the job's. If the job's squash is empty after `--ours` and nothing else is staged, or the job only modifies/deletes files the stage already deleted (modify/delete conflict), the stage already holds a superset: report DONE with a `RESOLVED: <path>: target: superset` line, no re-merge. "
SUPERSET_RULE_WORKTREE = SUPERSET_RULE + "Worktree mode: no cleanup either, the script removes the worktrees and branches. "


def merge_fix_prompt(a, wave, rep, parts=(), tasks=()):
    br = work_branch(project(a.dir), stage_name(a))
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


def repo_roots(a):
    """-> (plain, roots): the work and release branches of the run, and the git repos to look in: the repo and the git repos nested in it."""
    cfg = project(a.dir)
    repo = repo_dir(a.dir, cfg)
    plain = {work_branch(cfg, stage_name(a)), cfg["branch_release"]}
    roots = [os.path.join(repo, n) for n in worktree_base.nested_repos(repo)]  # one definition of "a nested repo" (worktree.nested_repos)
    if os.path.exists(os.path.join(repo, GIT_ENTRY)):
        roots.insert(0, repo)
    return plain, roots


def already_merged(a, members):
    """True when every task of the wave is merged into the work branch already (the lead did it by hand): a merge-fix would find nothing to do."""
    return tasks_merged(a, [t["id"] for t in members])


def flag_resolved(a, wave, tag=""):
    """After a merge-fix: log each `RESOLVED:` line of its report as a `resolved` event, so the lead reviews what the Sonnet merger decided before the push."""
    log = paths(a)[1]
    evs = read_jsonl(log)
    rep = last_report(evs, f"merge-fix-w{wave}{tag}")
    logged = {e.get("line") for e in evs if e["ev"] == "resolved" and e.get("task") == f"merge-fix-w{wave}{tag}"}
    for line in read_text(rep).splitlines():
        if line.startswith("RESOLVED:") and line[:300] not in logged:  # decide() runs this again on every `orch next`
            append_event(log, {"ev": "resolved", "task": f"merge-fix-w{wave}{tag}", "line": line[:300]})


def superset_step(a, evs, members, wave, n, tag="", cmd=None) -> tuple[bool, dict | None]:
    """The superset route after a merge-fix (_superset: the stage already holds the job, no re-merge). -> (False, None) when no superset, the caller runs its own merge.
    cmd None (event merge): record the merge as DONE (`superset-merge-w<N><tag>-<n>`) -> (True, None), else the FAIL stays the last merge event and the wave is dispatched again.
    cmd given (script merge): run the script as `merge-w<N><tag>-2`: nothing to commit, but it still removes the job worktrees and branches -> (True, its action)."""
    if not _superset(a, wave, tag, members):
        return False, None
    if cmd is None:
        fix = last_report(read_jsonl(paths(a)[1]), f"merge-fix-w{wave}{tag}")
        append_event(  # the wave's merge is done: record it, else the FAIL stays last and the wave is dispatched again
            paths(a)[1],
            {
                "ev": EV_REPORT,
                "id": f"superset-merge-w{wave}{tag}-{n}",
                "task": f"merge-w{wave}{tag}",
                "role": "merger",
                "verdict": DONE,
                "reason": "stage holds the job (superset)",
                "why": "superset",
                "file": fix,
            },
        )
        return True, None
    return True, run_phase(a, evs, [step(f"merge-w{wave}{tag}-2", "script", None, cmd, {DONE}, None, "merge by script, the stage holds the job")], n)


def _fix_gate_prompt(a, wave, rep):
    br = work_branch(project(a.dir), stage_name(a))
    return (
        f"FIX-GATE MODE: stage {a.stage}: the tasks of wave {wave} merged into `{br}` in the main checkout, but a gate is red: read {rep} (every red gate is listed). "
        f"Fix the cause on `{br}` in the main checkout with the smallest change, run the red gate commands until green, commit. "
        f"Do not merge or remove any task branch. "
        + tail(a, "{rid}", allowed(DONE, BLOCKED), "the gate commands you ran and their result, or (BLOCKED) what you could not fix and why")
    )


def fix_gate(a, evs, members, wave, n, parts, cmd, rep, merger_ok=True, tag=""):
    """Red gate after a script merge: a dev fixes it (Haiku, then Sonnet), the script re-runs the merge and gates. The lead is asked only after both fixes failed.
    The model of each fix is e1.model_for("fix-gate"): Sonnet (E1(d)) only after an earlier fix ended BLOCKED or its re-merge FAILed.
    merger_ok=False (after a merger fix already): a conflict on the re-merge goes to the lead, not to a second merger. tag: the late-merge suffix, so step ids stay unique."""
    mine: list = []  # the events of the earlier fix-gate steps of this wave: E1(d) reads them
    for i in (1, 2):
        fid = f"{FIX_GATE_STEP_PREFIX}{wave}{tag}" + ("" if i == 1 else f"-{i}")
        model, why = model_for("fix-gate", None, mine)
        r = run_phase(a, evs, [step(fid, "dev", model, _fix_gate_prompt(a, wave, rep), {DONE, BLOCKED}, None, why or "merge gate red")], n)
        if r:
            return r
        mine += history(evs, fid)
        if last_verdict(evs, fid) != DONE:
            continue
        mid = f"merge-w{wave}{tag}-g{i}"
        r = run_phase(a, evs, [step(mid, "script", None, cmd, {DONE, FAIL}, None, "merge by script, after the gate fix")], n)
        if r:
            return r
        mine += history(evs, mid)
        if last_verdict(evs, mid) != FAIL:
            return None
        rep = last_report(evs, mid)
        if MERGE_RED_MARK not in read_text(rep) and merger_ok:  # the fix is in, but the re-merge now hits a conflict: that is the merger's job
            return merger_path(a, evs, members, wave, n, parts, cmd, rep, tag)
        if MERGE_RED_MARK not in read_text(rep):
            return {
                "action": "ask_main",
                "message": f"merge-w{wave}{tag}: the gate fix is in but the re-merge FAILs without a red gate: read {rep}, then `orch.py retry --step merge-w{wave}{tag}`.",
            }
    return {
        "action": "ask_main",
        "message": f"merge-w{wave}{tag}: merged, but {MERGE_RED_MARK} and the fix-gate devs did not make it green: read {rep}. Fix it on the stage branch, then `orch.py retry --step merge-w{wave}{tag}`.",
    }


def _fix_rounds(a) -> int:
    """How many merger rounds a merge FAIL gets before the lead is asked (pipeline.json `merge_fix_tries`)."""
    return int(project(a.dir).get("merge_fix_tries", MERGE_FIX_TRIES))


def _round_tag(tag, round_no):
    """Step-id suffix of one merger round: round 1 keeps the plain tag, round 2 adds `-2` (merge-fix-w<N>-2, merge-w<N>-2-2)."""
    return tag if round_no == 1 else f"{tag}-{round_no}"


def merger_path(a, evs, members, wave, n, parts, cmd, rep, tag="", round_no=1):
    """A script merge FAILed without a red gate: skip when merged by hand, else one Sonnet merger fix per round (merge_fix_tries rounds), then the script again. The merger's DONE is trusted only when every job branch of the wave is an ancestor of the stage branch (`_all_ancestors`) AND the re-merge ends DONE (it re-runs the gates, a red one goes to fix_gate); otherwise it is a FAIL-like continue (the re-merge runs again)."""
    ids = ",".join(t["id"] for t in members)
    rt = _round_tag(tag, round_no)
    if round_no == 1 and already_merged(
        a, members
    ):  # merged by hand (wt.py mark-merged or branch content already in the work branch): skip the merger, let the script finish
        return run_phase(a, evs, [step(f"merge-w{wave}{tag}-2", "script", None, cmd, {DONE}, None, "merge by script, tasks already merged by hand")], n)
    if project(a.dir).get("merge_fix_conflict_only") and MERGE_CONFLICT_MARK not in read_text(
        rep
    ):  # opt-in: a FAIL that is no conflict has nothing for a merger to resolve
        return {
            "action": "ask_main",
            "message": f"merge-w{wave}{rt}: FAIL but no conflict in {rep}, so no merger is dispatched: read it, fix the cause, then `orch.py retry --step merge-w{wave}{rt}`.",
        }
    if _fix_rounds(a) < 1:
        return {
            "action": "ask_main",
            "message": f"merge-w{wave}{rt}: FAIL, merge_fix_tries is 0 so no merger is dispatched: read {rep}, then `orch.py retry --step merge-w{wave}{rt}`.",
        }
    r = run_phase(
        a,
        evs,
        [step(f"merge-fix-w{wave}{rt}", "merger", MODEL_SONNET, merge_fix_prompt(a, wave, rep, parts, ids), {DONE}, None, "script merge said FAIL")],
        n,
    )
    if r:
        return r
    flag_resolved(a, wave, rt)
    done, r = superset_step(a, evs, members, wave, n, rt, cmd)  # the stage holds the job already (git confirmed, squash-safe): no merge to commit
    if done:
        return r
    if _all_ancestors(a, members):  # script check after the merger report, before its DONE is accepted: every job branch is in the stage branch
        # the re-merge still runs: it re-runs the gates, a red one goes to fix_gate; its DONE writes the ancestor record in the round that ends DONE
        return _after_fix_merge(a, evs, members, wave, n, parts, cmd, tag, round_no, ancestors=True)
    return _after_fix_merge(
        a, evs, members, wave, n, parts, cmd, tag, round_no
    )  # a job branch is missing from the stage: FAIL-like continue, the script merge runs again


def _after_fix_merge(a, evs, members, wave, n, parts, cmd, tag, round_no=1, ancestors=False):
    """Script merge again after a merger fix. Red tests now -> one fix-gate dev (no second merger, so no loop); conflict or other FAIL -> the next merger round while merge_fix_tries allows, else the lead. ancestors=True (every job branch is in the stage): the DONE of this re-merge writes the ancestor record with this round's tag."""
    rt = _round_tag(tag, round_no)
    sid = f"merge-w{wave}{rt}-2"
    r = run_phase(a, evs, [step(sid, "script", None, cmd, {DONE, FAIL}, None, "merge by script, after the fix")], n)
    if r:
        return r
    if last_verdict(evs, sid) != FAIL:
        if ancestors:  # the re-merge report is the proof of the DONE: the merger's DONE is accepted only now
            fix = last_report(read_jsonl(paths(a)[1]), sid)
            append_event(
                paths(a)[1],
                {
                    "ev": EV_REPORT,
                    "id": f"ancestor-merge-w{wave}{rt}-{n}",
                    "task": f"merge-w{wave}{tag}",  # the wave step the verdict reads (wave_verdict), so a later round still ends the wave DONE
                    "role": "script",
                    "verdict": DONE,
                    "reason": "every job branch is an ancestor of the stage branch",
                    "why": "ancestors",
                    "file": fix,
                },
            )
        return None
    rep = last_report(evs, sid)
    if MERGE_RED_MARK in read_text(rep):  # the merger's fix left the gate red: a fix-gate dev, as for a red first merge
        return fix_gate(a, evs, members, wave, n, parts, cmd, rep, merger_ok=False, tag=rt)
    if round_no < _fix_rounds(a):  # a round is left: the next merger fixes the FAIL of this re-merge
        return merger_path(a, evs, members, wave, n, parts, cmd, rep, tag, round_no + 1)
    return {
        "action": "ask_main",
        "message": f"merge-w{wave}{rt}: FAIL after the merger fix and no red gate: read {rep}, then `orch.py retry --step merge-w{wave}{rt}`.",
    }
