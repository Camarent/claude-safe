"""The output-path rule for code tasks: a Predicted path must be a tracked repo file. Scratch output under the work folder and git-ignored files are never committed, so they are lost (`outputs:`)."""

import os
import re

from . import gitx, task_text
from .configuration import (
    ABS_PATH_PREFIX,
    IGNORED_DONE_FIELDS,
    IGNORED_DONE_PREFIX,
    IGNORED_DONE_TRIM,
    IGNORED_DONE_URL,
    OUTPUT_PATH_PREFIX,
    WORK_DIR,
    WORKTREE_PATH_PREFIX,
)
from .configuration.planning import OUTPUTS_FIELD
from .plan_check_task import RELATIVE_WORK_RE, in_work_root
from .plan_files import paths_in, task_type
from .util import read_text


def _under_work(d, p) -> bool:
    """True when Predicted path P is under the work folder: a relative `.work/` path or an absolute path under the main-tree `.work` dir."""
    return p == WORK_DIR or p.startswith(WORK_DIR + "/") or in_work_root(d, p)


def _done_work_paths(text) -> list[str]:
    """The relative `.work/` paths named on the `Done:` lines of a task file's text (the same scratch rule as Predicted paths)."""
    return [p for line in task_text.field(text, "Done") for p in RELATIVE_WORK_RE.findall(line)]


def _outputs_in(text) -> list[str]:
    """The `Outputs:` line of a task file's text as paths (comma-split, backticks dropped; counts such as `3` skipped), [] when absent."""
    m = re.search(rf"(?im)^{re.escape(OUTPUTS_FIELD)}:[ \t]*(.*)$", text)
    items = (m[1] if m else "").split(",")
    return [p for p in (i.strip().strip("` ") for i in items) if p and not p.isdigit()]


def _field_tokens(text) -> list[str]:
    """The word tokens (not a URL) on the Done, Goal and Test lines of a task file's text, punctuation trimmed, first-seen order. A bare word is a candidate too: a folder named as one word (`scratch`) is ignored only as a whole name, so git decides it."""
    out = []
    for name in IGNORED_DONE_FIELDS:
        for line in task_text.field(text, name):
            for raw in line.split():
                tok = raw.strip(IGNORED_DONE_TRIM)
                if tok and IGNORED_DONE_URL not in tok:
                    out.append(tok)
    return list(dict.fromkeys(out))


def check_worktree_paths(d, tid, repo) -> list[str]:
    """`worktree:` errors: an `Outputs:` or Predicted path of task TID resolves outside the job worktree REPO (an absolute path elsewhere, or a relative path that climbs out with `..`). A task writes only inside its own worktree; such a file is never committed there."""
    text = read_text(os.path.join(d, tid + ".md"))
    root = os.path.normpath(repo)
    probs = []
    for p in dict.fromkeys(paths_in(text) + _outputs_in(text)):
        full = os.path.normpath(p if os.path.isabs(p) else os.path.join(root, p))
        if full != root and not full.startswith(root + os.sep):
            probs.append(
                f"{WORKTREE_PATH_PREFIX} {tid}: path `{p}` resolves to `{full}`, outside the job worktree `{root}`: a task writes only inside its worktree, so the file is never committed there"
            )
    return probs


def check_abs_main_paths(d, tid, repo) -> list[str]:
    """`outputs-abs:` errors: an `Outputs:` path or a `Test:` token of task TID is absolute and under the repo REPO (the main checkout). A report or research task names paths relative to its worktree; an absolute main-checkout path is never committed there.
    One case passes: a report task's file under the workspace `.work` folder. It is no repo file, and the job worktree with its own `.work` is deleted,
    so the absolute path is the only one that lasts (plan_check_task.check_work_paths asks for it)."""
    text = read_text(os.path.join(d, tid + ".md"))
    root = os.path.normpath(repo)
    test_toks = [t.strip(IGNORED_DONE_TRIM) for line in task_text.field(text, "Test") for t in line.split()]
    report = task_type(text) == "report"
    probs = []
    for p in dict.fromkeys(_outputs_in(text) + test_toks):
        full = os.path.normpath(p)
        if report and in_work_root(d, full):
            continue
        if os.path.isabs(full) and (full == root or full.startswith(root + os.sep)):
            probs.append(f"{ABS_PATH_PREFIX} {tid}: path `{p}` is an absolute main-checkout path under `{root}`: the path must be relative to the worktree")
    return probs


def check_output_paths(d, tid, repo) -> list[str]:
    """`outputs:` errors: a Predicted, Outputs or Done `.work/` path of task TID is under the work folder or git-ignored. A code task writes its output to a tracked file or the task report.
    `ignored-done:` errors: a path-like token on the Done, Goal or Test line that git ignores (one check-ignore call per path)."""
    text = read_text(os.path.join(d, tid + ".md"))
    outs = _outputs_in(text)
    # A report task owns the paths under its own Outputs: (its deliverable is a file outside any repo, so a git-ignored
    # or work-folder path under it is no lost commit). Other tasks and paths outside Outputs keep the rule.
    owned_outs = outs if task_type(text) == "report" else []

    def owned(p) -> bool:
        # normalised first: a `..` segment must not climb out of the Outputs folder (`build/out/../x` is not under `build/out`)
        np = os.path.normpath(p)
        return any(np == no or np.startswith(no + os.sep) for no in (os.path.normpath(o) for o in owned_outs))

    paths = [p for p in dict.fromkeys(paths_in(text) + outs + _done_work_paths(text)) if not owned(p)]
    under = [p for p in paths if _under_work(d, p)]
    bad = set(under) | set(gitx.ignored(repo, [p for p in paths if p not in under]))
    problems = [
        f"{OUTPUT_PATH_PREFIX} {tid}: output `{p}` is under the work folder or git-ignored, so it is never committed: write outputs to a tracked file or the task report"
        for p in paths
        if p in bad
    ]
    extra = [t for t in _field_tokens(text) if t not in paths and not owned(t)]
    problems += [
        f"{IGNORED_DONE_PREFIX} {tid}: path `{p}` on a Done, Goal or Test line is git-ignored, so it is never committed: name a tracked file or an ops-N step for the lead"
        for p in gitx.ignored(repo, extra)
    ]
    return problems
