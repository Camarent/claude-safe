"""gate_failures: the test ids a gate's qrun output names, and whether a job run fails only tests its stage base fails too."""

import collections
import functools
import os
import re

from pipeline.configuration import FAIL_IDS_SHOWN, QRUN_CUT_MARK, QRUN_FAIL_HEAD_RE
from pipeline.lang_failures import failures, incomplete, is_progress, read_failures, stops

# the upper folders of an absolute path (the last one stays): the job worktree and the base differ there
ABSOLUTE_DIRS_RE = re.compile(r"(?<![\w.])/(?:[^\s:/]+/)+(?=[^\s:/]+/)")
NUMBER_RE = re.compile(r"(?<![A-Za-z\d.])\d+(?:\.\d+)?")
PATH_LINE_RE = re.compile(r"(\.[A-Za-z]\w*):\d+\b")  # a.py:12
# what differs between two runs of the same finding: where it stands, how long the run took, how many clean files it saw
POSITION_RES = tuple(
    re.compile(rx)
    for rx in (
        r"@@ [-+,\d ]+ @@",  # a diff hunk
        r"\b\d{4}-\d\d-\d\d(?:[T ]\d\d:\d\d(?::\d\d(?:[.,]\d+)?)?Z?)?|\b\d\d:\d\d:\d\d(?:[.,]\d+)?\b|\b0x[0-9a-fA-F]+\b",  # a time, an address
        r"^\d+(?::\d+)?(?=\s*\|)|^\d+:\d+\b",  # a source line number before `|`, an eslint finding
        r"(?<=\S):\d+(?::\d+|(?=:))",  # path:12:3 and path:12:
        r"\(\d+,\s?\d+\)",  # tsc: a.ts(12,5)
        r"(?i)\b(?:line|col|column) \d+\b|\blines \d+\s?-\s?\d+\b",
        r"\b\d+(?:\.\d+)?\s?(?:ms|s|secs?|seconds)\b",
        r"\b\d+ (?:source )?files? (?:already formatted|left unchanged|would be left unchanged|checked|analyzed)|\(checked \d+ source files?\)",
    )
)


FINDING_RE = re.compile(r"(?i)error|fail|warn|coverage|\w:\d+")  # the line to show among several that nothing explains


def full_text(text):
    """-> the whole output of one qrun run, read from the full log its head line names: qrun shows a red run in parts. Without a readable log it is TEXT,
    or None when TEXT is cut (QRUN_CUT_MARK)."""
    head = re.search(QRUN_FAIL_HEAD_RE, text)
    try:
        with open(head.group(1) if head else "", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None if QRUN_CUT_MARK in text else text


def new_finding(job_text, base_text, job_root="", base_root=""):
    """-> what the red job run shows that the red base run does not, "" when it shows nothing new: only then is the gate red for old reasons.
    Each part of the job's output must be known on the base: each failed test (as often as the base names it), each early end, and each line that is neither
    a failed test, its details nor the progress of the run (_findings): a lint, type or coverage finding beside the tests. A line the base has not, or one
    whose number is worse than the base's (a complexity, a size, a count above it, a coverage below it), is new. The other way round, a base that names
    tests while the job names none was not the same run. JOB_ROOT and BASE_ROOT are the folders the runs checked.
    The output is read from its full log (full_text); a cut output whose full log is unreadable shows nothing for sure."""
    job_full, base_full = full_text(job_text), full_text(base_text)
    if job_full is None or base_full is None:
        return "its output is cut and the full log cannot be read"
    (job, job_lines), (base, base_lines) = (_read(text, root) for text, root in ((job_full, job_root), (base_full, base_root)))
    ids, known_ids = (collections.Counter(f.id for f in found) for found in (job, base))
    if new := ids - known_ids:
        return f"{next(iter(new))} fails"
    if known_ids and not ids:
        return "it names no failed test, the base does"
    if ended := stops(job_full) - stops(base_full):
        return next(iter(ended))
    known = _findings(base_lines, bool(ids))
    return next((f"`{shown}`" for line, (shown, found) in _findings(job_lines, bool(ids)).items() if not _covered(found, known.get(line, ("", []))[1])), "")


def unexplained(text):
    """-> the first part of the red output TEXT that is neither a failed test, its details nor the progress of the run, "" when there is none: only then do
    the failed tests alone explain the red."""
    whole = full_text(text)
    if whole is None:
        return "its output is cut"
    left = [line.strip() for line in _read(whole, "")[1] if line.strip() and not is_progress(line)]
    return next((line for line in left if FINDING_RE.search(line)), left[0] if left else "")


def _read(text, root):
    """-> (the failures a run names, its other lines) with the checkout folder ROOT cut out of every path."""
    bare = re.sub(QRUN_FAIL_HEAD_RE, "", text)
    for folder in sorted({r.rstrip("/") for r in (root, os.path.realpath(root)) if r}, key=len, reverse=True) if root else []:
        bare = re.sub(re.escape(folder) + r"(?:/|(?![\w.-]))", "", bare)
    return read_failures(bare)


def _findings(lines, named=False):
    """-> {line with its numbers blanked: (the line as it stands, the numbers of each such line)} of the LINES of a run,
    comparable between two checkouts: the upper folders of
    an absolute path are removed, positions and durations (POSITION_RES) blanked. A rule code such as F401 is no number. Lines that only tell the progress
    of the run are left out, unless there are no others and the run names no failed test (NAMED). Of a coverage, less is worse: its numbers are negated."""
    found: dict[str, tuple[str, list[list[float]]]] = {}
    for raw in [line for line in lines if not is_progress(line)] or ([] if named else lines):
        placed = PATH_LINE_RE.sub(r"\1@", ABSOLUTE_DIRS_RE.sub("", raw).strip())
        line = functools.reduce(lambda out, rx: rx.sub("@", out), POSITION_RES, placed)
        if line:
            sign = -1 if "coverage" in line.lower() else 1
            found.setdefault(NUMBER_RE.sub("0", line), (raw.strip(), []))[1].append([sign * float(n) for n in NUMBER_RE.findall(line)])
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
    """-> every failing test id a gate's output names, unique, not cut to FAIL_IDS_SHOWN. qrun's head line is no id."""
    return [f.id for f in failures(re.sub(QRUN_FAIL_HEAD_RE, "", text))]


def failing_ids(text):
    """-> the failing test ids a gate's output names, unique, at most FAIL_IDS_SHOWN."""
    return failing_test_ids(text)[:FAIL_IDS_SHOWN]


def unseen(text):
    """-> what a red run may hide although every failure it names is known, "" when nothing: it ended early, or it names only a whole file or program."""
    whole = full_text(text) or text
    names = [f.id for f in failures(re.sub(QRUN_FAIL_HEAD_RE, "", whole)) if f.whole]
    parts = [f"it names no single test of {', '.join(names[:FAIL_IDS_SHOWN])}"] if names else []
    return "; ".join([*([why] if (why := incomplete(whole)) else []), *parts])
