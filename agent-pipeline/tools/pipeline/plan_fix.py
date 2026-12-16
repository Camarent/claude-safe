"""cs-plan check --fix: repairs the mechanical findings of a stage folder.

A test file that a `mentions` finding names, and a tracked repo file that a `done-path` finding names, are added to the
task's Predicted paths. Then `plan_rewave.rewave` moves the tasks that the new paths allow earlier.
A path that HEAD does not track is never added (the Done: word may be a decoy).
"""

import os
import re

from . import task_text
from .configuration import TASK_FILE_RE
from .plan_check_task import check_test_refs
from .plan_check_test_lines import check_test_lines
from .plan_rewave import rewave
from .plan_test_autofix import head_path_exists
from .util import read_text, write_text

MENTIONS_RE = re.compile(r"^(task-\d+): test (\S+) mentions ")  # the finding check_test_refs writes for a test file
DONE_PATH_RE = re.compile(r"^done-path: (task-\d+): Done names (\S+) but Predicted paths does not list it$")
PREDICTED_LINE_RE = re.compile(r"^(Predicted paths:[ \t]*)(.*)$", re.MULTILINE)  # the first Predicted paths line of a task file


def _added_paths(d, tid, repo, exists) -> list[str]:
    """-> the paths TID's findings name that Predicted paths must list: each test file of a mentions finding, each tracked path of a done-path finding."""
    text = read_text(os.path.join(d, tid + ".md"))
    listed = set(" ".join(task_text.field(text, "Predicted paths")).replace(",", " ").split())
    added = [
        m[2]
        for msg in check_test_refs(d, tid, repo) + check_test_lines(d, tid, repo)
        if ((m := MENTIONS_RE.match(msg)) and m[1] == tid) or ((m := DONE_PATH_RE.match(msg)) and m[1] == tid and "/" in m[2] and exists(m[2]))
    ]
    return [p for p in dict.fromkeys(added) if p not in listed]


def _with_paths(text, paths) -> str:
    """-> TEXT with PATHS appended to its first Predicted paths line (a line that holds no path yet gets just them)."""
    return PREDICTED_LINE_RE.sub(lambda m: m[1] + ", ".join(filter(None, [m[2].strip(), *paths])), text, count=1)


def fix_stage(d, repo) -> list[str]:
    """-> ids of the tasks of stage folder D whose Predicted paths grew, in file order; then rewave runs on D. REPO is the repo the tasks run in."""
    exists = head_path_exists(repo)
    fixed = []
    for name in sorted(os.listdir(d)):
        if not re.match(TASK_FILE_RE, name):
            continue
        tid = name[: -len(".md")]
        paths = _added_paths(d, tid, repo, exists)
        if paths:
            path = os.path.join(d, name)
            write_text(path, _with_paths(read_text(path), paths))
            fixed.append(tid)
    if fixed:
        rewave(d)
    return fixed
