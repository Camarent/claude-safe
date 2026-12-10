"""Fix reports of the auto-fixer: parse the header of a fix report, and add or extend the one later.md line per cause."""

import contextlib
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

from pipeline.configuration import FIX_CAUSES, FIX_STATUSES, LATER_NOTES_PATH

HEADER_FIELDS = ("ask id", "step", "cause", "status", "proof command")
REPORTS_SEP = ", "
_FIELD_RE = re.compile(r"^(?P<key>[a-z ]+):[ \t]*(?P<value>.*?)[ \t]*$")
_LATER_RE = re.compile(r"^- (?P<date>\S+) \[(?P<cause>[^\]]+)\] (?P<sentence>.*?) \| reports: (?P<reports>.*)$")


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


def add_later_line(path: str | None, date: str, cause: str, sentence: str, report_path: str) -> bool:
    """Add one later.md line for a cause, or add report_path to the existing line of the same cause and sentence.

    Returns True when a new line was appended, False when an existing line was kept or extended.
    A None path means LATER_NOTES_PATH, relative to the working directory. A missing file is created.
    """
    if cause not in FIX_CAUSES:
        raise ValueError(f"unknown fix cause: {cause!r}")
    if not _is_one_line(sentence) or not _is_one_line(report_path):
        raise ValueError("a later line takes one line of text")
    target = Path(path or LATER_NOTES_PATH)
    lines = target.read_text(encoding="utf-8").splitlines() if target.exists() else []
    for i, line in enumerate(lines):
        m = _LATER_RE.match(line)
        if m is None or m["cause"] != cause or m["sentence"] != sentence:
            continue
        if report_path not in m["reports"].split(REPORTS_SEP):
            lines[i] = f"{line}{REPORTS_SEP}{report_path}"
            _write(target, lines)
        return False
    lines.append(f"- {date} [{cause}] {sentence} | reports: {report_path}")
    _write(target, lines)
    return True


def _is_one_line(text: str) -> bool:
    """True when text has no line break of any kind (str.splitlines splits on \\r, \\x0b, \\x1c-\\x1e, \\x85, \\u2028, \\u2029 too)."""
    return text.splitlines() == [text]


def _write(target: Path, lines: list[str]) -> None:
    """Replace the file with lines through a temp file in the same directory, so a crash never leaves a half-written file."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=target.parent, prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        os.replace(tmp, target)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp)
        raise
