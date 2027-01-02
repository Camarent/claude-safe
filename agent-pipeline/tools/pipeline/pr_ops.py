"""Draft PR, merge, release, cleanup and local-merge of a stage branch by script. The command line is pr_steps.py."""

import json
import os
import re
from dataclasses import dataclass
from typing import Any

from . import pr_base, pr_body, pr_mode, webskip, worktree_base
from .configuration import (
    BLOCKED,
    DONE,
    FAIL,
    GIT_NETWORK_TIMEOUT_S,
    MASTER_MERGED_STEP,
    PUSH_ERR_HEAD,
    PUSH_ERR_TAIL,
    TASKS_FILE,
    WORK_DIR,
    project,
    release_branch,
    repo_path,
)
from .configuration.pr_gates import CI_READ_STEP, LOCK_CHECK_ARGS, LOCK_DRIFT_MSG
from .pr_base import BlockedError
from .pr_checks import CI_OFF_NOTE, HEAD_BEHIND_TEXT, FindingsFoundError, FindingsRun, checks_timeout, ci_off, has_origin, head_recheck, left_to_ci
from .pr_land import branch_cleanup, landed_step, local_merge, sweep
from .pr_ready import ci_read, ready_text
from .pr_release import release, version_bump
from .pr_wait import SystemClock, head_read, mergeable_polled, poll
from .run import Run
from .slow_suite import REASON
from .stagedir import stage_root
from .util import paths, read_jsonl


def _ends(text):
    """TEXT whole, or its first PUSH_ERR_HEAD and last PUSH_ERR_TAIL chars: the cause is often at the start (hook, auth), the verdict at the end."""
    text = re.sub(r"://[^/@\s]+@", "://***@", text)  # no credentials in a report
    if len(text) <= PUSH_ERR_HEAD + PUSH_ERR_TAIL:
        return text
    return f"{text[:PUSH_ERR_HEAD]} [...] {text[-PUSH_ERR_TAIL:]}"


def _pushed(repo, br):
    r = pr_base.git(repo, "-c", pr_mode.GH_CRED, "push", "-u", "origin", br, timeout=GIT_NETWORK_TIMEOUT_S)
    if r.returncode:
        raise BlockedError(f"push of {br} failed: {_ends((r.stderr or r.stdout).strip())}")


def _pr_title(a_dir, stage, br):
    """-> PR title: the squash title the stage will land with (the `pr-title:` line of TASKS.md,
    else the chore(stage) goal title); the branch when the stage has no TASKS.md."""
    if not os.path.isfile(os.path.join(a_dir, WORK_DIR, stage, TASKS_FILE)):
        return br
    return pr_base.merge_title(a_dir, stage, br)


def _open_pr(a_dir, repo, cfg, stage, br):
    """-> note. Reuses an open PR of the branch; creates none while the branch has no commit beyond the release branch."""
    r = pr_base.run(["gh", "pr", "list", "--head", br, "--state", "open", "--json", "number,url"], repo)
    if r.returncode:
        raise BlockedError(f"gh pr list failed: {r.stderr.strip()[-300:]}")
    try:
        found = json.loads(r.stdout or "[]")
    except ValueError:
        found = []
    if found:
        return f"PR #{found[0]['number']} reused"
    rel = release_branch(repo, cfg)
    base = (
        f"origin/{rel}" if pr_base.git(repo, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{rel}").returncode == 0 else rel
    )  # the remote head, not a stale local one
    ahead = pr_base.git(repo, "rev-list", "--count", f"{base}..{br}")
    if ahead.returncode == 0 and ahead.stdout.strip() == "0":
        return "no commit beyond the release branch yet: the PR opens at the next push"
    if pr_base.adds_nothing(repo, base, br):
        return f"{br} adds nothing to {rel}: no PR opened"
    title = _pr_title(a_dir, stage, br)
    body = pr_body.build(a_dir, stage)
    r = pr_base.run(["gh", "pr", "create", "--draft", "--base", rel, "--head", br, "--title", title, "--body", body], repo)
    if r.returncode:
        raise BlockedError(f"gh pr create failed: {(r.stderr or r.stdout).strip()[-300:]}")
    return f"PR opened: {r.stdout.strip().splitlines()[-1] if r.stdout.strip() else br}"


def stage_pr_merged(repo, br, env=None) -> bool:
    """-> True when the newest PR of branch BR is MERGED and covers the branch tip (no commit pushed after it).
    No gh, no PR, an open newer PR or a bad reply is False: the run then goes on as before. ENV is the environment of the gh call (None: this process's)."""
    try:
        r = pr_base.run(["gh", "pr", "list", "--head", br, "--state", "all", "--json", "state,headRefOid,createdAt"], repo, **({"env": env} if env else {}))
    except pr_base.BlockedError:
        return False
    if r.returncode:
        return False
    try:
        prs = json.loads(r.stdout or "[]")
    except ValueError:
        return False
    prs = [p for p in prs if isinstance(p, dict)] if isinstance(prs, list) else []
    if not prs:
        return False
    newest = max(prs, key=lambda p: str(p.get("createdAt") or ""))  # a stable max: the first of equal dates (gh lists newest first)
    if newest.get("state") != "MERGED":
        return False
    return _tip_matches(repo, br, newest.get("headRefOid"))


def _tip_matches(repo, br, oid) -> bool:
    """-> False when branch BR (local, else origin) has a tip that differs from OID: new commits came after the merge.
    An unknown branch or OID is True (nothing to compare)."""
    if not oid:
        return True
    try:
        for ref in (br, f"origin/{br}"):
            t = pr_base.git(repo, "rev-parse", "--verify", "-q", ref)
            if t.returncode == 0 and t.stdout.strip():
                return t.stdout.strip() == oid
    except pr_base.BlockedError:
        return True
    return True


def web_note(a_dir, stage) -> str:
    """-> the UNVERIFIED-WEB line(s) of the stage's skipped browser check, joined by newlines; '' when none."""
    return "\n".join(webskip.skips(a_dir, stage))


def skipped_notes(a_dir, stage) -> str:
    """-> one line per timed-out step the owner skipped (cli_orch skip --note), with that note; '' when none."""
    root = stage_root(a_dir, stage)
    if root is None:
        return ""
    _w, log = paths(Run(dir=root, stage=stage))
    return "\n".join(f"SKIPPED {e['task']} ({REASON}): {e['note']}" for e in read_jsonl(log) if e.get("ev") == "skip" and e.get("timed_out") and e.get("note"))


def append_body(repo, br, note) -> None:
    """Append NOTE to the body of the PR of branch BR (best effort: a failed edit changes nothing)."""
    cur = pr_base.run(["gh", "pr", "view", br, "--json", "body", "--jq", ".body"], repo)
    if cur.returncode:
        return
    pr_base.run(["gh", "pr", "edit", br, "--body", f"{cur.stdout.rstrip()}\n\n{note}"], repo)


def _refresh_body(a_dir, repo, cfg, stage, br) -> None:
    """Edit the PR body of BR to the generated one (pr_body.build, plus the CI-off note or the gates left to CI).
    Best effort: a failed edit or read changes nothing."""
    note = CI_OFF_NOTE if ci_off(cfg) else left_to_ci(repo, cfg)
    body = pr_body.build(a_dir, stage) + (f"\n\n{note}" if note else "")
    try:
        pr_base.run(["gh", "pr", "edit", br, "--body", body], repo)
    except pr_base.BlockedError:
        return


def lock_drift_note(repo, runner=None) -> str:
    """-> '; warning: ...' when `scripts/dev.sh lockcheck` exits 1 in REPO (the venv differs from uv.lock), else ''.
    Never blocks: exit 2+ or a repo without the script stays silent. `runner(args, cwd)` -> returncode holder, default pr_base.run."""
    if not os.path.exists(os.path.join(repo, LOCK_CHECK_ARGS[0])):  # a project without the dev script has no venv to compare
        return ""
    run_cmd = runner or pr_base.run
    try:
        rc = run_cmd(list(LOCK_CHECK_ARGS), repo).returncode
    except (pr_base.BlockedError, OSError):  # a timeout or a missing exec bit: the warning is advisory, pr-ready goes on
        return ""
    return f"; warning: {LOCK_DRIFT_MSG}" if rc == 1 else ""


def _ready(repo, cfg, br, a_dir=None, stage=None):
    """Mark the PR of BR ready (the fresh body goes on first) -> note. The CI wait is pr_ready.ready_text's."""
    if a_dir is not None:  # the fresh body goes on before the PR is marked ready
        _refresh_body(a_dir, repo, cfg, stage, br)
    r = pr_base.run(["gh", "pr", "ready", br], repo)
    note = "marked ready"
    if r.returncode:
        if pr_base.view(repo, br, "isDraft") is not False:
            raise BlockedError(f"gh pr ready failed and the PR of {br} is still a draft: {(r.stderr or r.stdout).strip()[-200:]}")
        note = "already ready"
    return note + lock_drift_note(repo)


def _idle(repo, cfg, br):
    """True when the main repo has no PR work: nested repos exist, the stage branch is missing or has no commit beyond the release branch, and no PR is open."""
    if not worktree_base.nested_repos(repo):
        return False
    if pr_base.git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{br}").returncode:
        return True
    ahead = pr_base.git(repo, "rev-list", "--count", f"{release_branch(repo, cfg)}..{br}")
    return ahead.returncode == 0 and ahead.stdout.strip() == "0" and pr_base.view(repo, br, "state") not in ("OPEN", "MERGED")


def _empty(repo, cfg, br):
    """True when the stage branch is missing or has no commit beyond the release branch and no PR of it is open or merged."""
    if pr_base.git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{br}").returncode == 0:
        ahead = pr_base.git(repo, "rev-list", "--count", f"{release_branch(repo, cfg)}..{br}")
        if ahead.returncode or ahead.stdout.strip() != "0":
            return False
    return pr_base.view(repo, br, "state") not in ("OPEN", "MERGED")


def _nested_unlanded(repo, cfg, br, sep=""):
    """-> '' when every nested repo holding the stage branch has it in its release branch,
    else raises Blocked naming the repos; returns `sep` + note when all landed."""
    bad = []
    for n in worktree_base.nested_repos(repo):
        sub = os.path.join(repo, n)
        if pr_base.git(sub, "rev-parse", "--verify", "-q", f"refs/heads/{br}").returncode:
            continue
        why = pr_base.landed(sub, release_branch(sub, cfg), br, False)
        if why:
            bad.append(f"{n}: {why}")
    if bad:
        raise BlockedError(
            f"nested repo with stage work not in its release branch (run local-merge or merge by hand, then skip {MASTER_MERGED_STEP}): " + "; ".join(bad)
        )
    return ""


def _merge_args(br, title, body, sha) -> list:
    """The gh pr merge command; --match-head-commit makes GitHub refuse the merge when the head is no longer the sha that was re-checked."""
    return ["gh", "pr", "merge", br, "--squash", "--delete-branch", "--subject", title, "--body", body, "--match-head-commit", sha]


def _merge(a_dir, repo, cfg, stage, br, clock=SystemClock):
    """-> note. Polls an UNKNOWN mergeability and pending checks (pr_checks_timeout), then squash-merges the stage PR
    once it is open, ready, mergeable and its checks and alerts are green on the head it merges; anything else is
    BLOCKED (the lead merges by hand)."""
    state = pr_base.view(repo, br, "state")
    if state == "MERGED":
        return "PR already merged"
    if state != "OPEN" and pr_base.landed(repo, release_branch(repo, cfg), br, False) == "":
        return f"{br} adds nothing to {release_branch(repo, cfg)}: nothing to merge"
    if state != "OPEN":
        raise BlockedError(f"no open PR for {br} (state: {state}): merge by hand, then skip {MASTER_MERGED_STEP}")
    _mergeable_gate(repo, cfg, br, clock)
    sha = head_recheck(repo, cfg, br, clock)
    title = pr_base.merge_title(a_dir, stage, br)
    body = _merge_body(cfg, stage)
    args = _merge_args(br, title, body, sha)
    r = pr_base.run(args, repo, 300)
    if r.returncode and HEAD_BEHIND_TEXT in (r.stderr + r.stdout).lower():
        r = _update_and_retry(repo, cfg, br, clock, lambda: head_recheck(repo, cfg, br, clock), lambda new_sha: _merge_args(br, title, body, new_sha), r)
    if r.returncode:
        if pr_base.view(repo, br, "state") == "MERGED":  # merged remotely; only the local branch cleanup failed
            return f"PR squash-merged: {title} (local cleanup failed: {(r.stderr or r.stdout).strip()[-200:]})"
        raise BlockedError(f"gh pr merge failed: {(r.stderr or r.stdout).strip()[-300:]}")
    return _merged_text(cfg, title)


def _update_and_retry(repo, cfg, br, clock, recheck, make_args, first):
    """-> the second merge result. A refusal because the head is behind its base gets one `gh pr update-branch`,
    a wait until the head sha moves, the re-check (`recheck`) on the new head, then one retry pinned to that head
    (`make_args`); a second failure raises Blocked with both outputs."""
    behind = (first.stderr or first.stdout).strip()[-300:]
    before = pr_base.view(repo, br, "headRefOid")
    pr_base.run(["gh", "pr", "update-branch", br], repo, 300)
    new_sha = poll(lambda: head_read(repo, br, before), checks_timeout(cfg), clock, what=f"head of {br}")
    if new_sha is None:
        raise BlockedError(f"the head of {br} did not move after update-branch: merge by hand, then skip {MASTER_MERGED_STEP}")
    new_sha = recheck()
    again = pr_base.run(make_args(new_sha), repo, 300)
    if again.returncode:
        raise BlockedError(f"gh pr merge failed (head behind), then again after update-branch: {behind} / {(again.stderr or again.stdout).strip()[-300:]}")
    return again


def _mergeable_gate(repo, cfg, br, clock):
    """Raise Blocked unless the open PR BR is not a draft and reports MERGEABLE (polls an UNKNOWN mergeability first)."""
    if pr_base.view(repo, br, "isDraft") is not False:
        raise BlockedError(f"the PR of {br} is still a draft")
    mergeable = mergeable_polled(repo, br, checks_timeout(cfg), clock)
    note = ""
    if mergeable == "CONFLICTING":
        note = _update_conflicting(repo, cfg, br, clock)
        mergeable = mergeable_polled(repo, br, checks_timeout(cfg), clock)
    if mergeable != "MERGEABLE":
        raise BlockedError(f"the PR of {br} is {mergeable or 'of unknown mergeability'}: resolve it by hand, then skip {MASTER_MERGED_STEP}{note}")


def _update_conflicting(repo, cfg, br, clock) -> str:
    """-> a note with the output of one `gh pr update-branch` on the CONFLICTING PR BR, once its head moved.
    Raises Blocked (resolve by hand) when the update fails or the head does not move."""
    before = pr_base.view(repo, br, "headRefOid")
    r = pr_base.run(["gh", "pr", "update-branch", br], repo, 300)
    out = (r.stderr or r.stdout).strip()[-300:] or "no output"
    by_hand = f"the PR of {br} is CONFLICTING: resolve it by hand, then skip {MASTER_MERGED_STEP} (gh pr update-branch: {out})"
    if r.returncode:
        raise BlockedError(by_hand)
    if poll(lambda: head_read(repo, br, before), checks_timeout(cfg), clock, what=f"head of {br}") is None:
        raise BlockedError(f"{by_hand}; the head of {br} did not move after update-branch")
    return f" (gh pr update-branch: {out})"


def _merge_body(cfg, stage) -> str:
    """The squash-commit body of the stage PR, naming the gates that ran in place of CI when CI is off."""
    if ci_off(cfg):
        return f"Stage {stage}. Squash-merged by the pipeline on green local gates (CI unavailable by setting)."
    return f"Stage {stage}. Squash-merged by the pipeline after green CI."


def _merged_text(cfg, title) -> str:
    """-> the note after a good squash-merge; with CI off it says the pr-ready gates were relied on."""
    if ci_off(cfg):  # the gates ran at the pr-ready step; the master-merged step does not run them again
        return f"PR squash-merged: {title}; local gates of the pr-ready step relied on ({CI_OFF_NOTE})"
    return f"PR squash-merged: {title}"


def _no_push_note(what, repo, cfg, br):
    """-> why the step has nothing to push or open (no origin, empty stage branch, work only in nested repos), else ""."""
    if (
        what in ("open", "push", "ready", "merge") and not has_origin(repo) and (what != "merge" or pr_base.view(repo, br, "state") not in ("OPEN", "MERGED"))
    ):  # no origin = no PR: the local-merge flow owns the branch
        return "no origin: PR step skipped, the stage branch is merged by local-merge" + _nested_unlanded(repo, cfg, br, "; ")
    if what != "merge" and _empty(repo, cfg, br):  # an empty stage branch is never pushed and gets no PR
        return f"{br} has no commit beyond the release branch: not pushed, no PR"
    if what == "merge" and _empty(repo, cfg, br):
        return f"{br} has no commit beyond the release branch: nothing to merge, nothing pushed" + _nested_unlanded(repo, cfg, br, "; ")
    if what != "merge" and _idle(repo, cfg, br):
        return f"{br} has no commit beyond the release branch in the main repo (work is in nested repos): no PR"
    return ""


def _merge_step(a_dir, repo, cfg, stage, br) -> str:
    """The merge step text: the squash-merge plus the nested repos the stage left unlanded. An entry may have changed since pr-ready wrote the PR body."""
    if web_note(a_dir, stage) and pr_base.view(repo, br, "state") == "OPEN":
        _refresh_body(a_dir, repo, cfg, stage, br)
    return _merge(a_dir, repo, cfg, stage, br) + _nested_unlanded(repo, cfg, br, "; ")


def _open_and_note(a_dir, repo, cfg, stage, br) -> str:
    """Open the stage PR, then add the skipped checks and timed-out skips to its body -> the open note."""
    opened = _open_pr(a_dir, repo, cfg, stage, br)
    if note := "\n".join(x for x in (web_note(a_dir, stage), skipped_notes(a_dir, stage), CI_OFF_NOTE if ci_off(cfg) else "") if x):
        append_body(repo, br, note)  # the skipped browser check and timed-out skips must show in the PR, never silent
    return opened


def _pr_step(what, a_dir, repo, cfg, stage, br, final=False, rnd=1):
    """open/push/ready/merge -> the report text (raises BlockedError; FindingsFoundError for new alerts of ready)."""
    if note := _no_push_note(what, repo, cfg, br):
        return note
    if what == "merge" and pr_base.view(repo, br, "state") == "MERGED":  # a re-run: --delete-branch removed the branch, nothing to push
        return _merge_step(a_dir, repo, cfg, stage, br)
    if what == "merge" and _idle(repo, cfg, br):  # stage work only in nested repos: no PR to merge
        return f"{br} adds nothing to the main repo release branch" + _nested_unlanded(repo, cfg, br, "; ")
    _pushed(repo, br)  # the push goes first: the local gates of pr-ready run beside the CI wait, after it
    if what == "merge":
        return _merge_step(a_dir, repo, cfg, stage, br)
    if what == "ready":
        ready = ready_text(
            FindingsRun(a_dir, repo, cfg, stage, br, final, rnd),
            open_and_note=lambda: _open_and_note(a_dir, repo, cfg, stage, br),
            mark_ready=lambda: _ready(repo, cfg, br, a_dir, stage),
        )
        return f"pushed {br}; {ready}"
    return _open_pr(a_dir, repo, cfg, stage, br)


@dataclass(frozen=True)
class _StepCtx:
    """The objects one PR step works on: the run, the stage dir, stage and name, the project config, the repo, and the PR branch."""

    a: Run
    a_dir: str
    stage: str
    name: str
    cfg: Any
    repo: str
    br: str


def _release_text(ctx: _StepCtx) -> str:
    """The release step: needs the PR flow when the repo has an origin."""
    pr = pr_mode.pr_active(ctx.a)
    if not pr and pr_mode.has_origin(ctx.a):
        raise BlockedError(
            "release needs the PR flow: this repo has an `origin` but the PR flow is off "
            "(run `gh auth login`, check `gh auth status`, and make sure pipeline.json does not set pr to false), "
            "then retry release"
        )
    return release(ctx.a_dir, ctx.repo, ctx.cfg, ctx.stage, ctx.br, pr)


def _step_text(what, ctx: _StepCtx, final, rnd) -> str:
    """-> the text of the step WHAT; raises BlockedError or FindingsFoundError like the step it runs."""
    if what in ("cleanup", "merge") and (old := pr_mode.git_too_old(ctx.repo)):
        raise BlockedError(f"{old}: `git merge-tree --write-tree` is missing, so the landed-check cannot run; upgrade git, then retry")
    steps = {  # one lookup per step word: the step's own call, with the context it needs
        "sweep": lambda: sweep(ctx.repo, ctx.cfg),
        "local-merge": lambda: local_merge(ctx.a, ctx.cfg, ctx.br, ctx.name),
        "landed": lambda: landed_step(ctx.a, ctx.repo, ctx.cfg, ctx.br),
        "cleanup": lambda: branch_cleanup(ctx.a, ctx.repo, ctx.cfg, ctx.br),
        "version-bump": lambda: version_bump(ctx.a_dir, ctx.repo, ctx.cfg, ctx.stage, ctx.br),
        "release": lambda: _release_text(ctx),
        CI_READ_STEP: lambda: ci_read(ctx.repo, ctx.cfg, ctx.br),
    }
    if what in steps:
        return steps[what]()
    return _pr_step(what, ctx.a_dir, ctx.repo, ctx.cfg, ctx.stage, ctx.br, final, rnd)


def run(what, a_dir, stage, name, final=False, rnd=1) -> tuple[str, str]:
    """-> (verdict, text)."""
    a = Run(dir=a_dir, stage=stage)
    cfg = project(a_dir)
    repo = repo_path(a.dir)
    ctx = _StepCtx(a, a_dir, stage, name, cfg, repo, pr_mode.branch(a, name))
    try:
        return DONE, _step_text(what, ctx, final, rnd)
    except FindingsFoundError as e:
        return FAIL, str(e)
    except BlockedError as e:
        return BLOCKED, str(e)


def sweep_before_branch(a) -> str:
    """Run the sweep on the release branch before the work branch is created. -> '' (always; red or pending PRs are no failure, a failed sweep only warns)."""
    if not pr_mode.sweep_active(a):
        return ""
    v, text = run("sweep", a.dir, getattr(a, "stage", None) or pr_mode.sweep_name(a), pr_mode.sweep_name(a))
    print(f"== deps-sweep {v}\n{text}")
    return ""
