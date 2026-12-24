"""Job worktree merge side: commit, merge, remove and the cleanup of a finished job. The merged and review markers and the dirty checks live in worktree_marks. Split from worktree.py; pipeline.worktree re-exports every name."""

import contextlib
import json
import os
import pathlib
import shutil

from . import commit_subject, gitx, util
from .configuration import (
    DONE,
    EV_FORCED_REMOVE,
    EV_MAIN_RESTORED,
    EV_REPORT,
    FORCED_WHY_MAX,
    GIT_LONG_TIMEOUT_S,
    JOB_DIFF_MAX_CHARS,
    LINK_BASE_FILE,
    METRICS_LOG,
    ORCH_LOG,
    SCRIPT,
    STAGE_LOCK,
    WORK_DIR,
    work_branch,
)
from .plan_files import paths_in
from .preflight import mode_lines
from .worktree_base import LINK, _base_branch, _manifest_lock, _write_manifest, git, layout, live_job, nested_repos, read_manifest
from .worktree_marks import (
    _GIT_VERSION as _GIT_VERSION,
)
from .worktree_marks import (
    MERGED_LEGACY as MERGED_LEGACY,
)
from .worktree_marks import (
    MERGED_MARKER as MERGED_MARKER,
)
from .worktree_marks import (
    MERGED_MIN_SHA as MERGED_MIN_SHA,
)
from .worktree_marks import (
    PIPELINE_DIRS as PIPELINE_DIRS,
)
from .worktree_marks import (
    Blocked as Blocked,
)
from .worktree_marks import (
    _base_deleted_all as _base_deleted_all,
)
from .worktree_marks import (
    _dirty as _dirty,
)
from .worktree_marks import (
    _git_version as _git_version,
)
from .worktree_marks import (
    _job_heads as _job_heads,
)
from .worktree_marks import (
    _job_tip as _job_tip,
)
from .worktree_marks import (
    _names_repo as _names_repo,
)
from .worktree_marks import (
    _need_merge_tree as _need_merge_tree,
)
from .worktree_marks import (
    _parts as _parts,
)
from .worktree_marks import (
    _plan_paths as _plan_paths,
)
from .worktree_marks import (
    _same_head as _same_head,
)
from .worktree_marks import (
    _unmerged as _unmerged,
)
from .worktree_marks import (
    _untracked_skipped as _untracked_skipped,
)
from .worktree_marks import (
    dirty_report as dirty_report,
)
from .worktree_marks import (
    is_merged as is_merged,
)
from .worktree_marks import (
    list_wt as list_wt,
)
from .worktree_marks import (
    mark_merged as mark_merged,
)
from .worktree_marks import (
    marked_merged as marked_merged,
)
from .worktree_marks import (
    marker_state as marker_state,
)
from .worktree_marks import (
    review_begin as review_begin,
)
from .worktree_marks import (
    review_marker as review_marker,
)
from .worktree_marks import (
    review_pending as review_pending,
)
from .worktree_marks import (
    review_reset as review_reset,
)
from .worktree_marks import (
    touched_nested as touched_nested,
)


def skip_blocker(a_dir, stage, task) -> str:
    """Why skipping `task` would strand its work: uncommitted changes in its job worktree, or job commits the work branch lacks (`_unmerged`). "" when safe or when the task has no live job worktree. `wt.py merge` lands the work first."""
    if not live_job(a_dir, stage, task):
        return ""
    _cfg, branch, parts = _parts(a_dir, stage, task)
    want = work_branch(_cfg, stage)
    for _rel, r, w in parts:
        why = _unmerged(r, branch, want, w)
        if why:
            return why
    return ""


def adds_no_content(r, target, branch) -> bool:
    """True when `target` already holds every file change of `branch`: each file in `target...branch` has the same blob in both (a file missing on one side counts as its own value). False as soon as one such file differs, e.g. a file the branch changed that `target` lacks."""
    # -z: names come raw, NUL-separated; without it git quotes non-ASCII names and rev-parse misses them
    # --no-renames: a rename would list only the new name, hiding that the old name is still in target
    for name in git(r, "diff", "-z", "--no-renames", "--name-only", f"{target}...{branch}", check=False).split("\0"):
        if not name:
            continue
        in_branch = git(r, "rev-parse", "--verify", "--quiet", f"{branch}:{name}", check=False)
        in_target = git(r, "rev-parse", "--verify", "--quiet", f"{target}:{name}", check=False)
        if in_branch != in_target:
            return False
    return True


def empty_job(a_dir, stage, task, by_commits=False) -> bool:
    """True when a task's job worktrees hold nothing the stage branch lacks: no uncommitted changes, and in every repo `adds_no_content` holds against the stage branch. False when a branch is missing (no proof) or there is no live worktree. `by_commits`: the job is empty only when it has no commit ahead of the stage branch (a squash-merged job is not empty then; `refresh` needs that to mark it merged)."""
    cfg, branch, parts = _parts(a_dir, stage, task)
    if not parts:
        return False
    want = work_branch(cfg, stage)
    for _rel, r, w in parts:
        if _dirty(w, r) or not git(r, "rev-parse", "--verify", "--quiet", branch, check=False):
            return False
        base = _base_branch(r, want)
        if by_commits:
            if git(r, "rev-list", "--count", f"{base}..{branch}") != "0":
                return False
        elif not adds_no_content(r, base, branch):
            return False
    return True


def settled_job(a_dir, stage, task) -> bool:
    """True when nothing of the task's job worktrees is left to merge: its content already in the stage branch (`is_merged`, also after a red merge gate left the branch behind) or hand-merged (`marked_merged`), or empty (`empty_job`). A job with no commit of its own is settled only after a DONE report of its task (the report scan in this function), so a job never dispatched keeps its worktree. A done task like this needs no merge: its worktree may go."""
    if empty_job(a_dir, stage, task, by_commits=True):
        log = util.read_jsonl(os.path.join(a_dir, WORK_DIR, stage, ORCH_LOG))  # a DONE report by a dev or reviewer, not a script
        done = any(e.get("ev") == EV_REPORT and e.get("task") == task and e.get("verdict") == DONE and e.get("role") != SCRIPT for e in log)
        return marked_merged(a_dir, stage, task) or done
    return empty_job(a_dir, stage, task) or is_merged(a_dir, stage, task) or marked_merged(a_dir, stage, task)


def remove(a_dir, stage, task, force=False) -> dict:
    """Remove a task's worktrees and branches. Refuses (RuntimeError, nothing removed) when that would lose uncommitted or unmerged work, unless `force`."""
    cfg, repo, root, branch = layout(a_dir, stage, task)
    if not marked_merged(a_dir, stage, task):
        try:
            _refuse_unmerged_removal(a_dir, cfg, stage, task, repo, root, branch)
        except Exception as e:
            if not force:
                raise
            if isinstance(e, RuntimeError):  # a refusal: the discard is real. Any other probe error: --force goes on as it always did
                _log_forced(a_dir, stage, task, str(e))
    done = _remove_worktrees(repo, root, branch)
    with _manifest_lock(a_dir, stage):
        m = read_manifest(a_dir, stage)
        if m.pop(task, None) is not None:
            _write_manifest(a_dir, stage, m)
    _remove_state_files(root)
    return {"removed": done}


def _log_forced(a_dir, stage, task, why):
    """`wt.py remove --force` threw work away: leave an `orch.jsonl` event (what was refused) so a later look can tell a discard from a merge."""
    if os.path.isdir(os.path.join(a_dir, WORK_DIR, stage)):
        with contextlib.suppress(OSError):  # a full or read-only disk must not stop the removal
            util.append_event(os.path.join(a_dir, WORK_DIR, stage, ORCH_LOG), {"ev": EV_FORCED_REMOVE, "job": task, "why": why[:FORCED_WHY_MAX]})


def _refuse_unmerged_removal(a_dir, cfg, stage, task, repo, root, branch):
    for rel in [*nested_repos(repo), ""]:
        r = os.path.join(repo, rel) if rel else repo
        why = _unmerged(r, branch, work_branch(cfg, stage), os.path.join(root, rel) if rel else root)
        if why:
            state = f"base={_base_branch(r, work_branch(cfg, stage))} job={git(r, 'rev-parse', '--short', branch, check=False) or 'gone'} merged-marker={marker_state(a_dir, stage, task)}"
            raise RuntimeError(f"refusing to remove {task}: {why} [{state}]. Merge it first (or --force to discard).")


def _remove_worktrees(repo, root, branch):
    done = []
    for rel in [*nested_repos(repo), ""]:  # nested first: they live inside the root worktree
        r = os.path.join(repo, rel) if rel else repo
        w = os.path.join(root, rel) if rel else root
        if os.path.isdir(w) and not os.path.islink(w):
            git(r, "worktree", "remove", "--force", w, check=False)
        if git(r, "rev-parse", "--verify", "--quiet", branch, check=False):
            git(r, "branch", "-D", branch, check=False)
            done.append(rel or ".")
    return done


def _remove_state_files(root):
    state = os.path.join(os.path.dirname(root), ".branch")
    if os.path.isfile(state):
        os.remove(state)
        marker = os.path.join(os.path.dirname(root), MERGED_MARKER)
        if os.path.isfile(marker):
            os.remove(marker)
        with contextlib.suppress(OSError):
            os.remove(os.path.join(os.path.dirname(root), LINK_BASE_FILE))  # the snapshot belongs to this job: a later job of the same id starts fresh
        with contextlib.suppress(OSError):
            os.rmdir(os.path.dirname(root))


class Conflict(RuntimeError):
    """A squash merge conflicted; the main checkout was reset, nothing is merged for that repo."""


SUBJECT = commit_subject.policy("[a-z]+", r"[\w./-]+", area_required=False, min_tail=3)


def subject_ok(s) -> bool:
    """True for `<type>(<area>): <what>`, or Revert/Reapply around one (the quoted text must itself be a valid subject). No newline."""
    return commit_subject.subject_ok(s, SUBJECT)


def _apply_modes(a_dir, stage, task, rel, w):
    """Set the index mode of each `Mode: <path> <mode>` line of the task brief that is staged in job worktree W (git update-index --chmod +x for a mode with an exec bit, -x otherwise), so the commit carries the brief's mode, not the disk's. A path not staged here is skipped. No brief: nothing."""
    brief = pathlib.Path(a_dir, WORK_DIR, stage, f"{task}.md")
    if not brief.is_file():
        return
    staged = set(git(w, "diff", "--cached", "--name-only", "--diff-filter=ACMR").split("\n"))
    staged |= set(
        git(w, "diff", "HEAD", "--name-only", "--diff-filter=ACMR").split("\n")
    )  # a shebang +x can make the index equal HEAD while the disk mode differs
    for mpath, mode in mode_lines(brief.read_text(encoding="utf-8", errors="replace")):
        local = mpath[len(rel) + 1 :] if rel else mpath
        if rel and not mpath.startswith(rel + "/"):
            continue
        if local not in staged:
            continue
        flag = "+x" if int(mode, 8) & 0o111 else "-x"
        git(w, "update-index", f"--chmod={flag}", "--", local)


def task_predicted(a_dir, stage, task) -> list[str]:
    """-> the Predicted paths of the task brief `.work/<stage>/<task>.md`, [] when the brief is missing."""
    brief = pathlib.Path(a_dir, WORK_DIR, stage, f"{task}.md")
    if not brief.is_file():
        return []
    return paths_in(brief.read_text(encoding="utf-8", errors="replace"))


def is_predicted(f, predicted) -> bool:
    """True when workspace-relative file F matches one of the task's PREDICTED paths."""
    return _predicted(f, predicted, "")


def _exec_new_shebang(w, predicted, rel):
    """Set the exec bit (git update-index --chmod +x) on each new or changed file of job worktree W that is a PREDICTED path of the task and whose first bytes are `#!`, so a new or edited script is committed as 100755. A file outside the predicted paths, or without a shebang, keeps its mode."""
    changed = git(w, "diff", "--cached", "--name-only", "--diff-filter=AM").split("\n")
    for local in changed:
        if not local or not _predicted(local, predicted, rel):
            continue
        try:
            with open(os.path.join(w, local), "rb") as fh:
                head = fh.read(2)
        except OSError:
            continue
        if head == b"#!":
            git(w, "update-index", "--chmod=+x", "--", local)


TRACK_MODE = "core.fileMode=true"  # git status and add ignore a file mode change while core.fileMode is off; the commit path turns it on


def _disk_mode_differs(w) -> bool:
    """True when job worktree W has a path whose disk mode differs from its index mode, which `git status` hides while core.fileMode is off. Any other listed path is filtered out by the commit after the add."""
    return bool(git(w, "-c", TRACK_MODE, "status", "--porcelain").strip())


def commit(a_dir, stage, task, subject) -> dict:
    """Commit every change of the task's worktrees (one commit per repo, nested first) with `<type>(<area>): <what>`. -> {rel: short sha | None (nothing to commit)}.
    A mode-only change (a file mode that differs from the index, content unchanged) counts as a change. Only the changes the job made are committed: no file is regenerated or added on its own."""
    if not subject_ok(subject):
        raise RuntimeError(f"commit subject must look like `<type>(<area>): <what>` (lower-case type, at least 4 chars of text): {subject!r}")
    _cfg, _branch, parts = _parts(a_dir, stage, task)
    out: dict = {}
    for rel, r, w in parts:
        inner = nested_repos(r)
        if not _dirty(w, r, inner) and not _disk_mode_differs(w):
            out[rel or "."] = None
            continue
        # a nested repo is excluded so it is not added as a gitlink; a gitignored one is already skipped (and git errors on an exclude of it)
        skip = [f":(exclude){n}" for n in inner if gitx.run(w, "check-ignore", "-q", n).returncode != 0]
        git(w, "-c", TRACK_MODE, "add", "-A", "--", ".", *skip)  # the add stages the disk mode too, so a mode-only change is in the index
        for name in LINK:
            if os.path.islink(os.path.join(w, name)):
                git(w, "reset", "-q", "--", name)  # a pipeline-made link is never part of a job commit, whatever the .gitignore says
        _exec_new_shebang(w, task_predicted(a_dir, stage, task), rel)
        _apply_modes(a_dir, stage, task, rel, w)
        if not git(w, "diff", "--cached", "--name-only").strip():  # nothing staged: a brief Mode line may have reverted the only change
            out[rel or "."] = None
            continue
        git(w, "commit", "-q", "-m", subject)
        out[rel or "."] = git(w, "rev-parse", "--short", "HEAD")
    return out


PATCH_CAP = 1_000_000


def _save_patch(a_dir, stage, task, rel, repo, branch, want):
    """Keep the task's own change (merge-base..branch) in `.work/<stage>/patches/` before the squash and the worktree removal, so a retro can still
    rebuild a reviewed diff later. Never fails the merge."""
    try:
        base = _base_branch(repo, want)
        mb = git(repo, "merge-base", base, branch, check=False)
        text = git(repo, "diff", mb, branch, check=False)
        if not mb or not text:
            return
        d = os.path.join(a_dir, WORK_DIR, stage, "patches")
        os.makedirs(d, exist_ok=True)
        name = task + ("__" + rel.replace("/", "_") if rel else "") + ".patch"
        pathlib.Path(d, name).write_text(text[:PATCH_CAP] + "\n", encoding="utf-8")
        _record_scope(a_dir, stage, task, rel, git(repo, "diff", "--name-only", mb, branch, check=False).split("\n"))
    except Exception as ex:  # noqa: BLE001  # KEEP: evidence only, never block a merge
        util.swallowed("worktree._save_patch", ex)


def _abs_tails(p):
    """Suffixes of an absolute path P with two or more parts, longest first: the root of the brief's checkout is unknown, so try each."""
    parts = p.strip("/").split("/")
    return ["/".join(parts[i:]) for i in range(len(parts) - 1)]


def _predicted(f, pre, rel):
    """True when edited file F (relative to its repo REL, "" = the workspace repo) matches a predicted entry; entries are workspace-relative, so a sub-repo file also counts under `REL/F`.
    An absolute entry (not already made relative by `_record_scope`) matches through its tails."""
    names = (f, f"{rel}/{f}") if rel else (f,)
    pre = [t for p in pre for t in (_abs_tails(p) if p.startswith("/") else [p])]
    return any(n == p or ("/" in p and n.endswith("/" + p)) or n.startswith(p + "/") or ("/" + p + "/") in ("/" + n) for n in names for p in pre)


def _record_scope(a_dir, stage, task, rel, edited):
    """Append one `scope` line to `.work/<stage>/metrics.jsonl`: the task's predicted paths, the files the dev edited (merge-base..branch) and the extra ones
    (edited, not predicted; a predicted entry matches itself or any file under it). The retro reads it; nothing gates on it."""
    brief = pathlib.Path(a_dir, WORK_DIR, stage, f"{task}.md")
    predicted = paths_in(brief.read_text(encoding="utf-8", errors="replace")) if brief.is_file() else []
    edited = [f for f in edited if f]
    root = os.path.abspath(a_dir).rstrip("/") + "/"
    pre = [p.rstrip("/") for p in predicted]
    pre = [p[len(root) :] if p.startswith(root) else p for p in pre]
    extra = [f for f in edited if not _predicted(f, pre, rel)]
    rec = {"ev": "scope", "stage": stage, "task": task, "repo": rel or ".", "predicted": predicted, "edited": edited, "extra": extra}
    with open(pathlib.Path(a_dir, WORK_DIR, stage, METRICS_LOG), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\n")


CONFLICT_HUNK_CHARS = 2000  # the conflicted hunks kept in a Conflict message: the merger reads them from the merge report


def _conflict_hunks(r):
    """Conflicted files and their hunks (`git diff --diff-filter=U`) of the failed squash merge in REPO -> text, the last CONFLICT_HUNK_CHARS characters."""
    out = gitx.run(r, "diff", "--diff-filter=U")
    hunks = (out.stdout or "")[-CONFLICT_HUNK_CHARS:]
    return "conflicted hunks:\n" + (hunks or "no conflicted hunks")


def merge(a_dir, stage, task) -> dict:
    """Squash-merge the task's job branch into `branch_work` of every repo it has a worktree in (nested first), one commit per repo with the branch's own subject.
    -> {rel: "merged" | "nothing"}. Conflict: the main checkout is reset, raises Conflict. Cannot start: raises Blocked. A `.merged` marker (mark_merged) skips the task."""
    cfg, branch, parts = _parts(a_dir, stage, task)
    want = work_branch(cfg, stage)
    if marked_merged(a_dir, stage, task):
        return {"skipped": "marked merged"}
    if holder := _driver_holder(a_dir, stage):  # fail fast: a merge under a running driver races its branch switches
        raise Blocked(f"stage {stage} driver (pid {holder}) holds {STAGE_LOCK}: merge after it stops")
    tips = [_job_tip(r, branch, w) for _rel, r, w in parts]
    _check_merge_preconditions(a_dir, stage, parts, want)  # everything first so a refusal leaves every repo as it was
    out = {}
    for (rel, r, w), tip in zip(parts, tips, strict=True):
        if not tip:
            raise Blocked(f"job branch {branch} is gone and {w} has no commit: cannot tell whether its work is merged")
        if tip != branch and not adds_no_content(r, want, tip):
            raise Blocked(f"job branch {branch} is gone in {r} and {w} holds work {want} lacks: restore the branch, then merge")
        if not _unmerged(r, tip, want):
            out[rel or "."] = "nothing"
            continue
        _save_patch(a_dir, stage, task, rel, r, tip, want)
        sq = gitx.run(r, "merge", "--squash", tip, timeout=GIT_LONG_TIMEOUT_S)
        if sq.returncode:
            hunks = _conflict_hunks(r)  # read before the reset: the reset removes the conflict markers
            git(r, "reset", "--hard", "HEAD", check=False)
            done = [k for k, v in out.items() if v != "nothing"]  # repos merged before this one: their commits stay
            kept = f"\nalready merged, kept: {', '.join(done)}" if done else ""
            raise Conflict(f"conflict merging {tip} into {want} in {r}: {(sq.stdout + sq.stderr).strip()[-300:]}\n{hunks}{kept}")
        out[rel or "."] = _commit_squash(r, tip)
    return out


def _driver_holder(a_dir, stage):
    """-> the pid of a live driver that holds the stage lock (STAGE_LOCK), else None. The lock file holds the driver's pid (cli_wave.take_lock);
    a dead pid, a missing or unreadable file is a free lock. Our own pid and our parent (the driver that runs `wt.py merge`) are not a rival."""
    try:
        pid = int(pathlib.Path(a_dir, WORK_DIR, stage, STAGE_LOCK).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    if pid <= 0 or pid in (os.getpid(), os.getppid()):
        return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return None
    except PermissionError:  # alive, owned by another user
        pass
    return pid


def _check_merge_preconditions(a_dir, stage, parts, want):
    """Refuse on uncommitted work (job worktree or main checkout). A main checkout on another branch is switched back to `want` and logged once (`main_restored`)."""
    switch = []
    for rel, r, w in parts:
        if _dirty(w, r):
            raise Blocked(f"uncommitted changes in job worktree {w}: the dev must run wt.py commit")
        dirty = _dirty(r, r)
        if dirty:
            shown = ", ".join(ln.strip() for ln in dirty[:8]) + (f", +{len(dirty) - 8} more" if len(dirty) > 8 else "")
            raise Blocked(
                f"main checkout {r} has uncommitted changes: {shown}. Commit them, or park them with `git -C {r} stash -u` and `git -C {r} stash pop` after the merge"
            )
        cur = git(r, "branch", "--show-current", check=False)
        if cur != want:
            switch.append((rel, r, cur))
    for rel, r, cur in switch:
        co = gitx.run(r, "checkout", "-q", want, timeout=GIT_LONG_TIMEOUT_S)
        if co.returncode:
            raise Blocked(f"{r} is on `{cur}` and cannot switch to `{want}`: {(co.stdout + co.stderr).strip()[-300:]}")
        util.append_event(os.path.join(a_dir, WORK_DIR, stage, ORCH_LOG), {"ev": EV_MAIN_RESTORED, "repo": rel or ".", "from": cur, "to": want})


def _commit_squash(r, branch):
    if not git(r, "diff", "--cached", "--name-only"):
        return "nothing"
    c = gitx.run(r, "commit", "-q", "-m", git(r, "log", "-1", "--format=%s", branch), timeout=GIT_LONG_TIMEOUT_S)
    if c.returncode:
        git(r, "reset", "--hard", "HEAD", check=False)
        raise Blocked(f"commit in {r} refused: {(c.stdout + c.stderr).strip()[-300:]}")
    return "merged"


def diff(a_dir, stage, task, limit=JOB_DIFF_MAX_CHARS) -> str:
    """The task's work for review: per repo, the stat and the diff `branch_work...branch`, cut at `limit` characters per repo."""
    cfg, branch, parts = _parts(a_dir, stage, task)
    want = work_branch(cfg, stage)
    out = []
    for rel, r, w in parts:
        b = _base_branch(r, want)
        stat = git(w, "diff", "--stat", f"{b}...{branch}", check=False)
        if not stat:
            continue
        body = git(w, "diff", f"{b}...{branch}", check=False)
        cut = f"\n[... cut at {limit} characters; full diff: git -C {w} diff {b}...{branch}]" if len(body) > limit else ""
        out.append(f"=== repo {rel or '.'} ({w}, branch {branch}) ===\n{stat}\n\n{body[:limit]}{cut}")
    return "\n\n".join(out) or "(no committed changes on the job branch)"


def clean(a_dir, stage) -> dict:
    """Remove every job worktree and branch of a stage, then `.wt/<stage>` and stale worktree records. Only after the stage is merged: unmerged branches are deleted too."""
    _cfg, repo, _root, _b = layout(a_dir, stage, "x")
    out = {t: remove(a_dir, stage, t, force=True)["removed"] for t in list_wt(a_dir, stage)}
    base = os.path.join(os.path.abspath(a_dir), ".wt", stage)
    if os.path.isdir(base):
        shutil.rmtree(base, ignore_errors=True)
    with contextlib.suppress(OSError):
        os.rmdir(os.path.dirname(base))  # .wt itself, when empty
    for r in [repo, *[os.path.join(repo, n) for n in nested_repos(repo)]]:
        git(r, "worktree", "prune", check=False)
    return {"cleaned": out}
