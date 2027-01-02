"""cmd_guard rule for the backlog queue file (BACKLOG_NOTES_PATH): an agent's Bash command may read it, only cs-backlog writes it."""

import fnmatch
import os
import re
import shlex
from collections.abc import Iterator, Sequence

from cmd_guard_queue_code import python_writes, script_writes
from pipeline.configuration import BACKLOG_NOTES_PATH, BACKLOG_WRAPPER
from pipeline.configuration.backlog import (
    BACKLOG_GLOB_CHARS,
    BACKLOG_PYTHON_WORDS,
    BACKLOG_SHELL_RUNNERS,
    QUEUE_CODE_FLAGS,
    QUEUE_COMMAND_OPENERS,
    QUEUE_GIT_WRITERS,
    QUEUE_IN_PLACE_CLUSTERS,
    QUEUE_LAST_OPERAND_WRITERS,
    QUEUE_OUTPUT_OPTION_READERS,
    QUEUE_OUTPUT_OPTIONS,
    QUEUE_RUN_WRAPPERS,
    QUEUE_WRITERS,
)
from pipeline.qrun_chain import strip_prefix
from pipeline.shellwords import (
    drop_redirects,
    heredoc_end,
    quote_undecided,
    redirect_targets,
    segments_of,
    strip_heredocs,
    substitution_bodies,
)

QUEUE_FOLDER, QUEUE_NAME = os.path.split(BACKLOG_NOTES_PATH)
VERSION_TAIL = re.compile(r"[\d.]+$")  # `python3.12`, `perl5.36`: the version of an interpreter word
QUOTE_MARKS = str.maketrans("", "", "'\"\\")
ASSIGNED = re.compile(r"(?<![^\s;&|(])([A-Za-z_]\w*)=([^\s;&|()]+)")  # a `NAME=value` word
SCRIPT_KINDS = {".py": "python", ".sh": "sh", ".bash": "bash", ".js": "node", ".mjs": "node", ".pl": "perl", ".rb": "ruby"}


def _is_queue(word: str, in_folder: bool) -> bool:
    """-> True when WORD is a path (or a glob) of the queue file: it ends in BACKLOG_NOTES_PATH, or is the file name after a cd into its folder (IN_FOLDER)."""
    path = os.path.normpath(word.strip("(){}"))
    folder, name = os.path.split(path)
    if not fnmatch.fnmatch(QUEUE_NAME, name):
        return False
    return os.path.basename(folder) == QUEUE_FOLDER or (in_folder and not folder)


def _is_folder(word: str) -> bool:
    return os.path.basename(os.path.normpath(word.strip("(){}"))) == QUEUE_FOLDER


def _words(text: str) -> list[str]:
    """-> the shell words of TEXT, quotes removed. A piece cut out of a longer quote does not parse: its words are then cut at the blanks."""
    try:
        return shlex.split(text)
    except ValueError:
        return text.translate(QUOTE_MARKS).split()


def _head(word: str) -> str:
    """-> the command name of WORD: no folder, no opening bracket, no version (`/usr/bin/python3.12` gives `python`)."""
    name = os.path.basename(word.lstrip("({"))
    return VERSION_TAIL.sub("", name) or name


def _calls(words: list[str]) -> Iterator[tuple[str, list[str]]]:
    """-> (command name, arguments) of each place in WORDS where a command may start: the first word, the one after a shell keyword or a bracket,
    and every word behind a wrapper such as sudo or xargs, whose options are not known here."""
    starts = (
        {0} | {i + 1 for i, w in enumerate(words) if w in QUEUE_COMMAND_OPENERS or w.endswith((")", "{"))} | {i for i, w in enumerate(words) if w[:1] == "("}
    )
    for start in sorted(starts):
        call, _env = strip_prefix(words[start:])
        if not call:
            continue
        yield _head(call[0]), call[1:]
        if _head(call[0]) in QUEUE_RUN_WRAPPERS:
            yield from ((_head(w), call[i + 1 :]) for i, w in enumerate(call) if i)


def _edits_in_place(name: str, args: Sequence[str]) -> bool:
    """-> True when ARGS of the editor NAME hold its in-place option, alone or in a cluster of flags (`-Ei.bak`, `-pi`); `-Mstrict` is no such cluster."""
    if name.endswith("awk"):
        return any(w == "inplace" or w.endswith("=inplace") or w == "-iinplace" for w in args)
    return any(w.startswith("--in-place") or re.match(QUEUE_IN_PLACE_CLUSTERS[name], w) for w in args)


def _output_option(args: Sequence[str], in_folder: bool) -> bool:
    """-> True when an output option of ARGS (`-o FILE`, `-oFILE`, `--output=FILE`) names the queue file."""
    for i, w in enumerate(args):
        option = next((o for o in QUEUE_OUTPUT_OPTIONS if w == o or w.startswith(o + "=") or (len(o) == len("-o") and w.startswith(o))), None)
        if option and _is_queue(w[len(option) :].lstrip("=") or " ".join(args[i + 1 : i + 2]), in_folder):
            return True
    return False


def _option_folders(args: Sequence[str]) -> list[str]:
    """-> the folders `-t DIR` and `--target-directory=DIR` of ARGS name."""
    return [w.partition("=")[2] for w in args if w.startswith("--target-directory=")] + [b for a, b in zip(args, args[1:], strict=False) if a == "-t"]


def _may_be_queue_name(word: str) -> bool:
    """-> True when a copy of WORD may carry the queue's file name: that name, a folder's whole content or a glob."""
    return os.path.basename(word) in ("", ".", QUEUE_NAME) or any(c in word for c in BACKLOG_GLOB_CHARS)


def _fills_folder(args: Sequence[str]) -> bool:
    """-> True when a copy or move with ARGS puts a file with the queue's name into the queue's folder (`-t DIR` or the last operand is the folder)."""
    operands = [w for w in args if not w.startswith("-")]
    into = _option_folders(args)
    sources = [w for w in operands if w not in into] if into else operands[:-1]
    return any(map(_is_folder, into or operands[-1:])) and any(map(_may_be_queue_name, sources))


def _find_writes(args: Sequence[str], in_folder: bool) -> bool:
    """-> True when a `find` over the queue's folder or file removes what it finds or hands it to a command that writes."""
    if not any(_is_folder(w) or _is_queue(w, in_folder) for w in args):
        return False
    return "-delete" in args or any(
        _head(w) in (*QUEUE_WRITERS, *QUEUE_IN_PLACE_CLUSTERS) for a, w in zip(args, args[1:], strict=False) if a[:4] in ("-exe", "-ok", "-okd")
    )


def _git_writes(args: Sequence[str], named: bool) -> bool:
    """-> True when git ARGS change the working copy of the queue file: a QUEUE_GIT_WRITERS subcommand that names it (NAMED)."""
    rest = list(args)
    while rest and rest[0].startswith("-"):
        del rest[: 2 if rest[0] in ("-C", "-c") else 1]
    return named and rest[:1] != [] and rest[0] in QUEUE_GIT_WRITERS


def _code_writes(name: str, code: str) -> bool:
    """-> True when CODE, run by the interpreter NAME, may change the queue file it names."""
    if QUEUE_NAME not in code:
        return False
    if name in BACKLOG_PYTHON_WORDS:
        return python_writes(code, lambda text: bool(queue_write_why(text)))
    return bool(queue_write_why(code)) if name in BACKLOG_SHELL_RUNNERS else script_writes(code)


def _file_command_writes(name: str, args: list[str], in_folder: bool, named: bool) -> bool:
    """-> True when the copy, move, remove or write command NAME changes the queue file with ARGS (NAMED: one of them is the file)."""
    if name in QUEUE_LAST_OPERAND_WRITERS:
        operands = [w for w in args if not w.startswith("-")]
        return _fills_folder(args) or any(_is_queue(w, in_folder) for w in operands[-1:])
    if name == "mv":
        return named or any(map(_is_folder, args[:-1])) or _fills_folder(args)
    return named or any(map(_is_folder, args))


def _runs_writing_code(name: str, args: list[str]) -> bool:
    """-> True when the interpreter NAME gets a program text in ARGS that changes the queue file."""
    return any(re.match(QUEUE_CODE_FLAGS[name], flag) and _code_writes(name, code) for flag, code in zip(args, args[1:], strict=False))


def _call_writes(name: str, args: list[str], in_folder: bool) -> bool:
    """-> True when the command NAME with ARGS changes the queue file."""
    named = any(_is_queue(w.removeprefix("of="), in_folder) for w in args)  # `dd of=FILE`
    if name in ("eval", "git", "find"):
        return bool(queue_write_why(" ".join(args))) if name == "eval" else _git_writes(args, named) if name == "git" else _find_writes(args, in_folder)
    if name in QUEUE_CODE_FLAGS and _runs_writing_code(name, args):
        return True
    if name in QUEUE_IN_PLACE_CLUSTERS or name.endswith("awk"):
        return named and _edits_in_place(name, args)
    if name in QUEUE_LAST_OPERAND_WRITERS or name in QUEUE_WRITERS:
        return _file_command_writes(name, args, in_folder, named)
    return name not in QUEUE_OUTPUT_OPTION_READERS and _output_option(args, in_folder)


# The opener of a heredoc with the rest of its line. It takes more than the shell does (strip_heredocs is exact): a text that may be code is read as code.
HEREDOC_LINE = re.compile(r"(<<-?\s*['\"]?(\w+)['\"]?)([^\n]*)\n")


def _heredocs(cmd: str) -> Iterator[tuple[str, str]]:
    """-> (the line that opens it, its body) of each heredoc of CMD."""
    at = 0
    while m := HEREDOC_LINE.search(cmd, at):
        end = heredoc_end(cmd, m.end(), m.group(2))
        at = m.end()
        if end >= 0:
            yield cmd[cmd.rfind("\n", 0, m.start()) + 1 : m.end()], cmd[m.end() : end].rstrip("\n").rpartition("\n")[0]
            at = end


def _heredoc_writes(cmd: str, bare: str) -> bool:
    """-> True when a heredoc of CMD is code that changes the queue file: an interpreter reads it, or it becomes a script file that BARE (CMD without
    the bodies) also runs. A body that only becomes a file is text."""
    for line, body in _heredocs(cmd):
        runners = [_head(w) for w in _words(drop_redirects(line))]
        for target in redirect_targets(line):
            kind = SCRIPT_KINDS.get(os.path.splitext(target)[1])
            if kind and any(target in w for w in _words(drop_redirects(bare))):
                runners.append(kind)
        if any(_code_writes(r, body) for r in runners if r in QUEUE_CODE_FLAGS or r in BACKLOG_SHELL_RUNNERS):
            return True
    return False


def _with_values(cmd: str) -> str:
    """-> CMD with `$NAME` replaced by the value a `NAME=path` word of CMD gives it, when that value names the queue file or its folder."""
    for name, value in ASSIGNED.findall(cmd):
        if QUEUE_FOLDER in value:
            path = value.translate(QUOTE_MARKS)  # it holds no backslash now, so it is a safe replacement text
            cmd = re.sub(rf"\$(?:{name}\b|\{{{name}\}})", path, cmd)
    return cmd


def _shell_writes(cmd: str) -> bool:
    """-> True when the shell text CMD changes the queue file."""
    cmd = _with_values(cmd)
    text = strip_heredocs(cmd)
    calls = [call for seg in segments_of(drop_redirects(text)) for call in _calls(_words(seg))]
    in_folder = any(name in ("cd", "pushd") and args and _is_folder(args[-1]) for name, args in calls)
    if any(_is_queue(target, in_folder) for target in redirect_targets(text)) or _heredoc_writes(cmd, text):
        return True
    return any(_call_writes(name, args, in_folder) for name, args in calls) or any(map(_shell_writes, substitution_bodies(text)))


def queue_write_why(cmd: str) -> str:
    """-> deny reason when CMD changes the queue file by a redirect, an in-place edit, a file or git command or a script text; else ''.
    A read passes. A text whose quotes do not close cannot be judged, so it is refused when it names the file. A path in a variable is followed
    only within CMD; a script file another call wrote is not read."""
    plain = cmd.translate(QUOTE_MARKS)
    if QUEUE_FOLDER not in plain and QUEUE_NAME not in plain:
        return ""
    undecided = BACKLOG_NOTES_PATH in plain and quote_undecided(strip_heredocs(cmd))
    if not undecided and not _shell_writes(cmd):
        return ""
    return (
        f"The queue file {BACKLOG_NOTES_PATH} is written only by {BACKLOG_WRAPPER}, which holds its lock. File an entry with `{BACKLOG_WRAPPER} add ...`; "
        f"read the open ones with `{BACKLOG_WRAPPER} list`."
    )
