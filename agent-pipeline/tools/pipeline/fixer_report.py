"""Fix reports of the auto-fixer: parse the header and the optional lines of a fix report, and find the changed files that are not committed."""

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from pipeline.configuration import (
    FIX_CAUSES,
    FIX_DECISION_KEY,
    FIX_FILES_KEY,
    FIX_FILES_SEP,
    FIX_FIXED,
    FIX_GIT_CMD,
    FIX_PARTIAL,
    FIX_PORCELAIN_COPY,
    FIX_PORCELAIN_NUL,
    FIX_PORCELAIN_PATH_AT,
    FIX_PORCELAIN_RENAME,
    FIX_PORCELAIN_STATUS_LEN,
    FIX_REOPENED,
    FIX_ROOT_CAUSE_KEY,
    FIX_STATUSES,
    FIX_TASK_RE,
    FIX_TOPLEVEL_CMD,
    FIX_UNCOMMITTED_NOTE,
)

HEADER_FIELDS = ("ask id", "step", "cause", "status", "proof command")
_FIELD_RE = re.compile(r"^(?P<key>[a-z ]+):[ \t]*(?P<value>.*?)[ \t]*$")

_LOOSE_DECISION_RE = re.compile(rf"^\W*{FIX_DECISION_KEY}\W*:\W*(?P<value>\w.*?)\s*$", re.IGNORECASE | re.MULTILINE)  # a decision line in any spelling
_ROOT_CAUSE_RE = re.compile(rf"^{FIX_ROOT_CAUSE_KEY}:[ \t]*(?P<value>{FIX_FIXED}|{FIX_TASK_RE})[ \t]*$", re.MULTILINE)
_LOOSE_OWNER_RE = re.compile(r"^\W*status\W*:.*owner", re.IGNORECASE | re.MULTILINE)  # a status line that names the owner


@dataclass(frozen=True, slots=True)
class FixHeader:
    ask_id: str
    step: str
    cause: str
    status: str
    proof: str


def parse_header(text: str) -> FixHeader | None:
    """Read the five header lines at the top of a fix report, in HEADER_FIELDS order.

    Returns None when a line is missing, out of order, empty, or when cause or status is not a known word.
    """
    lines = [line for line in text.splitlines() if line.strip()][: len(HEADER_FIELDS)]
    if len(lines) < len(HEADER_FIELDS):
        return None
    values: list[str] = []
    for want, line in zip(HEADER_FIELDS, lines, strict=True):
        m = _FIELD_RE.match(line)
        if m is None or m["key"] != want or not m["value"]:
            return None
        values.append(m["value"])
    header = FixHeader(ask_id=values[0], step=values[1], cause=values[2], status=values[3], proof=values[4])
    if header.cause not in FIX_CAUSES or header.status not in FIX_STATUSES:
        return None
    return header


def report_files(text: str) -> list[str]:
    """Read the files line of a fix report: the optional line right after the five header lines.

    Returns the paths in order, or [] when the header is invalid or the files line is absent.
    """
    if parse_header(text) is None:
        return []
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) <= len(HEADER_FIELDS):
        return []
    m = _FIELD_RE.match(lines[len(HEADER_FIELDS)])
    if m is None or m["key"] != FIX_FILES_KEY:
        return []
    return [p.strip() for p in m["value"].split(FIX_FILES_SEP) if p.strip()]


def report_decision(text: str) -> str | None:
    """Read the optional decision line of a fix report: the line after the header and the optional files line.

    Returns the text after the key, or None when the header is invalid, the line is absent or its value is empty.
    """
    if parse_header(text) is None:
        return None
    rest = [line for line in text.splitlines() if line.strip()][len(HEADER_FIELDS) :]
    if rest:
        m = _FIELD_RE.match(rest[0])
        if m is not None and m["key"] == FIX_FILES_KEY:
            rest = rest[1:]
    if not rest:
        return None
    m = _FIELD_RE.match(rest[0])
    if m is None or m["key"] != FIX_DECISION_KEY or not m["value"]:
        return None
    return m["value"]


def report_root_cause(text: str) -> str:
    """-> what became of the root cause, in one of the FIX_ROOT_CAUSE_FORMS; "" when the fix report does not say it."""
    m = _ROOT_CAUSE_RE.search(text)
    return m["value"] if m else ""


def note_partial(path: str, note: str = "") -> None:
    """Record in the fix report at `path` that its run ended partial: a root cause it calls fixed is open again (FIX_REOPENED),
    and `note` is its new last line."""
    text = Path(path).read_text(encoding="utf-8")
    if report_root_cause(text) == FIX_FIXED:
        text = _ROOT_CAUSE_RE.sub(f"{FIX_ROOT_CAUSE_KEY}: {FIX_REOPENED}", text, count=1)
    Path(path).write_text(text + (f"{note}\n" if note else ""), encoding="utf-8")


def report_question(text: str) -> tuple[bool, str | None]:
    """-> (True when only the owner can answer the ask of this fix report, its decision text or None).

    Read loosely, so a mistyped report never hides a question: a decision line counts anywhere, unless a valid header says fixed or partial
    (then it is a choice the fixer made itself). A status that names the owner counts without a decision line too.
    """
    header = parse_header(text)
    if header is not None and header.status in (FIX_FIXED, FIX_PARTIAL):
        return False, None
    decision = _LOOSE_DECISION_RE.search(text)
    return decision is not None or _LOOSE_OWNER_RE.search(text) is not None, decision["value"] if decision else None


def uncommitted(files: list[str], repo: Path) -> list[str]:
    """Return the files of the list that have a git status entry in repo (modified, added, deleted or untracked).

    Paths are relative to repo, which may sit below the top folder of its git repo. Raises CalledProcessError when git fails.
    """
    top = Path(_git_out(FIX_TOPLEVEL_CMD, repo).strip())
    base = Path(repo).resolve()
    dirty = _porcelain_paths(_git_out(FIX_GIT_CMD, repo))
    # porcelain paths are relative to the top folder: map each file to that form before the lookup
    return [f for f in files if Path(os.path.relpath(os.path.normpath(base / f), top)).as_posix() in dirty]


def _git_out(cmd: tuple[str, ...], repo: Path) -> str:
    """Stdout of a git call run in repo. Raises CalledProcessError when git fails."""
    return subprocess.run(cmd, cwd=repo, check=True, capture_output=True, text=True).stdout


def _porcelain_paths(out: str) -> set[str]:
    """Paths of a `git status --porcelain -z` output. A rename or copy entry is followed by its origin path, which is skipped."""
    entries = out.split(FIX_PORCELAIN_NUL)
    paths: set[str] = set()
    i = 0
    while i < len(entries):
        entry = entries[i]
        i += 1
        if len(entry) <= FIX_PORCELAIN_PATH_AT:
            continue
        paths.add(entry[FIX_PORCELAIN_PATH_AT:])
        status = entry[:FIX_PORCELAIN_STATUS_LEN]
        if FIX_PORCELAIN_RENAME in status or FIX_PORCELAIN_COPY in status:
            i += 1
    return paths


def uncommitted_note(files: list[str]) -> str:
    """Text naming the files that are not committed, for a fix report or a stderr line."""
    return FIX_UNCOMMITTED_NOTE.format(files=FIX_FILES_SEP.join(files))
