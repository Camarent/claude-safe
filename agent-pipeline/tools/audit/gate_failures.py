"""gate_failures: the test ids a gate's qrun output names, and whether a job run fails only tests its stage base fails too."""

import collections
import functools
import os
import re

from pipeline.configuration import FAIL_ID_RES, FAIL_IDS_SHOWN, QRUN_CUT_MARK, QRUN_FAIL_HEAD_RE

# the upper folders of an absolute path (the last one stays): the job worktree and the base differ there
ABSOLUTE_DIRS_RE = re.compile(r"(?<![\w.])/(?:[^\s:/]+/)+(?=[^\s:/]+/)")
NUMBER_RE = re.compile(r"(?<![A-Za-z\d.])\d+(?:\.\d+)?")
PATH_LINE_RE = re.compile(r"(\.[A-Za-z]\w*):\d+\b")  # a.py:12
# what differs between two runs of the same finding: where it stands, how long the run took, how many clean files it saw
POSITION_RES = tuple(
    re.compile(rx)
    for rx in (
        r"@@ [-+,\d ]+ @@",  # a diff hunk
        r"^\d+(?::\d+)?(?=\s*\|)|^\d+:\d+\b",  # a source line number before `|`, an eslint finding
        r"(?<=\S):\d+(?::\d+|(?=:))",  # path:12:3 and path:12:
        r"\(\d+,\s?\d+\)",  # tsc: a.ts(12,5)
        r"(?i)\b(?:line|col|column) \d+\b|\blines \d+\s?-\s?\d+\b",
        r"\b\d+(?:\.\d+)?\s?(?:ms|s|secs?|seconds)\b",
        r"\b\d+ (?:source )?files? (?:already formatted|left unchanged|would be left unchanged|checked|analyzed)|\(checked \d+ source files?\)",
    )
)


def full_text(text):
    """-> the whole output of one qrun run, or None when the output is cut (QRUN_CUT_MARK) and the full log its head line names cannot be read."""
    if QRUN_CUT_MARK not in text:
        return text
    head = re.search(QRUN_FAIL_HEAD_RE, text)
    if not head:
        return None
    try:
        with open(head.group(1), encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def same_failures(job_text, base_text, job_root="", base_root=""):
    """-> True when the job run fails only tests the base run fails too.
    Both runs must name test ids or both must name none: a job naming ids the base does not, or a base naming ids the job does not, is not cleared.
    Two runs that name no test id (lint, type check) are compared by their finding lines (_findings): a line the base has not, or one whose number (a
    complexity, a size, a count) is above the base's, is the job's own. JOB_ROOT and BASE_ROOT are the folders the runs checked.
    A cut output is read from its full log (full_text); an output whose full log is unreadable is never cleared."""
    job_full, base_full = full_text(job_text), full_text(base_text)
    if job_full is None or base_full is None:
        return False
    job, base = failing_test_ids(job_full), failing_test_ids(base_full)
    if not job and not base:
        known = _findings(base_full, base_root)
        return all(_covered(found, known.get(line, [])) for line, found in _findings(job_full, job_root).items())
    return bool(job) == bool(base) and set(job) <= set(base)


def _findings(text, root):
    """-> {line with its numbers blanked: the numbers of each such line} of a run, comparable between two checkouts: ROOT and the upper folders of
    any other absolute path are removed, positions and durations (POSITION_RES) blanked. A rule code such as F401 is no number."""
    found = collections.defaultdict(list)
    roots = sorted({r.rstrip("/") + "/" for r in (root, os.path.realpath(root)) if r}, key=len, reverse=True) if root else []
    for raw in re.sub(QRUN_FAIL_HEAD_RE, "", text).splitlines():
        bare = functools.reduce(lambda out, r: out.replace(r, ""), roots, raw)
        placed = PATH_LINE_RE.sub(r"\1@", ABSOLUTE_DIRS_RE.sub("", bare).strip())
        line = functools.reduce(lambda out, rx: rx.sub("@", out), POSITION_RES, placed)
        if line:
            found[NUMBER_RE.sub("0", line)].append([float(n) for n in NUMBER_RE.findall(line)])
    return found


def _covered(found, known):
    """-> True when each number row of FOUND has its own row in KNOWN with no smaller number: the base has as many such findings, none milder."""
    left = sorted(known)
    for row in sorted(found, reverse=True):
        match = next((k for k in left if all(a <= b for a, b in zip(row, k, strict=True))), None)
        if match is None:
            return False
        left.remove(match)
    return True


def failing_test_ids(text):
    """-> every failing test id a gate's output names (FAIL_ID_RES), in order, unique, not cut to FAIL_IDS_SHOWN. qrun's head line is no id."""
    body = re.sub(QRUN_FAIL_HEAD_RE, "", text)
    return list(dict.fromkeys(m for rx in FAIL_ID_RES for m in re.findall(rx, body)))


def failing_ids(text):
    """-> the failing test ids a gate's output names (FAIL_ID_RES), in order, unique, at most FAIL_IDS_SHOWN."""
    return failing_test_ids(text)[:FAIL_IDS_SHOWN]
