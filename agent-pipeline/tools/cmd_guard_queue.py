"""cmd_guard rule for the backlog queue file (BACKLOG_NOTES_PATH): an agent's Bash command may read it, only cs-backlog writes it."""

import os
import re
import shlex
from collections.abc import Sequence

from pipeline.configuration import BACKLOG_NOTES_PATH, BACKLOG_WRAPPER
from pipeline.configuration.backlog import (
    BACKLOG_PYTHON_WORDS,
    QUEUE_IN_PLACE_EDITORS,
    QUEUE_LAST_OPERAND_WRITERS,
    QUEUE_WRITERS,
)
from pipeline.qrun_chain import strip_prefix
from pipeline.shellwords import strip_heredocs

QUOTED_SPAN = re.compile(r'''\\.|'[^']*'|"(?:\\.|[^"\\])*"''', re.S)
REDIRECT_OUT = re.compile(r">[>|&]?\s*")  # an output redirect operator, searched in text whose quoted spans are blanked
# python text that changes a file: an open in a write mode, a pathlib write, or an os or shutil call that replaces or removes one
PYTHON_WRITE = re.compile(
    r"open\([^)]*,\s*(?:mode\s*=\s*)?[\"'][rbt]*[wax+]|\.open\(\s*(?:mode\s*=\s*)?[\"'][rbt]*[wax+]"
    r"|\.write_(?:text|bytes)\(|\.unlink\(|\bos\.(?:replace|rename|remove|unlink|truncate)\(|\bshutil\.(?:move|copy\w*)\("
)
PYTHON_CALL = re.compile(rf"(?:^|[\s;&|(/])(?:{'|'.join(BACKLOG_PYTHON_WORDS)})\s[^\n]*(?:<<|(?<!\S)-\w*c\b)")  # python run on a heredoc or a -c text
QUEUE_FOLDER, QUEUE_NAME = os.path.split(BACKLOG_NOTES_PATH)


def _is_queue(word: str, in_folder: bool) -> bool:
    """-> True when WORD is a path of the queue file: it ends in BACKLOG_NOTES_PATH, or is the bare file name after a cd into its folder (IN_FOLDER)."""
    path = os.path.normpath(word)
    return path == BACKLOG_NOTES_PATH or path.endswith(f"/{BACKLOG_NOTES_PATH}") or (in_folder and path == QUEUE_NAME)


def _words(text: str) -> list[str]:
    """-> the shell words of TEXT, quotes removed; [] when its quotes are unbalanced."""
    try:
        return shlex.split(text)
    except ValueError:
        return []


def _redirects_to_queue(text: str, in_folder: bool) -> bool:
    """-> True when an output redirect of TEXT (a whole command, heredoc bodies gone) names the queue file. A quoted `>` is no redirect."""
    bare = QUOTED_SPAN.sub(lambda m: "_" * len(m.group(0)), text)
    return any(_is_queue(word, in_folder) for m in REDIRECT_OUT.finditer(bare) for word in _words(text[m.end() :])[:1])


def _edits_in_place(words: Sequence[str]) -> bool:
    return any(w.startswith("--in-place") or (w.startswith("-") and not w.startswith("--") and "i" in w) for w in words)


def _writes_queue(seg: str, in_folder: bool) -> bool:
    """-> True when the command of SEG changes the queue file: an in-place edit, a writer command that names it, or a copy onto it."""
    words, _env = strip_prefix(_words(seg.lstrip("({ ")))
    if not words:
        return False
    name, args = os.path.basename(words[0]), words[1:]
    named = [w for w in args if _is_queue(w.removeprefix("of="), in_folder)]  # `dd of=FILE`
    if name in QUEUE_IN_PLACE_EDITORS:
        return bool(named) and _edits_in_place(args)
    if name in QUEUE_LAST_OPERAND_WRITERS:
        return bool(args) and _is_queue(args[-1], in_folder)
    return name in QUEUE_WRITERS and bool(named)


def _python_writes_queue(cmd: str) -> bool:
    """-> True when CMD runs python on a heredoc or a -c text, names the queue file and holds a file write (PYTHON_WRITE)."""
    return QUEUE_FOLDER in cmd and QUEUE_NAME in cmd and bool(PYTHON_CALL.search(cmd)) and bool(PYTHON_WRITE.search(cmd))


def queue_write_why(cmd: str, segs: Sequence[str]) -> str:
    """-> deny reason when CMD (its segments SEGS) changes the queue file by a redirect, an in-place edit, a file command or a python text; else ''.
    A read passes. A path in a variable is not followed."""
    in_folder = any(w[:1] == ["cd"] and os.path.basename(os.path.normpath(w[-1])) == QUEUE_FOLDER for w in map(_words, segs))
    redirected = _redirects_to_queue(strip_heredocs(cmd), in_folder)  # the whole command: a cut at `|` would split `>|`
    if not redirected and not _python_writes_queue(cmd) and not any(_writes_queue(seg, in_folder) for seg in segs):
        return ""
    return (
        f"The queue file {BACKLOG_NOTES_PATH} is written only by {BACKLOG_WRAPPER}, which holds its lock. File an entry with `{BACKLOG_WRAPPER} add ...`; "
        f"read the open ones with `{BACKLOG_WRAPPER} list`."
    )
