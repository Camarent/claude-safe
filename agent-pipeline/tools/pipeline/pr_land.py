"""Local merge, branch cleanup and the sweep of a stage branch into the release branch, with the dependabot sweep."""

import json
import os
import subprocess
import sys

import commit  # tools-dir module, loaded with this one: before any land step replaces the files

from . import cleanup, pr_base, pr_mode, shared_lists, worktree_base
from .configuration import (
    CI_DENIED_MSG,
    GIT_LONG_TIMEOUT_S,
    GIT_NETWORK_TIMEOUT_S,
    MASTER_MERGED_STEP,
    WORK_DIR,
    release_branch,
    repo_path,
)
from .pr_base import (
    BlockedError,
)
from .pr_checks import (
    ci_runs,
    has_origin,
)
from .run import Run
from .util import TOOLS


def _wt_clean(a) -> None:
    """Run wt.py clean for the stage's job worktrees (before the branch cleanup: it force-deletes the job branches)."""
    w = pr_base.run([sys.executable, "-I", os.path.join(TOOLS, "wt.py"), "clean", "--stage", a.stage, "--dir", a.dir], a.dir, 300)
    if w.returncode:
        raise BlockedError(f"wt.py clean failed: {(w.stderr or w.stdout).strip()[-300:]}")


def _nested_clean(a, repo, cfg, br) -> str:
    """Clean BR in the local-only nested repos of REPO that hold it (no PR, no remote steps) -> note text, "" when none."""
    res = ""
    for n in worktree_base.nested_repos(repo):
        sub = os.path.join(repo, n)
        if pr_base.git(sub, "rev-parse", "--verify", "-q", f"refs/heads/{br}").returncode:
            continue
        try:
            res += f"; [{n}] " + _clean_repo(a, sub, cfg, br, False)
        except BlockedError as e:
            raise BlockedError(f"nested repo {n}: {e}") from None
    return res


def _prune_note(a_dir) -> str:
    """Delete the merged orphan job/* branches of earlier stages; name the unmerged ones -> note text, "" when none."""
    pruned, unmerged = cleanup.prune_branches(a_dir)
    res = ""
    if pruned:
        res += "; pruned job branches: " + ", ".join(b for b, _into in pruned)
    if unmerged:
        res += "; kept unmerged: " + ", ".join(unmerged)
    return res


def branch_cleanup(a, repo, cfg, br) -> str:
    if pr_base.git(repo, "rev-parse", "--git-dir").returncode:
        return "no git repo: nothing to clean"
    exists = pr_base.git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{br}").returncode == 0
    if (
        exists and br != (rel := release_branch(repo, cfg)) and (why := pr_base.landed(repo, rel, br, has_origin(repo)))
    ):  # before wt.py clean: it force-deletes the job branches
        raise BlockedError(why)
    if cfg.get("worktrees"):
        _wt_clean(a)
    res = _clean_repo(a, repo, cfg, br, True)
    res += _nested_clean(a, repo, cfg, br)
    return res + _prune_note(a.dir)


def _to_release_branch(repo, rel, cur) -> str | None:
    """Switch to the release branch (or create it from origin) -> note or None."""
    if cur == rel:
        return None
    if pr_base.git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{rel}").returncode == 0:
        r = pr_base.git(repo, "switch", rel)
        if r.returncode:
            raise BlockedError(f"cannot switch to {rel}: {r.stderr.strip()[-200:]}")
        return f"on {rel}"
    if pr_base.git(repo, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{rel}").returncode == 0:  # no local release branch yet: create it from origin
        r = pr_base.git(repo, "switch", "-c", rel, f"origin/{rel}")
        if r.returncode:
            raise BlockedError(f"cannot create {rel} from origin/{rel}: {r.stderr.strip()[-200:]}")
        return f"created {rel} from origin/{rel}"
    return None


def _prune_origin(repo, br, rel) -> list[str]:
    """Delete origin/br, fetch --prune, fast-forward the release branch -> notes."""
    out = []
    if pr_base.git(repo, "ls-remote", "--exit-code", "--heads", "origin", br).returncode == 0:
        r = pr_base.git(repo, "-c", pr_mode.GH_CRED, "push", "origin", "--delete", br, timeout=GIT_LONG_TIMEOUT_S)
        if r.returncode:
            raise BlockedError(f"origin/{br} not deleted: {r.stderr.strip()[-200:]}")
        out.append(f"deleted origin/{br}")
    r = pr_base.git(repo, "-c", pr_mode.GH_CRED, "fetch", "--prune", "origin", timeout=GIT_NETWORK_TIMEOUT_S)
    out.append("fetched" if r.returncode == 0 else f"fetch failed: {r.stderr.strip()[-120:]}")
    if pr_base.git(repo, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{rel}").returncode == 0:
        r = pr_base.git(repo, "merge", "--ff-only", f"origin/{rel}")
        out.append(f"{rel} fast-forwarded" if r.returncode == 0 else f"{rel} not fast-forwarded: {r.stderr.strip()[-120:]}")
    return out


def _clean_repo(a, repo, cfg, br, main) -> str:
    rel, out = release_branch(repo, cfg), []
    exists = pr_base.git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{br}").returncode == 0
    if exists and br != rel and (why := pr_base.landed(repo, rel, br, main and has_origin(repo))):
        raise BlockedError(why)
    cur = pr_base.git(repo, "symbolic-ref", "--short", "-q", "HEAD").stdout.strip()
    if note := _to_release_branch(repo, rel, cur):
        out.append(note)
    if exists and br != rel:
        r = pr_base.git(repo, "branch", "-D", br)
        if r.returncode:
            raise BlockedError(f"could not delete {br}: {r.stderr.strip()[-200:]}")
        out.append(f"deleted {br}")
    if main and pr_mode.has_origin(Run(dir=a.dir)):
        out += _prune_origin(repo, br, rel)
    pr_base.git(repo, "worktree", "prune")
    return "; ".join(out) or "already clean"


def _squash_commit(repo, name, br, a_dir) -> tuple[subprocess.CompletedProcess, str]:
    """Commit the staged squash with the commit.py message rules -> (completed process, subject).

    In process, git only: the squash may have replaced the tool files of the running session."""
    subject = f"chore({name.split('/phases/')[0].split('/')[-1]}): squash stage branch {br}"  # area has no slash
    sf = os.path.join(a_dir, WORK_DIR, name, "SUBJECT")
    if os.path.isfile(sf):
        with open(sf, encoding="utf-8") as f:
            subject = next((x.strip() for x in f if x.strip()), "") or subject
    try:
        msg = commit.message(subject, workspace=a_dir)
    except ValueError as e:
        return subprocess.CompletedProcess([], 2, "", str(e)), subject
    return pr_base.git(repo, "commit", "-m", msg), subject


def _back(repo, was, rel) -> None:
    """Return to the branch the user was on after a failed local merge."""
    if was and was != rel:
        pr_base.git(repo, "switch", was)


def _reset_back(repo, was, rel) -> None:
    """Undo a failed squash (reset --merge) and return to the branch the user was on."""
    pr_base.git(repo, "reset", "--merge")
    _back(repo, was, rel)


def _skip_note(repo, rel, br) -> str:
    """-> why BR needs no local merge into REL (no such branch, or it adds nothing), else ""."""
    if pr_base.git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{br}").returncode:
        return f"no branch {br}: skipped"
    if br == rel or pr_base.landed(repo, rel, br, False) == "":
        return f"{br} adds nothing to {rel}: already merged"
    return ""


def _local_merge_repo(repo, cfg, br, name, a_dir) -> str:
    rel = release_branch(repo, cfg)
    if note := _skip_note(repo, rel, br):
        return note
    # untracked files count too (a squash can overwrite them), except the pipeline's own folders
    if pr_base.git(repo, "status", "--porcelain", "--", ".", ":(exclude).work", ":(exclude).wt", ":(exclude).audits").stdout.strip():
        raise BlockedError("working tree is dirty: commit or stash first")
    was = pr_base.git(repo, "branch", "--show-current").stdout.strip()
    r = pr_base.git(repo, "switch", rel)
    if r.returncode:
        raise BlockedError(f"cannot switch to {rel}: {r.stderr.strip()[-200:]}")
    # the repo stays on `rel` after a good merge (loud note below); a failed one goes back to where the user was
    r = pr_base.git(repo, "merge", "--squash", br)
    if r.returncode and not shared_lists.resolve(repo):
        files = pr_base.git(repo, "diff", "--name-only", "--diff-filter=U").stdout.split()
        _reset_back(repo, was, rel)
        raise BlockedError(f"conflict squashing {br} into {rel}; files: {', '.join(files) or r.stdout.strip()[-200:]}")
    if pr_base.git(repo, "diff", "--cached", "--quiet").returncode == 0:
        return f"{br} brings no change to {rel}: already merged"
    c, subject = _squash_commit(repo, name, br, a_dir)
    if c.returncode:
        _reset_back(repo, was, rel)
        raise BlockedError(f"commit failed: {(c.stderr or c.stdout).strip()[-300:]}")
    note = f" NOTE: the checkout is now on `{rel}`, you were on `{was}`" if was and was != rel else ""
    return f"squashed {br} into {rel}: {subject}.{note}"


def landed_step(a, repo, cfg, br) -> str:
    """landed: DONE when every local-only repo (main repo without PR flow, nested repos) holds BR's work in its release branch; else BLOCKED with the lead's ask."""
    bad = []
    if pr_mode.direct_flow(a) and _skip_note(repo, release_branch(repo, cfg), br) == "":
        bad.append("main repo")
    for n in worktree_base.nested_repos(repo):
        sub = os.path.join(repo, n)
        if _skip_note(sub, release_branch(sub, cfg), br) == "":
            bad.append(n)
    if bad:
        raise BlockedError(
            f"{br} has work that is not in its release branch in {', '.join(bad)}: run `local-merge` or merge by hand, then skip {MASTER_MERGED_STEP}"
        )
    return f"{br} is in the release branch of every local-only repo"


def local_merge(a, cfg, br, name) -> str:
    repo = repo_path(a.dir)
    out = []
    if pr_mode.direct_flow(a):  # no origin, or `"pr": false`; a repo with an origin waits for the PR flow, however gh auth looks right now
        try:
            out.append(_local_merge_repo(repo, cfg, br, name, a.dir))
        except BlockedError as e:
            raise BlockedError(f"main repo: {e}") from None
    for n in worktree_base.nested_repos(repo):
        try:
            out.append(f"[{n}] " + _local_merge_repo(os.path.join(repo, n), cfg, br, name, a.dir))
        except BlockedError as e:
            raise BlockedError(f"repo {n}: {e}") from None
    return "; ".join(out) or "no local-only repo"


def _green(rollup) -> bool:
    """All checks finished and passing; an empty rollup is not green."""
    if not rollup:
        return False
    return all((c.get("status") in (None, "COMPLETED")) and (c.get("conclusion") or c.get("state")) in ("SUCCESS", "NEUTRAL", "SKIPPED") for c in rollup)


def rollup_red(rollup) -> bool:
    return any((c.get("conclusion") or c.get("state")) in ("FAILURE", "ERROR", "CANCELLED", "TIMED_OUT", "STARTUP_FAILURE", "ACTION_REQUIRED") for c in rollup)


def _merge_green(repo, p) -> tuple[int, int, str]:
    """Squash-merge one green Dependabot PR -> (merged, failed, line)."""
    n, title = p.get("number"), p.get("title", "")
    m = pr_base.run(["gh", "pr", "merge", str(n), "--squash", "--delete-branch"], repo, 300)
    if m.returncode == 0:
        return 1, 0, f"#{n} merged: {title}"
    return 0, 1, f"#{n} skipped (merge failed: {(m.stderr or m.stdout).strip()[-120:]}): {title}"


def _sweep_ff(repo, rel) -> str:
    """Fetch and fast-forward the release branch -> note ("" when nothing to say)."""
    f = pr_base.git(repo, "-c", pr_mode.GH_CRED, "fetch", "--prune", "origin", timeout=GIT_NETWORK_TIMEOUT_S)
    if f.returncode:
        return "fetch failed: " + f.stderr.strip()[-120:]
    if pr_base.git(repo, "rev-parse", "--verify", "-q", f"refs/remotes/origin/{rel}").returncode:
        return ""
    cur = pr_base.git(repo, "symbolic-ref", "--short", "-q", "HEAD").stdout.strip()
    if cur == rel:
        u = pr_base.git(repo, "merge", "--ff-only", f"origin/{rel}")
    elif pr_base.git(repo, "rev-parse", "--verify", "-q", f"refs/heads/{rel}").returncode == 0:
        u = pr_base.git(repo, "fetch", ".", f"origin/{rel}:{rel}")
    else:
        return ""
    return f"{rel} fast-forwarded" if u.returncode == 0 else f"{rel} not fast-forwarded: {u.stderr.strip()[-120:]}"


def _dependabot_prs(repo, r, token_gap) -> list:
    """Parse the gh pr list reply R; with TOKEN_GAP the checks of each head come from its workflow runs."""
    if r.returncode:
        raise BlockedError(f"gh pr list failed: {r.stderr.strip()[-300:]}")
    try:
        prs = json.loads(r.stdout or "[]")
    except ValueError:
        prs = []
    if token_gap:
        for p in prs:
            p["statusCheckRollup"] = ci_runs(repo, p.get("headRefOid"))
    return prs


def _sweep_lines(repo, prs) -> tuple[list[str], int, int, int, int]:
    """Merge each green Dependabot PR, name the red and pending ones -> (lines, merged, red, pending, failed)."""
    lines, merged, red, pending, failed = [], 0, 0, 0, 0
    for p in prs:
        n, title, roll = p.get("number"), p.get("title", ""), p.get("statusCheckRollup") or []
        if _green(roll):
            ok, bad, line = _merge_green(repo, p)
            merged, failed = merged + ok, failed + bad
            lines.append(line)
        elif rollup_red(roll):
            red += 1
            lines.append(f"#{n} skipped red: {title}")
        else:
            pending += 1
            lines.append(f"#{n} skipped pending: {title}")
    return lines, merged, red, pending, failed


def sweep(repo, cfg) -> str:
    rel = release_branch(repo, cfg)
    listing = ["gh", "pr", "list", "--author", "app/dependabot", "--state", "open", "--json"]
    r = pr_base.run([*listing, "number,title,statusCheckRollup"], repo)
    token_gap = bool(r.returncode) and CI_DENIED_MSG in r.stdout + r.stderr
    if token_gap:  # the token cannot read check runs: list without them and read the workflow runs of each head
        r = pr_base.run([*listing, "number,title,headRefOid"], repo)
    prs = _dependabot_prs(repo, r, token_gap)
    lines, merged, red, pending, failed = _sweep_lines(repo, prs)
    ff = _sweep_ff(repo, rel)
    counts = f"{len(prs)} Dependabot PR(s), {merged} merged, {red} skipped red, {pending} skipped pending" + (f", {failed} merge failed" if failed else "")
    lines.append(f"summary: {counts}" + (f"; {ff}" if ff else ""))
    return "\n".join(lines)
