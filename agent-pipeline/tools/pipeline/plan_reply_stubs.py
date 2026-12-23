"""plan check `reply-stubs:` (a warning, never an error): a task whose Goal or Done names a reply format change and quotes a reply marker (a backticked token ending in `:`) gets one line per tracked test file that holds that marker literally and that the task neither predicts nor lists in its `Affected tests:` line. Such a test pins the old reply text and the task would leave it red."""

import os
import re

from .plan_files import task_affected_tests, task_paths
from .task_text import done_block, lines
from .util import read_text

REPLY_FORMAT_RE = re.compile(r"(?:reply|report)[- ]format|reply line", re.I)  # the trigger phrases of a reply format change, with a space or a dash
MARKER_RE = re.compile(r"`([^`\n]*:)`")  # a backticked marker that ends in ':'
TEST_FILE_RE = re.compile(r"test_[^/]*\.py$")  # a test file name, repo-relative
PREFIX = "reply-stubs:"


def _markers(text) -> list[str]:
    """-> the distinct backticked markers ending in ':' of TEXT, in order."""
    out: list[str] = []
    for m in MARKER_RE.finditer(text):
        if m[1].strip() and m[1] not in out:
            out.append(m[1])
    return out


def _listed_names(text) -> set[str]:
    """-> every name the task's `Affected tests:` line lists, as written and by its bare file name."""
    names: set[str] = set()
    for item in task_affected_tests(text).split(","):
        words = item.replace("`", " ").split()
        if words:
            names.update((words[0], os.path.basename(words[0])))
    return names


def reply_stubs_problems(d, ents, repo, tracked) -> list[str]:
    """`reply-stubs:` warnings for the entries of ENTS whose Goal or Done names a reply format change and a marker; one per tracked test file (from TRACKED, the tracked_files of REPO) that holds the marker and is in neither the task's Predicted paths nor its Affected tests line. [] when TRACKED is None."""
    if tracked is None:
        return []
    test_files = sorted(path for _, path in tracked if TEST_FILE_RE.search(path))
    probs: list[str] = []
    for e in ents:
        text = read_text(os.path.join(d, e["id"] + ".md"))
        goal_done = " ".join([value for _, value in lines(text, "Goal")] + done_block(text))
        if not REPLY_FORMAT_RE.search(goal_done):
            continue
        markers = _markers(goal_done)
        if not markers:
            continue
        exempt = set(task_paths(d, e["id"])) | _listed_names(text)
        for path in test_files:
            if path in exempt or os.path.basename(path) in exempt:
                continue
            body = read_text(os.path.join(repo, path))
            for marker in markers:
                if marker in body:
                    probs.append(
                        f"{PREFIX} {e['id']}: {path} holds the reply marker `{marker}` and is neither predicted nor in Affected tests: list it or update it"
                    )
                    break
    return probs
