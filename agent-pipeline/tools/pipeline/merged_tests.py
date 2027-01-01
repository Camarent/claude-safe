"""Which merged tasks' Test lines run: at a merge those of its own tasks and of the earlier tasks that changed a file which changed since the last green
merge, at the final test and before landing those of every merged task.

MERGED_FILES_LOG keeps four facts per stage: the files each task changed in the work branch, the commits that hold its work, and the commit of every repo
at the last green merge and at the last run in which the lines of every merged task were green. What is not known
there (a hand merge, a merge that was cut off, a record from before this file) counts as a shared file."""

import contextlib
import json
import os
import subprocess
from collections.abc import Collection, Generator, Iterable
from pathlib import Path

from . import gitx, util, worktree_base, worktree_marks, worktree_merge
from .configuration import GIT_QUICK_TIMEOUT_S, MERGED_FILES_LOG, TASKS_FILE, WORK_DIR, all_gates_of
from .tasks import parse_flags

UNION_MIN_TASKS = 2  # one task alone already ran its own Test lines
TASKS, GREEN, FULL = "tasks", "green", "full"  # keys of the record: {task: [file] or null (not known)}, then {repo: commit} twice
COMMITS = "commits"  # key of the record: {task: {repo: commit of the work branch right after the merge of the task}}


def _log(a_dir, stage) -> Path:
    return Path(a_dir, WORK_DIR, stage, MERGED_FILES_LOG)


def _read(a_dir, stage) -> dict[str, dict]:
    """-> the record of STAGE; one that is missing or unreadable is empty, so nothing is known and every line runs."""
    try:
        found = json.loads(_log(a_dir, stage).read_text(encoding="utf-8"))
        return {TASKS: dict(found[TASKS]), GREEN: dict(found[GREEN]), FULL: dict(found.get(FULL, {})), COMMITS: dict(found.get(COMMITS, {}))}
    except (OSError, ValueError, KeyError, TypeError):
        return {TASKS: {}, GREEN: {}, FULL: {}, COMMITS: {}}


def _write(a_dir, stage, record) -> None:
    util.write_text(_log(a_dir, stage), json.dumps(record, sort_keys=True) + "\n")


def files_of(a_dir, stage) -> dict[str, list[str] | None]:
    """-> {merged task: the files it changed in the work branch, None when that is not known} of STAGE."""
    return _read(a_dir, stage)[TASKS]


def heads(repo) -> dict[str, str]:
    """-> {path of the repo in REPO ("" for REPO itself): its HEAD commit} for REPO and the repos nested in it."""
    repos = ("", *worktree_base.nested_repos(repo))
    return {rel: worktree_base.git(os.path.join(repo, rel), "rev-parse", "--verify", "--quiet", "HEAD", check=False) for rel in repos}


def _changed(repo, since) -> set[str] | None:
    """-> the files of REPO and its nested repos that differ between the commits SINCE and now, a renamed file under both names; None when git cannot tell."""
    now = heads(repo)
    if since.keys() != now.keys():
        return None
    files: set[str] = set()
    for rel, head in now.items():
        if since[rel] == head:
            continue
        try:
            names = worktree_base.git(os.path.join(repo, rel), "diff", "-z", "--no-renames", "--name-only", since[rel], head)
        except RuntimeError:
            return None
        files |= {os.path.join(rel, name) for name in names.split("\0") if name}
    return files


def merge(a_dir, stage, task, repo, merged_before) -> dict:
    """worktree_merge.merge of TASK, with the files it changed added to the record. The task is noted as "not known" first and stays so when the merge raises:
    a part of it may be in the work branch, and a hand merge may follow. MERGED_BEFORE: the merged tasks; what an earlier merge of TASK changed with no note
    of it is not known either."""
    record, before = _read(a_dir, stage), heads(repo)
    known = record[TASKS].get(task, None if task in merged_before else [])
    first = task not in record[TASKS]
    _write(a_dir, stage, {**record, TASKS: {**record[TASKS], task: None}})
    result = worktree_merge.merge(a_dir, stage, task)
    files = _changed(repo, before)
    if known is not None and files is not None and (files or not first):  # nothing merged now for the first time: its work came in another way
        record[TASKS][task] = sorted({*known, *files})
    else:
        record[TASKS][task] = None
    now = heads(repo)
    record[COMMITS][task] = {rel: now[rel] for rel in now if (rel or ".") in result} or now  # a merge marked as made by hand names no repo
    _write(a_dir, stage, record)
    return result


def _holds(checkout, commit) -> bool:
    """True when COMMIT is in the history of the HEAD of CHECKOUT; False when git cannot tell."""
    try:
        return gitx.run(checkout, "merge-base", "--is-ancestor", commit, "HEAD", timeout=GIT_QUICK_TIMEOUT_S).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def in_checkout(a_dir, stage, task, checkout) -> bool:
    """True when CHECKOUT (a job worktree with its nested repos) holds the merged work of TASK of STAGE; False when that is not known."""
    commits = _read(a_dir, stage)[COMMITS].get(task) or {}
    return bool(commits) and all(commit and _holds(os.path.join(checkout, rel), commit) for rel, commit in commits.items())


def mark_green(a_dir, stage, tested) -> None:
    """The gates and the merged Test lines are green on the commits TESTED (`heads` from before their run): the next merge looks at what changes from here."""
    _write(a_dir, stage, {**_read(a_dir, stage), GREEN: tested})


def mark_full(a_dir, stage, tested) -> None:
    """The Test lines of every merged task are green on the commits TESTED: the `heads` from before their run, so a commit made meanwhile is not tested."""
    _write(a_dir, stage, {**_read(a_dir, stage), GREEN: tested, FULL: tested})


def full_is_current(a_dir, stage, repo) -> bool:
    """True when nothing was committed in REPO since the run of `mark_full`; a docs commit counts too, as a Test line may read a docs file."""
    return _read(a_dir, stage)[FULL] == heads(repo)


@contextlib.contextmanager
def keeping_full(a_dir, stage, repo) -> Generator[None]:
    """The commits of the with-block (the version bump) do not make the last full run old; an earlier change that did keeps it old. They count as before when
    the block raises."""
    current = full_is_current(a_dir, stage, repo)
    yield
    if current:
        _write(a_dir, stage, {**_read(a_dir, stage), FULL: heads(repo)})


def merged_set(a_dir, stage, tasks: Iterable[str] = ()) -> list[str]:
    """The tasks whose content is in the stage branch: the recorded ones, the settled ones still on the stage (a hand merge or a job already merged), and
    TASKS. -> task names, no repeats. An unreadable record raises RuntimeError."""
    settled = [t for t in worktree_base.read_manifest(a_dir, stage) if worktree_merge.settled_job(a_dir, stage, t)]
    return list(dict.fromkeys([*worktree_marks.recorded_merged(a_dir, stage), *settled, *tasks]))


def final_script_follows(a_dir, stage, cfg) -> bool:
    """True when the stage ends with the script final test and the TEST_LINES_STEP before landing, which run the Test lines of every merged task: the
    project has a gate, and TASKS.md does not switch the final test off."""
    return bool(all_gates_of(cfg)) and parse_flags(os.path.join(a_dir, WORK_DIR, stage, TASKS_FILE))["test"]


def selected(a_dir, stage, cfg, repo, tasks: Collection[str]) -> tuple[list[str], int]:
    """-> (the merged tasks whose Test lines this merge of TASKS runs, the count of all merged tasks). A task that is not in TASKS counts when it changed a
    file that changed in REPO since the last green merge: so a batch that ended red, its repair and a hand merge count too. All of them when git or the
    record cannot tell, or when no script final test runs the rest later."""
    merged = merged_set(a_dir, stage, tasks)
    if len(merged) < UNION_MIN_TASKS:
        return [], len(merged)
    record = _read(a_dir, stage)
    changed = _changed(repo, record[GREEN]) if final_script_follows(a_dir, stage, cfg) else None
    if changed is None:
        return merged, len(merged)
    files = record[TASKS]
    return [t for t in merged if t in tasks or files.get(t) is None or not changed.isdisjoint(files[t])], len(merged)


def briefs(a_dir, stage, tasks) -> list[str]:
    """-> the texts of the briefs of TASKS; a task without one (no dev work) is left out."""
    paths = [Path(a_dir, WORK_DIR, stage, f"{t}.md") for t in tasks]
    return [p.read_text(encoding="utf-8", errors="replace") for p in paths if p.is_file()]
