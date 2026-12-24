"""Diff slices for the auditors: the stage range diff cut into numbered patch files beside the audit context file.

    write_slices(repo, base, head, out_dir, part_chars, max_chars) -> Slices

Code files first, test files last (`is_test`). A file stays in one part unless it alone is longer than the part size: then it is cut at
line ends. Files past the total size are named as left out. Stale slice files are removed first. A git failure or an empty diff writes no
slice. Never raises on git or on the slice files: a failed write only leaves the slices out."""

import glob
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from pipeline.configuration import AUDIT_DIFF_SLICE_NAME, AUDITOR_DIFF_MAX_KEY, AUDITOR_DIFF_PART_KEY, PROJECT_DEFAULTS, ConfigError, project
from pipeline.util import swallowed
from search.leadparts import is_test
from search.lpcall import git_text

GIT_DIFF_TIMEOUT_S = 120  # seconds the stage range diff may take
FILE_START = re.compile(r"^(?=diff --git )", re.MULTILINE)  # a split point before each file's header


@dataclass(slots=True)
class Slices:
    """The slice files written: `parts` = (file name, paths the file holds) in order; `left_out` = paths past the total size."""

    parts: list[tuple[str, list[str]]] = field(default_factory=list)
    left_out: list[str] = field(default_factory=list)


def slice_settings(workspace) -> tuple[int, int]:
    """-> (part chars, total chars) from the project settings of WORKSPACE; the defaults without a workspace or with a broken pipeline.json."""
    cfg = dict(PROJECT_DEFAULTS)
    if workspace:
        try:
            cfg = project(workspace)
        except ConfigError as ex:
            swallowed("diff_slices.settings", ex)
    return cfg[AUDITOR_DIFF_PART_KEY], cfg[AUDITOR_DIFF_MAX_KEY]


def _file_pieces(text: str) -> list[tuple[str, str]]:
    """-> [(path, diff text of that file)] in git order."""
    pieces = []
    for piece in FILE_START.split(text):
        if piece:
            header = piece.split("\n", 1)[0]  # `diff --git a/<path> b/<path>`
            pieces.append((header.rsplit(" b/", 1)[-1], piece))
    return pieces


def _within_total(pieces: list[tuple[str, str]], max_chars: int) -> tuple[list[tuple[str, str]], list[str]]:
    """-> (pieces that fit the total in order, paths that do not fit)."""
    kept, left_out, room = [], [], max_chars
    for path, body in pieces:
        if len(body) <= room:
            kept.append((path, body))
            room -= len(body)
        else:
            left_out.append(path)
    return kept, left_out


def _cut_lines(text: str, part_chars: int) -> list[str]:
    """-> TEXT cut into chunks of at most PART_CHARS at line ends; one line longer than that stays whole."""
    chunks, cur = [], ""
    for line in text.splitlines(keepends=True):
        if cur and len(cur) + len(line) > part_chars:
            chunks.append(cur)
            cur = ""
        cur += line
    chunks.append(cur)
    return chunks


def _pack(pieces: list[tuple[str, str]], part_chars: int) -> list[tuple[list[str], str]]:
    """-> [(paths, body)] per slice part: whole files joined up to PART_CHARS; a file longer than that is cut into parts of its own."""
    parts: list[tuple[list[str], str]] = []
    paths: list[str] = []
    body = ""
    for path, text in pieces:
        if len(text) > part_chars:
            if body:
                parts.append((paths, body))
            chunks = _cut_lines(text, part_chars)
            parts.extend(([path], chunk) for chunk in chunks[:-1])
            paths, body = [path], chunks[-1]
            continue
        if body and len(body) + len(text) > part_chars:
            parts.append((paths, body))
            paths, body = [], ""
        paths = [*paths, path]
        body += text
    if body:
        parts.append((paths, body))
    return parts


def _remove_stale(out_dir: str) -> None:
    for old in glob.glob(os.path.join(glob.escape(out_dir), AUDIT_DIFF_SLICE_NAME.format(part="*"))):
        os.remove(old)


def _write_parts(out_dir: str, parts: list[tuple[list[str], str]]) -> list[tuple[str, list[str]]]:
    """Writes each part as AUDIT_DIFF_SLICE_NAME with its number; -> (name, paths) of the parts written. An OSError stops the writes, the parts so far stay."""
    written = []
    try:
        os.makedirs(out_dir, exist_ok=True)
        for n, (paths, body) in enumerate(parts, start=1):
            name = AUDIT_DIFF_SLICE_NAME.format(part=f"{n:02d}")
            Path(out_dir, name).write_text(body, encoding="utf-8")
            written.append((name, paths))
    except OSError as ex:
        swallowed("diff_slices.write", ex)
    return written


def write_slices(repo: str, base: str, head: str, out_dir: str, part_chars: int, max_chars: int) -> Slices:
    """Writes the diff of BASE..HEAD in REPO into slice files in OUT_DIR -> what was written. Stale slices go first; no diff, no slice."""
    try:
        _remove_stale(out_dir)
    except OSError as ex:
        swallowed("diff_slices.stale", ex)
    text = git_text(["-c", "core.quotepath=false", "diff", "--no-color", f"{base}...{head}"], repo, GIT_DIFF_TIMEOUT_S)
    pieces = _file_pieces(text)
    if not pieces:
        return Slices()
    kept, left_out = _within_total(sorted(pieces, key=lambda p: is_test(p[0])), max_chars)
    return Slices(_write_parts(out_dir, _pack(kept, part_chars)), left_out)
