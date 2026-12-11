"""plan check: the entries of a task's `Affected tests:` line and the Test lines of a report task name real paths.

check_affected_entries: each comma item of the line is `none`, empty, or one test file path: one word, a test file name (AFFECTED_TEST_NAME_RE, never a conftest module), and a file in the repo or a Predicted path of the stage. A bare name (no `/`, as affected.importers prints it) counts when a file of that name exists under the repo. Kind `affected-entry:`.
report_path_problems: a `Type: report` task whose Outputs path is under the work folder or git-ignored, named by its relative path on a Test line: the message gives the absolute path to use. Kind `report-path:`.
"""

import os
import re

from . import gitx, task_text
from .configuration import WORK_DIR
from .configuration.planning import (
    AFFECTED_ENTRY_PREFIX,
    AFFECTED_SKIP_FILE,
    AFFECTED_TEST_NAME_RE,
    IGNORED_DONE_TRIM,
    OUTPUTS_FIELD,
    REPORT_PATH_PREFIX,
)
from .plan_files import task_affected_tests, task_type
from .stagedir import workspace_of
from .util import read_text

AFFECTED_PATH_RE = re.compile(r"[\w.-]+(?:/[\w.-]+)*\.\w+")


def _basename_in_repo(repo, name) -> bool:
    """True when a file called `name` exists anywhere under the repo (affected.py prints bare names relative to its tests dir)."""
    for _, dirs, files in os.walk(repo):
        dirs[:] = [x for x in dirs if x != ".git"]
        if name in files:
            return True
    return False


def _covered(tok, paths) -> bool:
    """True when path TOK is one of PATHS (repo-relative, no trailing slash) or lies under one of them."""
    return any(tok == p or tok.startswith(p + "/") for p in paths)


def _entry_fault(tok, repo, stage) -> str:
    """-> why the one item TOK of an `Affected tests:` line is wrong, or "" when it is right. STAGE: the Predicted paths of every task of the stage."""
    if len(tok.split()) != 1 or not AFFECTED_PATH_RE.fullmatch(tok):
        return "is not one test file path (write one path, or none)"
    name = os.path.basename(tok)
    if name == AFFECTED_SKIP_FILE:
        return "is a pytest conftest module, not a test file (name the test file that runs it)"
    if not re.fullmatch(AFFECTED_TEST_NAME_RE, name):
        return "is not a test file (test_*, *_test, *.test or *.spec with an extension)"
    if _covered(tok, stage) or os.path.isfile(os.path.join(repo, tok)) or ("/" not in tok and _basename_in_repo(repo, tok)):
        return ""
    return "is not in the repo and in no stage task's Predicted paths (fix the path, or list the test file in Predicted paths)"


def check_affected_entries(d, tid, repo, stage=()) -> list[str]:
    """`affected-entry:` errors: each entry of task TID's `Affected tests:` line that is not `none`, empty or one valid test file path (see the module docstring). STAGE: the Predicted paths of every task of the stage, the task's own included."""
    text = read_text(os.path.join(d, tid + ".md"))
    paths = [p.rstrip("/") for p in stage]
    probs = []
    for item in task_affected_tests(text).split(","):
        tok = item.replace("`", " ").strip()
        if tok in ("", "none"):
            continue
        why = _entry_fault(tok, repo, paths)
        if why:
            probs.append(f"{AFFECTED_ENTRY_PREFIX} {tid}: Affected tests entry {tok!r} {why}")
    return probs


def _report_path_problem(d, tid, repo, p) -> str:
    """-> the `report-path:` error for output P named on a Test line, or "" when P lies inside the job worktree."""
    under = p == WORK_DIR or p.startswith(WORK_DIR + "/")
    if not under and not gitx.ignored(repo, [p]):
        return ""
    full = os.path.join(workspace_of(d), p) if under else os.path.join(repo, p)
    return f"{REPORT_PATH_PREFIX} {tid}: Test line names `{p}`, an output outside the job worktree (work folder or git-ignored): use the absolute path `{os.path.normpath(full)}`"


def report_path_problems(d, tid, repo) -> list[str]:
    """`report-path:` errors: a `Type: report` task TID whose Outputs path is under the work folder or git-ignored, and whose Test line names that path relative to the worktree. The message gives the absolute path to use (the work folder lives in the workspace, outside the job worktree). A tracked relative output passes."""
    text = read_text(os.path.join(d, tid + ".md"))
    if task_type(text) != "report":
        return []
    # both sides lose the same punctuation (a leading dot of a work path included)
    tests = {t.strip(IGNORED_DONE_TRIM) for line in task_text.field(text, "Test") for t in line.split()}
    outs = [i.strip().strip("` ") for line in task_text.field(text, OUTPUTS_FIELD) for i in line.split(",")]
    probs = []
    for p in dict.fromkeys(o for o in outs if o and not o.isdigit() and not os.path.isabs(o)):
        if p.strip(IGNORED_DONE_TRIM) in tests:
            msg = _report_path_problem(d, tid, repo, p)
            if msg:
                probs.append(msg)
    return probs
