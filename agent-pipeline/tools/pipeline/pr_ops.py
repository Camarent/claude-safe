"""Draft PR, merge, release, cleanup and local-merge of a stage branch by script. The command line is pr_steps.py."""

import json
import os
import re
import subprocess  # noqa: F401 re-export: importers and tests name it through pr_ops
import sys  # noqa: F401 re-export: importers and tests name it through pr_ops

from audit.gate_tail import gate_tail  # noqa: F401 re-export: importers and tests name it through pr_ops

from . import ci_clean, cleanup, gitx, pr_base, pr_body, pr_checkruns, pr_findings, pr_mode, webskip, worktree  # noqa: F401 re-export: importers and tests name it through pr_ops
from .ci_drift import ci_commands, ignore_hint  # noqa: F401 re-export: importers and tests name it through pr_ops
from .configuration import (
    BLOCKED,
    CHECKS_TIMEOUT_S,  # noqa: F401 re-export: importers and tests name it through pr_ops
    CI_DENIED_MSG,  # noqa: F401 re-export: importers and tests name it through pr_ops
    CI_RUNS_LIMIT,  # noqa: F401 re-export: importers and tests name it through pr_ops
    DONE,
    FAIL,
    GH_CHECKS_PENDING_RC,  # noqa: F401 re-export: importers and tests name it through pr_ops
    GIT_LONG_TIMEOUT_S,  # noqa: F401 re-export: importers and tests name it through pr_ops
    GIT_NETWORK_TIMEOUT_S,
    GIT_SAFE_ENV,
    PR_GATE_TAIL_LINES_DEFAULT,  # noqa: F401 re-export: importers and tests name it through pr_ops
    PR_GATE_TAIL_LINES_KEY,  # noqa: F401 re-export: importers and tests name it through pr_ops
    PUSH_ERR_HEAD,
    PUSH_ERR_TAIL,
    TASKS_FILE,
    WORK_DIR,
    all_gates_of,  # noqa: F401 re-export: importers and tests name it through pr_ops
    ci_gate_env,  # noqa: F401 re-export: importers and tests name it through pr_ops
    project,
    release_branch,
    repo_path,
)
from .configuration.pr_gates import COV_GATE_NAME, ENV_OUTPUT_RE, LOCK_CHECK_ARGS, LOCK_DRIFT_MSG, PR_GATE_TIMEOUT_S, PR_GATES_STEP  # noqa: F401 re-export: importers and tests name it through pr_ops
from .pr_base import TITLE_RE, Blocked, _git, _landed, _merge_title, _run, _view  # noqa: F401 re-export: importers and tests name it through pr_ops
from .pr_checkruns import CiReadError  # noqa: F401 re-export: the gate and the tests name it from pr_ops
from .pr_checks import (
    CI_OFF_NOTE,
    HEAD_BEHIND_TEXT,
    CiRed,  # noqa: F401 re-export: importers and tests name it through pr_ops
    FindingsFound,
    _checks_gate,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _checks_wait,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _ci_failed,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _ci_runs,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _failing,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _findings_gate,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _gate_kw,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _gates_gate,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _has_origin,
    _head_recheck,
    _head_runs,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _pr_checks,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _red_ci_line,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _red_entry,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _red_gate,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _settles_alone,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _squash_forbidden,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _tail,  # noqa: F401 re-export: importers and tests name it through pr_ops
    checks_timeout,
    ci_off,
)
from .pr_findings_brief import write_brief  # noqa: F401 re-export: importers and tests name it through pr_ops
from .pr_land import (
    _back,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _clean_repo,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _cleanup,
    _dependabot_prs,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _green,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _landed_step,
    _local_merge,
    _local_merge_repo,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _merge_green,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _nested_clean,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _prune_note,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _prune_origin,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _red,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _reset_back,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _skip_note,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _squash_commit,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _sweep,
    _sweep_ff,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _sweep_lines,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _to_release_branch,  # noqa: F401 re-export: importers and tests name it through pr_ops
    _wt_clean,  # noqa: F401 re-export: importers and tests name it through pr_ops
)
from .pr_ready import ready_text
from .pr_release import (
    _PIN,
    _SEMVER,
    LEVELS,
    _already_released,
    _bump,
    _ensure_tag,
    _github_release,
    _goal_version,
    _hook,
    _merged_sha,
    _plan_bump,
    _release,
    _release_level,
    _release_ref,
    _rewrite_pins,
    _uses_workspace_version,
    _ver,
    _version_bump,
)
from .pr_wait import QueuedWatch, SystemClock, checks_read, ci_wait, head_read, mergeable_polled, mergeable_read, poll, queued_unstarted  # noqa: F401 re-export: importers and tests name it through pr_ops
from .run import Run
from .slow_suite import REASON
from .stagedir import stage_root
from .steps_finaltest import record_flake, rerun_cmd, test_files  # noqa: F401 re-export: importers and tests name it through pr_ops
from .util import TOOLS, paths, read_jsonl  # noqa: F401 re-export: importers and tests name it through pr_ops

# Re-exports: pr_ops keeps the shared git/gh helpers, the release names and the module handles under their old names;
# tests patch and import them through pr_ops (gitx.run, GIT_SAFE_ENV, the pr_base and pr_release names).
__all__ = [
    "GIT_SAFE_ENV",
    "LEVELS",
    "TITLE_RE",
    "_PIN",
    "_SEMVER",
    "_already_released",
    "_bump",
    "_ensure_tag",
    "_git",
    "_github_release",
    "_goal_version",
    "_hook",
    "_landed",
    "_merge_title",
    "_merged_sha",
    "_plan_bump",
    "_release_level",
    "_release_ref",
    "_rewrite_pins",
    "_uses_workspace_version",
    "_ver",
    "_view",
    "gitx",
]


def _ends(text):
    """TEXT whole, or its first PUSH_ERR_HEAD and last PUSH_ERR_TAIL chars: the cause is often at the start (hook, auth), the verdict at the end."""
    text = re.sub(r"://[^/@\s]+@", "://***@", text)  # no credentials in a report
    if len(text) <= PUSH_ERR_HEAD + PUSH_ERR_TAIL:
        return text
    return f"{text[:PUSH_ERR_HEAD]} [...] {text[-PUSH_ERR_TAIL:]}"


def _pushed(repo, br):
    r = pr_base._git(repo, "-c", pr_mode.GH_CRED, "push", "-u", "origin", br, timeout=GIT_NETWORK_TIMEOUT_S)
    if r.returncode:
        raise Blocked(f"push of {br} failed: {_ends((r.stderr or r.stdout).strip())}")


def _pr_title(a_dir, stage, br):
    """-> PR title: the squash title the stage will land with (the `pr-title:` line of TASKS.md, else the chore(stage) goal title); the branch when the stage has no TASKS.md."""
    if not os.path.isfile(os.path.join(a_dir, WORK_DIR, stage, TASKS_FILE)):
        return br
    return pr_base._merge_title(a_dir, stage, br)


def _open_pr(a_dir, repo, cfg, stage, br):
    """-> note. Reuses an open PR of the branch; creates none while the branch has no commit beyond the release branch."""
    r = pr_base._run(["gh", "pr", "list", "--head", br, "--state", "open", "--json", "number,url"], repo)
    if r.returncode:
        raise Blocked(f"gh pr list failed: {r.stderr.strip()[-300:]}")
    try:
        found = json.loads(r.stdout or "[]")
    except ValueError:
        found = []
    if found:
        return f"PR #{found[0]['number']} reused"
    rel = release_branch(repo, cfg)
    base = (
        f"origin/{rel}" if pr_base._git(repo, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{rel}").returncode == 0 else rel
    )  # the remote head, not a stale local one
    ahead = pr_base._git(repo, "rev-list", "--count", f"{base}..{br}")
    if ahead.returncode == 0 and ahead.stdout.strip() == "0":
        return "no commit beyond the release branch yet: the PR opens at the next push"
    title = _pr_title(a_dir, stage, br)
    body = pr_body.build(a_dir, stage)
    r = pr_base._run(["gh", "pr", "create", "--draft", "--base", rel, "--head", br, "--title", title, "--body", body], repo)
    if r.returncode:
        raise Blocked(f"gh pr create failed: {(r.stderr or r.stdout).strip()[-300:]}")
    return f"PR opened: {r.stdout.strip().splitlines()[-1] if r.stdout.strip() else br}"


def stage_pr_merged(repo, br) -> bool:
    """-> True when the newest PR of branch BR is MERGED and covers the branch tip (no commit pushed after it). No gh, no PR, an open newer PR or a bad reply is False: the run then goes on as before."""
    try:
        r = pr_base._run(["gh", "pr", "list", "--head", br, "--state", "all", "--json", "state,headRefOid,createdAt"], repo)
    except pr_base.Blocked:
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
    """-> False when branch BR (local, else origin) has a tip that differs from OID: new commits came after the merge. An unknown branch or OID is True (nothing to compare)."""
    if not oid:
        return True
    try:
        for ref in (br, f"origin/{br}"):
            t = pr_base._git(repo, "rev-parse", "--verify", "-q", ref)
            if t.returncode == 0 and t.stdout.strip():
                return t.stdout.strip() == oid
    except pr_base.Blocked:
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
    cur = pr_base._run(["gh", "pr", "view", br, "--json", "body", "--jq", ".body"], repo)
    if cur.returncode:
        return
    pr_base._run(["gh", "pr", "edit", br, "--body", f"{cur.stdout.rstrip()}\n\n{note}"], repo)


def _refresh_body(a_dir, repo, cfg, stage, br) -> None:
    """Edit the PR body of BR to the generated one (pr_body.build, CI-off note kept). Best effort: a failed edit or read changes nothing."""
    body = pr_body.build(a_dir, stage) + (f"\n\n{CI_OFF_NOTE}" if ci_off(cfg) else "")
    try:
        pr_base._run(["gh", "pr", "edit", br, "--body", body], repo)
    except pr_base.Blocked:
        return


def lock_drift_note(repo, runner=None) -> str:
    """-> '; warning: ...' when `scripts/dev.sh lockcheck` exits 1 in REPO (the venv differs from uv.lock), else ''. Never blocks: exit 2+ or a repo without the script stays silent. `runner(args, cwd)` -> returncode holder, default pr_base._run."""
    if not os.path.exists(os.path.join(repo, LOCK_CHECK_ARGS[0])):  # a project without the dev script has no venv to compare
        return ""
    run_cmd = runner or pr_base._run
    try:
        rc = run_cmd(list(LOCK_CHECK_ARGS), repo).returncode
    except (pr_base.Blocked, OSError):  # a timeout or a missing exec bit: the warning is advisory, pr-ready goes on
        return ""
    return f"; warning: {LOCK_DRIFT_MSG}" if rc == 1 else ""


def _ready(repo, cfg, br, a_dir=None, stage=None):
    """Mark the PR of BR ready (the fresh body goes on first) -> note. The CI wait is pr_ready.ready_text's."""
    if a_dir is not None:  # the fresh body goes on before the PR is marked ready
        _refresh_body(a_dir, repo, cfg, stage, br)
    r = pr_base._run(["gh", "pr", "ready", br], repo)
    note = "marked ready"
    if r.returncode:
        if pr_base._view(repo, br, "isDraft") is not False:
            raise Blocked(f"gh pr ready failed and the PR of {br} is still a draft: {(r.stderr or r.stdout).strip()[-200:]}")
        note = "already ready"
    return note + lock_drift_note(repo)


def _idle(repo, cfg, br):
    """True when the main repo has no PR work: nested repos exist, the stage branch is missing or has no commit beyond the release branch, and no PR is open."""
    if not worktree.nested_repos(repo):
        return False
    if pr_base._git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{br}").returncode:
        return True
    ahead = pr_base._git(repo, "rev-list", "--count", f"{release_branch(repo, cfg)}..{br}")
    return ahead.returncode == 0 and ahead.stdout.strip() == "0" and pr_base._view(repo, br, "state") not in ("OPEN", "MERGED")


def _empty(repo, cfg, br):
    """True when the stage branch is missing or has no commit beyond the release branch and no PR of it is open or merged."""
    if pr_base._git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{br}").returncode == 0:
        ahead = pr_base._git(repo, "rev-list", "--count", f"{release_branch(repo, cfg)}..{br}")
        if ahead.returncode or ahead.stdout.strip() != "0":
            return False
    return pr_base._view(repo, br, "state") not in ("OPEN", "MERGED")


def _nested_unlanded(repo, cfg, br, sep=""):
    """-> '' when every nested repo holding the stage branch has it in its release branch, else raises Blocked naming the repos; returns `sep` + note when all landed."""
    bad = []
    for n in worktree.nested_repos(repo):
        sub = os.path.join(repo, n)
        if pr_base._git(sub, "rev-parse", "--verify", "-q", f"refs/heads/{br}").returncode:
            continue
        why = pr_base._landed(sub, release_branch(sub, cfg), br, False)
        if why:
            bad.append(f"{n}: {why}")
    if bad:
        raise Blocked("nested repo with stage work not in its release branch (run local-merge or merge by hand, then skip master-merged): " + "; ".join(bad))
    return ""


def _merge_args(br, title, body, sha) -> list:
    """The gh pr merge command; --match-head-commit makes GitHub refuse the merge when the head is no longer the sha that was re-checked."""
    return ["gh", "pr", "merge", br, "--squash", "--delete-branch", "--subject", title, "--body", body, "--match-head-commit", sha]


def _merge(a_dir, repo, cfg, stage, br, clock=SystemClock):
    """-> note. Polls an UNKNOWN mergeability and pending checks (pr_checks_timeout), then squash-merges the stage PR once it is open, ready, mergeable and its checks and alerts are green on the head it merges; anything else is BLOCKED (the lead merges by hand)."""
    state = pr_base._view(repo, br, "state")
    if state == "MERGED":
        return "PR already merged"
    if state != "OPEN" and pr_base._landed(repo, release_branch(repo, cfg), br, False) == "":
        return f"{br} adds nothing to {release_branch(repo, cfg)}: nothing to merge"
    if state != "OPEN":
        raise Blocked(f"no open PR for {br} (state: {state}): merge by hand, then skip master-merged")
    _mergeable_gate(repo, cfg, br, clock)
    sha = _head_recheck(repo, cfg, br, clock)
    title = pr_base._merge_title(a_dir, stage, br)
    body = _merge_body(cfg, stage)
    args = _merge_args(br, title, body, sha)
    r = pr_base._run(args, repo, 300)
    if r.returncode and HEAD_BEHIND_TEXT in (r.stderr + r.stdout).lower():
        r = _update_and_retry(repo, cfg, br, clock, lambda: _head_recheck(repo, cfg, br, clock), lambda new_sha: _merge_args(br, title, body, new_sha), r)
    if r.returncode:
        if pr_base._view(repo, br, "state") == "MERGED":  # merged remotely; only the local branch cleanup failed
            return f"PR squash-merged: {title} (local cleanup failed: {(r.stderr or r.stdout).strip()[-200:]})"
        raise Blocked(f"gh pr merge failed: {(r.stderr or r.stdout).strip()[-300:]}")
    return _merged_text(cfg, title)


def _update_and_retry(repo, cfg, br, clock, recheck, make_args, first):
    """-> the second merge result. A refusal because the head is behind its base gets one `gh pr update-branch`, a wait until the head sha moves, the re-check (`recheck`) on the new head, then one retry pinned to that head (`make_args`); a second failure raises Blocked with both outputs."""
    behind = (first.stderr or first.stdout).strip()[-300:]
    before = pr_base._view(repo, br, "headRefOid")
    pr_base._run(["gh", "pr", "update-branch", br], repo, 300)
    new_sha = poll(lambda: head_read(repo, br, before), checks_timeout(cfg), clock, what=f"head of {br}")
    if new_sha is None:
        raise Blocked(f"the head of {br} did not move after update-branch: merge by hand, then skip master-merged")
    new_sha = recheck()
    again = pr_base._run(make_args(new_sha), repo, 300)
    if again.returncode:
        raise Blocked(f"gh pr merge failed (head behind), then again after update-branch: {behind} / {(again.stderr or again.stdout).strip()[-300:]}")
    return again


def _mergeable_gate(repo, cfg, br, clock):
    """Raise Blocked unless the open PR BR is not a draft and reports MERGEABLE (polls an UNKNOWN mergeability first)."""
    if pr_base._view(repo, br, "isDraft") is not False:
        raise Blocked(f"the PR of {br} is still a draft")
    mergeable = mergeable_polled(repo, br, checks_timeout(cfg), clock)
    note = ""
    if mergeable == "CONFLICTING":
        note = _update_conflicting(repo, cfg, br, clock)
        mergeable = mergeable_polled(repo, br, checks_timeout(cfg), clock)
    if mergeable != "MERGEABLE":
        raise Blocked(f"the PR of {br} is {mergeable or 'of unknown mergeability'}: resolve it by hand, then skip master-merged{note}")


def _update_conflicting(repo, cfg, br, clock) -> str:
    """-> a note with the output of one `gh pr update-branch` on the CONFLICTING PR BR, once its head moved. Raises Blocked (resolve by hand) when the update fails or the head does not move."""
    before = pr_base._view(repo, br, "headRefOid")
    r = pr_base._run(["gh", "pr", "update-branch", br], repo, 300)
    out = (r.stderr or r.stdout).strip()[-300:] or "no output"
    by_hand = f"the PR of {br} is CONFLICTING: resolve it by hand, then skip master-merged (gh pr update-branch: {out})"
    if r.returncode:
        raise Blocked(by_hand)
    if poll(lambda: head_read(repo, br, before), checks_timeout(cfg), clock, what=f"head of {br}") is None:
        raise Blocked(f"{by_hand}; the head of {br} did not move after update-branch")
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
        what in ("open", "push", "ready", "merge") and not _has_origin(repo) and (what != "merge" or pr_base._view(repo, br, "state") not in ("OPEN", "MERGED"))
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
    """The merge step text: the squash-merge plus the nested repos the stage left unlanded."""
    return _merge(a_dir, repo, cfg, stage, br) + _nested_unlanded(repo, cfg, br, "; ")


def _open_and_note(a_dir, repo, cfg, stage, br) -> str:
    """Open the stage PR, then add the skipped checks and timed-out skips to its body -> the open note."""
    opened = _open_pr(a_dir, repo, cfg, stage, br)
    if note := "\n".join(x for x in (web_note(a_dir, stage), skipped_notes(a_dir, stage), CI_OFF_NOTE if ci_off(cfg) else "") if x):
        append_body(repo, br, note)  # the skipped browser check and timed-out skips must show in the PR, never silent
    return opened


def _pr_step(what, a_dir, repo, cfg, stage, br, final=False, rnd=1):
    """open/push/ready/merge -> the report text (raises Blocked; FindingsFound for new alerts of ready)."""
    if note := _no_push_note(what, repo, cfg, br):
        return note
    if what == "merge" and pr_base._view(repo, br, "state") == "MERGED":  # a re-run: --delete-branch removed the branch, nothing to push
        return _merge_step(a_dir, repo, cfg, stage, br)
    if what == "merge" and _idle(repo, cfg, br):  # stage work only in nested repos: no PR to merge
        return f"{br} adds nothing to the main repo release branch" + _nested_unlanded(repo, cfg, br, "; ")
    _pushed(repo, br)  # the push goes first: the local gates of pr-ready run beside the CI wait, after it
    if what == "merge":
        return _merge_step(a_dir, repo, cfg, stage, br)
    if what == "ready":
        ready = ready_text(
            a_dir,
            repo,
            cfg,
            stage,
            br,
            final,
            rnd,
            open_and_note=lambda: _open_and_note(a_dir, repo, cfg, stage, br),
            mark_ready=lambda: _ready(repo, cfg, br, a_dir, stage),
        )
        return f"pushed {br}; {ready}"
    return _open_pr(a_dir, repo, cfg, stage, br)


def run(what, a_dir, stage, name, final=False, rnd=1) -> tuple[str, str]:
    """-> (verdict, text)."""
    a = Run(dir=a_dir, stage=stage)
    cfg = project(a_dir)
    repo = repo_path(a.dir)
    br = pr_mode.branch(a, name)
    try:
        if what == "sweep":
            return DONE, _sweep(repo, cfg)
        if what == "local-merge":
            return DONE, _local_merge(a, cfg, br, name)
        if what == "landed":
            return DONE, _landed_step(a, repo, cfg, br)
        if what in ("cleanup", "merge") and (old := pr_mode.git_too_old(repo)):
            raise Blocked(f"{old}: `git merge-tree --write-tree` is missing, so the landed-check cannot run; upgrade git, then retry")
        if what == "cleanup":
            return DONE, _cleanup(a, repo, cfg, br)
        if what == "version-bump":
            return DONE, _version_bump(a_dir, repo, cfg, stage, br)
        if what == "release":
            pr = pr_mode.pr_active(a)
            if not pr and pr_mode.has_origin(a):
                raise Blocked(
                    "release needs the PR flow: this repo has an `origin` but the PR flow is off (run `gh auth login`, check `gh auth status`, and make sure pipeline.json does not set pr to false), then retry release"
                )
            return DONE, _release(a_dir, repo, cfg, stage, br, pr)
        return DONE, _pr_step(what, a_dir, repo, cfg, stage, br, final, rnd)
    except FindingsFound as e:
        return FAIL, str(e)
    except Blocked as e:
        return BLOCKED, str(e)


def sweep_before_branch(a) -> str:
    """Run the sweep on the release branch before the work branch is created. -> '' (always; red or pending PRs are no failure, a failed sweep only warns)."""
    if not pr_mode.sweep_active(a):
        return ""
    v, text = run("sweep", a.dir, getattr(a, "stage", None) or pr_mode._sweep_name(a), pr_mode._sweep_name(a))
    print(f"== deps-sweep {v}\n{text}")
    return ""
