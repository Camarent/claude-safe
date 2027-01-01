"""A fix that adds a limit is tried on the data of its finding.

A fix task once put a size cap on a snapshot whose finding named the dependency and build folders of a big project; its test set the cap low on a small
tree. The cap then skipped the very project of the incident, always. So a fix task whose Done text adds a limit needs a test that names data of the finding
it answers: a folder, a file or a size. A finding that names none is left to the planner's rule (LIMIT_RULE)."""

import os
import re

from .configuration import ORCH_LOG
from .configuration.entry_flow import FIX_LIMIT_PREFIX, LIMIT_PATTERN
from .fix_cover import answered_by, asked_of_task
from .open_findings import ref
from .plan_files import read_entries, task_paths
from .task_text import done_block
from .util import read_jsonl, read_text

_LIMIT_RE = re.compile(LIMIT_PATTERN, re.I)
_TEST_RE = re.compile(r"\b(?:tests?|tested|proof|proved|run on|runs on)\b", re.I)
_PART_RE = re.compile(r"\([^()]*\)|[^();]+")  # a remark in brackets, or the text between two of them or two semicolons
_CRITERION_RE = re.compile(r"(?=\bC\d+\b[^:;.]*:)")  # before each `C4 (A2):`
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)*")
_BARE_RE = re.compile(r"\s*\((tests?)\)", re.I)  # a remark that only says that the sentence before it has a test
_SIZE_RE = re.compile(r"\b\d[\d,.]*\s?(?:[kmgt]i?b|bytes|files|folders|lines|rows|entries|characters|seconds|minutes|hours|ms|s|%)(?!\w)", re.I)
_NAME_RE = re.compile(r"(?<![\w./-])\.?\w[\w.-]*(?:/[\w./-]*|[_.][\w./-]+)|(?<![\w./-])\.\w[\w-]*/?")  # a folder (`target/`), a path or a dotted name


def data_of(text: str, own: set[str]) -> set[str]:
    """-> the sizes, folders and files that finding TEXT names, without the names of the code files OWN the task changes."""
    stems = {part for path in own for part in (path, os.path.basename(path), os.path.splitext(os.path.basename(path))[0])}
    names = {name.rstrip(".,:/") for name in _NAME_RE.findall(text)}
    return {" ".join(size.split()) for size in _SIZE_RE.findall(text)} | {n for n in names if n and not any(n == s or n.startswith(s + ".") for s in stems)}


def _limits(done: str, findings: str) -> list[str]:
    """-> the parts of the DONE text that add a limit, without one whose number the FINDINGS themselves name."""
    found = []
    for part in _PART_RE.findall(done):
        if hit := _LIMIT_RE.search(part):
            number = _NUMBER_RE.match(part, hit.end() - 1)
            if not number or not re.search(rf"(?<![\d.,]){re.escape(number[0])}(?!\d)", findings):
                found.append(part.strip(" :"))
    return found


def _untried(done: str, rows: list[dict], own: set[str]) -> str:
    """-> what is missing in the DONE text of a fix task that answers the findings ROWS and changes the files OWN; "" when each limit is tried."""
    tests = [part for part in _PART_RE.findall(_BARE_RE.sub(r" \1", done)) if _TEST_RE.search(part)]
    for criterion in _CRITERION_RE.split(done):
        named = [row["text"] for row in rows if re.search(rf"\b{re.escape(row['id'])}\b", criterion)] or [row["text"] for row in rows]
        limits, data = _limits(criterion, " ".join(named)), data_of(" ".join(named), own)
        if limits and data and not any(name in part for part in tests for name in data):
            return (
                f"adds a limit (`{limits[0][:120]}`) and no test of its Done text uses the data of its finding: add a criterion that tries it on "
                f"{', '.join(sorted(data))} and says what the entry's case gives there"
            )
    return ""


def problems(texts: dict[str, str], asked: list[dict], paths: dict[str, list[str]]) -> list[str]:
    """-> one `fix-limit:` line per fix task of TEXTS that adds a limit and has no test part naming data of the finding it is for: the findings of ASKED that
    the criterion names, else all the task answers. PATHS: {task id: the files it changes}."""
    found = {}
    for tid, text in texts.items():
        names = answered_by(text, asked)
        found[tid] = _untried(" ".join(done_block(text)), [row for row in asked if ref(row) in names], set(paths.get(tid, [])))
    return [f"{FIX_LIMIT_PREFIX} {tid} {missing}" for tid, missing in found.items() if missing]


def stage_problems(d: str) -> list[str]:
    """-> the `fix-limit:` lines of every fix task of stage folder D, for `cs-plan check`."""
    evs, now = read_jsonl(os.path.join(d, ORCH_LOG), quiet=True), [e["id"] for e in read_entries(d)]
    found = []
    for tid in now:
        if asked := asked_of_task(evs, tid, now):
            found += problems({tid: read_text(os.path.join(d, f"{tid}.md"))}, asked, {tid: task_paths(d, tid)})
    return found
