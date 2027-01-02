"""Job worktree merge side: commit, merge, remove and the cleanup of a finished job.
The merged and review markers and the dirty checks live in worktree_marks. Split from worktree.py."""

import contextlib
import json
import os
import pathlib
import shutil

from . import commit_subject, gitx, shared_lists, util, worktree_base, worktree_marks
from .configuration import (
    DIRTY_PATHS_SHOWN,
    EV_FORCED_REMOVE,
    EV_MAIN_RESTORED,
    FORCED_WHY_MAX,
    GIT_LONG_TIMEOUT_S,
    JOB_DIFF_MAX_CHARS,
    LINK_BASE_FILE,
    METRICS_LOG,
    ORCH_LOG,
    STAGE_LOCK,
    WORK_DIR,
    work_branch,
)
from .configuration.exam_batches import PATCHES_DIR
from .plan_files import paths_in
from .preflight import mode_lines


def skip_blocker(a_dir, stage, task) -> str:
    """Why skipping `task` would strand its work: uncommitted changes in its job worktree,
    or job commits the work branch lacks (`_unmerged`). "" when safe or when the task has no live job worktree.
    `wt.py merge` lands the work first."""
    if not worktree_base.live_job(a_dir, stage, task):
        return ""
    _cfg, branch, parts = worktree_marks.task_parts(a_dir, stage, task)
    want = work_branch(_cfg, stage)
    for _rel, r, w in parts:
        why = worktree_marks.unmerged_commits(r, branch, want, w)
        if why:
            return why
    return ""


def adds_no_content(r, target, branch) -> bool:
    """True when `target` already holds every file change of `branch`: each file in `target...branch`
    has the same blob in both (a file missing on one side counts as its own value).
    False as soon as one such file differs, e.g. a file the branch changed that `target` lacks."""
    # -z: names come raw, NUL-separated; without it git quotes non-ASCII names and rev-parse misses them
    # --no-renames: a rename would list only the new name, hiding that the old name is still in target
    for name in worktree_base.git(r, "diff", "-z", "--no-renames", "--name-only", f"{target}...{branch}", check=False).split("\0"):
        if not name:
            continue
        in_branch = worktree_base.git(r, "rev-parse", "--verify", "--quiet", f"{branch}:{name}", check=False)
        in_target = worktree_base.git(r, "rev-parse", "--verify", "--quiet", f"{target}:{name}", check=False)
        if in_branch != in_target:
            return False
    return True


def empty_job(a_dir, stage, task, by_commits=False) -> bool:
    """True when a task's job worktrees hold nothing the stage branch lacks: no uncommitted changes,
    and in every repo `adds_no_content` holds against the stage branch. False when a branch is missing (no proof)
    or there is no live worktree. `by_commits`: the job is empty only when it has no commit ahead of the stage branch
    (a squash-merged job is not empty then; `refresh` needs that to mark it merged)."""
    cfg, branch, parts = worktree_marks.task_parts(a_dir, stage, task)
    if not parts:
        return False
    want = work_branch(cfg, stage)
    for _rel, r, w in parts:
        if worktree_marks.dirty_tree(w, r) or not worktree_base.git(r, "rev-parse", "--verify", "--quiet", branch, check=False):
            return False
        base = worktree_base.base_branch(r, want)
        if by_commits:
            if worktree_base.git(r, "rev-list", "--count", f"{base}..{branch}") != "0":
                return False
        elif not adds_no_content(r, base, branch):
            return False
    return True


def settled_job(a_dir, stage, task) -> bool:
    """True when nothing of the task's job worktrees is left to merge: its content already in the stage branch
    (`is_merged`, also after a red merge gate left the branch behind) or hand-merged (`marked_merged`),
    or empty (`empty_job`). A job with no commit of its own is settled only after a DONE report of its task
    (the report scan in this function), so a job never dispatched keeps its worktree.
    A done task like this needs no merge: its worktree may go."""
    if empty_job(a_dir, stage, task, by_commits=True):
        log = util.read_jsonl(os.path.join(a_dir, WORK_DIR, stage, ORCH_LOG))
        return worktree_marks.marked_merged(a_dir, stage, task) or worktree_marks.dev_done_last(log, task)
    return empty_job(a_dir, stage, task) or worktree_marks.is_merged(a_dir, stage, task) or worktree_marks.marked_merged(a_dir, stage, task)


def remove(a_dir, stage, task, force=False) -> dict:
    """Remove a task's worktrees and branches. Refuses (RuntimeError, nothing removed) when that would lose uncommitted or unmerged work, unless `force`."""
    cfg, repo, root, branch = worktree_base.layout(a_dir, stage, task)
    if not worktree_marks.marked_merged(a_dir, stage, task):
        try:
            _refuse_unmerged_removal(a_dir, cfg, stage, task, repo, root, branch)
        except Exception as e:
            if not force:
                raise
            if isinstance(e, RuntimeError):  # a refusal: the discard is real. Any other probe error: --force goes on as it always did
                _log_forced(a_dir, stage, task, str(e))
    done = _remove_worktrees(repo, root, branch)
    with worktree_base.manifest_lock(a_dir, stage):
        m = worktree_base.read_manifest(a_dir, stage)
        if m.pop(task, None) is not None:
            worktree_base.write_manifest(a_dir, stage, m)
    _remove_state_files(root)
    return {"removed": done}


def _log_forced(a_dir, stage, task, why) -> None:
    """`wt.py remove --force` threw work away: leave an `orch.jsonl` event (what was refused) so a later look can tell a discard from a merge."""
    if os.path.isdir(os.path.join(a_dir, WORK_DIR, stage)):
        with contextlib.suppress(OSError):  # a full or read-only disk must not stop the removal
            util.append_event(os.path.join(a_dir, WORK_DIR, stage, ORCH_LOG), {"ev": EV_FORCED_REMOVE, "job": task, "why": why[:FORCED_WHY_MAX]})


def _refuse_unmerged_removal(a_dir, cfg, stage, task, repo, root, branch) -> None:
    for rel in [*worktree_base.nested_repos(repo), ""]:
        r = os.path.join(repo, rel) if rel else repo
        why = worktree_marks.unmerged_commits(r, branch, work_branch(cfg, stage), os.path.join(root, rel) if rel else root)
        if why:
            state = (
                f"base={worktree_base.base_branch(r, work_branch(cfg, stage))} "
                f"job={worktree_base.git(r, 'rev-parse', '--short', branch, check=False) or 'gone'} "
                f"merged-marker={worktree_marks.marker_state(a_dir, stage, task)}"
            )
            raise RuntimeError(f"refusing to remove {task}: {why} [{state}]. Merge it first (or --force to discard).")


def _remove_worktrees(repo, root, branch) -> list[str]:
    done = []
    for rel in [*worktree_base.nested_repos(repo), ""]:  # nested first: they live inside the root worktree
        r = os.path.join(repo, rel) if rel else repo
        w = os.path.join(root, rel) if rel else root
        if os.path.isdir(w) and not os.path.islink(w):
            worktree_base.git(r, "worktree", "remove", "--force", w, check=False)
        if worktree_base.git(r, "rev-parse", "--verify", "--quiet", branch, check=False):
            worktree_base.git(r, "branch", "-D", branch, check=False)
            done.append(rel or ".")
    return done


def _remove_state_files(root) -> None:
    state = os.path.join(os.path.dirname(root), ".branch")
    if os.path.isfile(state):
        os.remove(state)
        marker = os.path.join(os.path.dirname(root), worktree_marks.MERGED_MARKER)
        if os.path.isfile(marker):
            os.remove(marker)
        with contextlib.suppress(OSError):
            os.remove(os.path.join(os.path.dirname(root), LINK_BASE_FILE))  # the snapshot belongs to this job: a later job of the same id starts fresh
        with contextlib.suppress(OSError):
            os.rmdir(os.path.dirname(root))


class ConflictError(RuntimeError):
    """A squash merge conflicted; the main checkout was reset, nothing is merged for that repo."""


SUBJECT = commit_subject.policy("[a-z]+", r"[\w./-]+", area_required=False, min_tail=3)


def subject_ok(s) -> bool:
    """True for `<type>(<area>): <what>`, or Revert/Reapply around one (the quoted text must itself be a valid subject). No newline."""
    return commit_subject.subject_ok(s, SUBJECT)


def _apply_modes(a_dir, stage, task, rel, w) -> None:
    """Set the index mode of each `Mode: <path> <mode>` line of the task brief that is staged in job worktree W
    (git update-index --chmod +x for a mode with an exec bit, -x otherwise), so the commit carries the brief's mode,
    not the disk's. A path not staged here is skipped. No brief: nothing."""
    brief = pathlib.Path(a_dir, WORK_DIR, stage, f"{task}.md")
    if not brief.is_file():
        return
    staged = set(worktree_base.git(w, "diff", "--cached", "--name-only", "--diff-filter=ACMR").split("\n"))
    staged |= set(
        worktree_base.git(w, "diff", "HEAD", "--name-only", "--diff-filter=ACMR").split("\n")
    )  # a shebang +x can make the index equal HEAD while the disk mode differs
    for mpath, mode in mode_lines(brief.read_text(encoding="utf-8", errors="replace")):
        local = mpath[len(rel) + 1 :] if rel else mpath
        if rel and not mpath.startswith(rel + "/"):
            continue
        if local not in staged:
            continue
        flag = "+x" if int(mode, 8) & 0o111 else "-x"
        worktree_base.git(w, "update-index", f"--chmod={flag}", "--", local)


def task_predicted(a_dir, stage, task) -> list[str]:
    """-> the Predicted paths of the task brief `.work/<stage>/<task>.md`, [] when the brief is missing."""
    brief = pathlib.Path(a_dir, WORK_DIR, stage, f"{task}.md")
    if not brief.is_file():
        return []
    return paths_in(brief.read_text(encoding="utf-8", errors="replace"))


def is_predicted(f, predicted) -> bool:
    """True when workspace-relative file F matches one of the task's PREDICTED paths."""
    return predicted_match(f, predicted, "")


def _exec_new_shebang(w, predicted, rel):
    """Set the exec bit (git update-index --chmod +x) on each new file of job worktree W
    that is a PREDICTED path of the task and whose first bytes are `#!`, so a new script is committed as 100755.
    An existing file keeps its mode (a brief Mode line sets it), as does a file outside the predicted paths or without a shebang."""
    changed = worktree_base.git(w, "diff", "--cached", "--name-only", "--diff-filter=A").split("\n")
    for local in changed:
        if not local or not predicted_match(local, predicted, rel):
            continue
        try:
            with open(os.path.join(w, local), "rb") as fh:
                head = fh.read(2)
        except OSError:
            continue
        if head == b"#!":
            worktree_base.git(w, "update-index", "--chmod=+x", "--", local)


TRACK_MODE = "core.fileMode=true"  # git status and add ignore a file mode change while core.fileMode is off; the commit path turns it on


def _disk_mode_differs(w) -> bool:
    """True when job worktree W has a path whose disk mode differs from its index mode,
    which `git status` hides while core.fileMode is off. Any other listed path is filtered out by the commit after the add."""
    return bool(worktree_base.git(w, "-c", TRACK_MODE, "status", "--porcelain").strip())


def commit(a_dir, stage, task, subject) -> dict:
    """Commit every change of the task's worktrees (one commit per repo, nested first) with `<type>(<area>): <what>`.
    -> {rel: short sha | None (nothing to commit)}.
    A mode-only change (a file mode that differs from the index, content unchanged) counts as a change.
    Only the changes the job made are committed: no file is regenerated or added on its own."""
    if not subject_ok(subject):
        raise RuntimeError(f"commit subject must look like `<type>(<area>): <what>` (lower-case type, at least 4 chars of text): {subject!r}")
    _cfg, _branch, parts = worktree_marks.task_parts(a_dir, stage, task)
    out: dict = {}
    for rel, r, w in parts:
        inner = worktree_base.checkouts_in(r)
        if not worktree_marks.dirty_tree(w, r, inner) and not _disk_mode_differs(w):
            out[rel or "."] = None
            continue
        # a nested repo or worktree is excluded so it is not added as a gitlink; a gitignored one is already skipped (and git errors on an exclude of it)
        skip = [f":(exclude){n}" for n in inner if gitx.run(w, "check-ignore", "-q", n).returncode != 0]
        worktree_base.git(w, "-c", TRACK_MODE, "add", "-A", "--", ".", *skip)  # the add stages the disk mode too, so a mode-only change is in the index
        for name in worktree_base.LINK:
            if os.path.islink(os.path.join(w, name)):
                worktree_base.git(w, "reset", "-q", "--", name)  # a pipeline-made link is never part of a job commit, whatever the .gitignore says
        _exec_new_shebang(w, task_predicted(a_dir, stage, task), rel)
        _apply_modes(a_dir, stage, task, rel, w)
        if not worktree_base.git(w, "diff", "--cached", "--name-only").strip():  # nothing staged: a brief Mode line may have reverted the only change
            out[rel or "."] = None
            continue
        worktree_base.git(w, "commit", "-q", "-m", subject)
        out[rel or "."] = worktree_base.git(w, "rev-parse", "--short", "HEAD")
    return out


PATCH_CAP = 1_000_000


def _save_patch(a_dir, stage, task, rel, repo, branch, want) -> None:
    """Keep the task's own change (merge-base..branch) in `.work/<stage>/patches/` before the squash and the worktree removal, so a retro can still
    rebuild a reviewed diff later. Never fails the merge."""
    try:
        base = worktree_base.base_branch(repo, want)
        mb = worktree_base.git(repo, "merge-base", base, branch, check=False)
        text = worktree_base.git(repo, "diff", mb, branch, check=False)
        if not mb or not text:
            return
        d = os.path.join(a_dir, WORK_DIR, stage, PATCHES_DIR)
        os.makedirs(d, exist_ok=True)
        name = task + ("__" + rel.replace("/", "_") if rel else "") + ".patch"
        pathlib.Path(d, name).write_text(text[:PATCH_CAP] + "\n", encoding="utf-8")
        _record_scope(a_dir, stage, task, rel, worktree_base.git(repo, "diff", "--name-only", mb, branch, check=False).split("\n"))
    except Exception as ex:  # noqa: BLE001  # KEEP: evidence only, never block a merge
        util.swallowed("worktree._save_patch", ex)


def _abs_tails(p) -> list[str]:
    """Suffixes of an absolute path P with two or more parts, longest first: the root of the brief's checkout is unknown, so try each."""
    parts = p.strip("/").split("/")
    return ["/".join(parts[i:]) for i in range(len(parts) - 1)]


def predicted_match(f, pre, rel) -> bool:
    """True when edited file F (relative to its repo REL, "" = the workspace repo) matches a predicted entry;
    entries are workspace-relative, so a sub-repo file also counts under `REL/F`.
    An absolute entry (not already made relative by `_record_scope`) matches through its tails."""
    names = (f, f"{rel}/{f}") if rel else (f,)
    pre = [t for p in pre for t in (_abs_tails(p) if p.startswith("/") else [p])]
    return any(n == p or ("/" in p and n.endswith("/" + p)) or n.startswith(p + "/") or ("/" + p + "/") in ("/" + n) for n in names for p in pre)


def _record_scope(a_dir, stage, task, rel, edited) -> None:
    """Append one `scope` line to `.work/<stage>/metrics.jsonl`: the task's predicted paths, the files the dev edited (merge-base..branch) and the extra ones
    (edited, not predicted; a predicted entry matches itself or any file under it). The retro reads it; nothing gates on it."""
    brief = pathlib.Path(a_dir, WORK_DIR, stage, f"{task}.md")
    predicted = paths_in(brief.read_text(encoding="utf-8", errors="replace")) if brief.is_file() else []
    edited = [f for f in edited if f]
    root = os.path.abspath(a_dir).rstrip("/") + "/"
    pre = [p.rstrip("/") for p in predicted]
    pre = [p[len(root) :] if p.startswith(root) else p for p in pre]
    extra = [f for f in edited if not predicted_match(f, pre, rel)]
    rec = {"ev": "scope", "stage": stage, "task": task, "repo": rel or ".", "predicted": predicted, "edited": edited, "extra": extra}
    with open(pathlib.Path(a_dir, WORK_DIR, stage, METRICS_LOG), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\n")


CONFLICT_HUNK_CHARS = 2000  # the conflicted hunks kept in a Conflict message: the merger reads them from the merge report


def _conflict_hunks(r) -> str:
    """Conflicted files and their hunks (`git diff --diff-filter=U`) of the failed squash merge in REPO -> text, the last CONFLICT_HUNK_CHARS characters."""
    out = gitx.run(r, "diff", "--diff-filter=U")
    hunks = (out.stdout or "")[-CONFLICT_HUNK_CHARS:]
    return "conflicted hunks:\n" + (hunks or "no conflicted hunks")


def merge(a_dir, stage, task) -> dict:
    """Squash-merge the task's job branch into `branch_work` of every repo it has a worktree in (nested first),
    one commit per repo with the branch's own subject.
    -> {rel: "merged" | "nothing"}. Conflict: the main checkout is reset, raises ConflictError.
    Cannot start: raises BlockedError. A `.merged` marker (mark_merged) skips the task."""
    cfg, branch, parts = worktree_marks.task_parts(a_dir, stage, task)
    want = work_branch(cfg, stage)
    if worktree_marks.marked_merged(a_dir, stage, task):
        return {"skipped": "marked merged"}
    if holder := _driver_holder(a_dir, stage):  # fail fast: a merge under a running driver races its branch switches
        raise worktree_marks.BlockedError(f"stage {stage} driver (pid {holder}) holds {STAGE_LOCK}: merge after it stops")
    tips = [worktree_marks.job_tip(r, branch, w) for _rel, r, w in parts]
    _check_merge_preconditions(a_dir, stage, parts, want)  # everything first so a refusal leaves every repo as it was
    out = {}
    for (rel, r, w), tip in zip(parts, tips, strict=True):
        if not tip:
            raise worktree_marks.BlockedError(f"job branch {branch} is gone and {w} has no commit: cannot tell whether its work is merged")
        if tip != branch and not adds_no_content(r, want, tip):
            raise worktree_marks.BlockedError(f"job branch {branch} is gone in {r} and {w} holds work {want} lacks: restore the branch, then merge")
        if not worktree_marks.unmerged_commits(r, tip, want):
            out[rel or "."] = "nothing"
            continue
        _save_patch(a_dir, stage, task, rel, r, tip, want)
        sq = gitx.run(r, "merge", "--squash", tip, timeout=GIT_LONG_TIMEOUT_S)
        if sq.returncode and not shared_lists.resolve(r):
            _abort_squash(r, tip, want, sq, out)
        out[rel or "."] = _commit_squash(r, tip)
    return out


def _abort_squash(r, tip, want, sq, out) -> None:
    """Reset the main checkout after the failed squash SQ of TIP into WANT in repo R and raise ConflictError; OUT names the repos merged before."""
    hunks = _conflict_hunks(r)  # read before the reset: the reset removes the conflict markers
    worktree_base.git(r, "reset", "--hard", "HEAD", check=False)
    done = [k for k, v in out.items() if v != "nothing"]  # repos merged before this one: their commits stay
    kept = f"\nalready merged, kept: {', '.join(done)}" if done else ""
    raise ConflictError(f"conflict merging {tip} into {want} in {r}: {(sq.stdout + sq.stderr).strip()[-300:]}\n{hunks}{kept}")


def _driver_holder(a_dir, stage) -> int | None:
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


def _check_merge_preconditions(a_dir, stage, parts, want) -> None:
    """Refuse on uncommitted work (job worktree or main checkout).
    A main checkout on another branch is switched back to `want` and logged once (`main_restored`)."""
    switch = []
    for rel, r, w in parts:
        if worktree_marks.dirty_tree(w, r):
            raise worktree_marks.BlockedError(f"uncommitted changes in job worktree {w}: the dev must run wt.py commit")
        dirty = worktree_marks.dirty_tree(r, r)
        if dirty:
            shown = ", ".join(ln.strip() for ln in dirty[:DIRTY_PATHS_SHOWN])
            if len(dirty) > DIRTY_PATHS_SHOWN:
                shown += f", +{len(dirty) - DIRTY_PATHS_SHOWN} more"
            raise worktree_marks.BlockedError(
                f"main checkout {r} has uncommitted changes: {shown}. "
                f"Commit them, or park them with `git -C {r} stash -u` and `git -C {r} stash pop` after the merge"
            )
        cur = worktree_base.git(r, "branch", "--show-current", check=False)
        if cur != want:
            switch.append((rel, r, cur))
    for rel, r, cur in switch:
        co = gitx.run(r, "checkout", "-q", want, timeout=GIT_LONG_TIMEOUT_S)
        if co.returncode:
            raise worktree_marks.BlockedError(f"{r} is on `{cur}` and cannot switch to `{want}`: {(co.stdout + co.stderr).strip()[-300:]}")
        util.append_event(os.path.join(a_dir, WORK_DIR, stage, ORCH_LOG), {"ev": EV_MAIN_RESTORED, "repo": rel or ".", "from": cur, "to": want})


def _commit_squash(r, branch) -> str:
    if not worktree_base.git(r, "diff", "--cached", "--name-only"):
        return "nothing"
    c = gitx.run_locked(r, "commit", "-q", "-m", worktree_base.git(r, "log", "-1", "--format=%s", branch), timeout=GIT_LONG_TIMEOUT_S)
    if c.returncode:
        worktree_base.git(r, "reset", "--hard", "HEAD", check=False)
        raise worktree_marks.BlockedError(f"commit in {r} refused: {(c.stdout + c.stderr).strip()[-300:]}")
    return "merged"


NO_COMMITS = "(no committed changes on the job branch)"  # what diff() gives for a task with no commit


def diff(a_dir, stage, task, limit=JOB_DIFF_MAX_CHARS) -> str:
    """The task's work for review: per repo, the stat and the diff `branch_work...branch`, cut at `limit` characters per repo."""
    cfg, branch, parts = worktree_marks.task_parts(a_dir, stage, task)
    want = work_branch(cfg, stage)
    out = []
    for rel, r, w in parts:
        b = worktree_base.base_branch(r, want)
        stat = worktree_base.git(w, "diff", "--stat", f"{b}...{branch}", check=False)
        if not stat:
            continue
        body = worktree_base.git(w, "diff", f"{b}...{branch}", check=False)
        cut = f"\n[... cut at {limit} characters; full diff: git -C {w} diff -p {b}...{branch}]" if len(body) > limit else ""
        out.append(f"=== repo {rel or '.'} ({w}, branch {branch}) ===\n{stat}\n\n{body[:limit]}{cut}")
    return "\n\n".join(out) or NO_COMMITS


def job_diff(stage, task, d, limit) -> str | None:
    """-> the committed diff of the task's job worktree (diff), "" when it has none, or None when the task has no job worktree or git cannot say."""
    try:
        if task not in worktree_base.read_manifest(d, stage):
            return None
        out = diff(d, stage, task, limit)
    except Exception as e:  # noqa: BLE001  # KEEP: best effort, any wt error falls back to the plain diff
        util.swallowed("worktree_merge.job_diff", e)
        return None
    return "" if out == NO_COMMITS else out


def clean(a_dir, stage) -> dict:
    """Remove every job worktree and branch of a stage, then `.wt/<stage>` and stale worktree records.
    Only after the stage is merged: unmerged branches are deleted too."""
    _cfg, repo, _root, _b = worktree_base.layout(a_dir, stage, "x")
    out = {t: remove(a_dir, stage, t, force=True)["removed"] for t in worktree_marks.list_wt(a_dir, stage)}
    base = os.path.join(os.path.abspath(a_dir), ".wt", stage)
    if os.path.isdir(base):
        shutil.rmtree(base, ignore_errors=True)
    with contextlib.suppress(OSError):
        os.rmdir(os.path.dirname(base))  # .wt itself, when empty
    for r in [repo, *[os.path.join(repo, n) for n in worktree_base.nested_repos(repo)]]:
        worktree_base.git(r, "worktree", "prune", check=False)
    return {"cleaned": out}
