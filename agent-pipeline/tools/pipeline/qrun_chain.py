"""Head predicates of the qrun chain rule, shared by the hook (cmd_guard) and the plan check (plan_testcmd).

A `Test:` line (plan_testcmd) lets only `&&` follow a qrun call, and each later part is another qrun call or one simple read-only command.
The hook also lets plain parts follow (plain_part): a session reads the result that qrun prints.
"""

import os
import re
import shlex
from collections.abc import Sequence

from .configuration import QRUN_CHAIN_READ_ONLY, QRUN_PATTERN, QRUN_PIPE_TAIL, QRUN_STATUS_WORDS
from .configuration.wrappers import (
    CONTROL_CLOSERS,
    CONTROL_INNER,
    ENV_FOLDER_OPTS,
    ENV_SPLIT_OPTS,
    ENV_SPLIT_PREFIXES,
    PREFIX_WORDS,
    WRAPPER_POSITIONAL,
    WRAPPER_VALUE_OPTS,
)

QRUN_HEAD = re.compile(rf"(?:{QRUN_PATTERN})(?=\s|$)")  # the head of a qrun call: `python3 -I .../qrun.py`, a bare path to it, or cs-qrun
SUBSTITUTION = re.compile(r"\$\(|`|<\(")  # command substitution or process substitution runs a second command
REDIRECT = re.compile(r"[<>]")  # any redirect: a read-only tail may not write or read a file
STATUS_READ = re.compile(r"\$\{?\?|PIPESTATUS")  # `$?`, `${?}`: a part that reads or passes on the exit status
GROUP_MARKS = "{}()!"  # a part that opens or closes a group, or negates
VAR_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")  # a `VAR=value` word

REDIRECT_WORD_RE = re.compile(
    r"^(?:\d*|&)[<>]"
)  # a leading redirect word: `>o`, `2>/dev/null`, `<docs`, `&>o`; its target is the next word when the operator stands alone
REDIRECT_OP_ALONE_RE = re.compile(r"^(?:\d*|&)(?:[<>]{1,2}&?|[<>]\|)$")  # a redirect operator with its target in the next word: `>`, `2>`, `>>`, `>&`, `&>`


def is_qrun(head: str) -> bool:
    """-> True when HEAD (the command text from the command word on) opens with a qrun call."""
    return bool(QRUN_HEAD.match(head))


def is_read_only(head: str) -> bool:
    """-> True when the first word of HEAD, by basename (`/bin/ls` counts as `ls`), is in QRUN_CHAIN_READ_ONLY."""
    words = head.split()
    return bool(words) and os.path.basename(words[0]) in QRUN_CHAIN_READ_ONLY


def read_only_tail(head: str, text: str) -> bool:
    """-> True when one `&&` tail is a read-only command (HEAD) and TEXT has no redirect and no substitution."""
    return is_read_only(head) and not REDIRECT.search(text) and not SUBSTITUTION.search(text)


def plain_part(head: str, text: str) -> bool:
    """-> True when one part after a qrun call (HEAD, TEXT) leaves the result of the run as it is: no word that sets the exit status (QRUN_STATUS_WORDS),
    no read of `$?`, no redirect, no substitution, no group or shell keyword around it."""
    words = head.split()
    if not words or os.path.basename(words[0]) in QRUN_STATUS_WORDS or words[0][0] in GROUP_MARKS:
        return False
    return not (REDIRECT.search(text) or SUBSTITUTION.search(text) or STATUS_READ.search(text))


def pipe_tail_ok(head: str, text: str) -> bool:
    """-> True when the last part of a pipe after qrun (HEAD, TEXT) is one of QRUN_PIPE_TAIL and is a read-only tail (read_only_tail)."""
    words = head.split()
    return bool(words) and os.path.basename(words[0]) in QRUN_PIPE_TAIL and read_only_tail(head, text)


def _split_value(words: list[str]) -> list[str]:
    """-> the words `env -S TEXT` runs (WORDS start at the option): those of TEXT, then the rest."""
    word = words[0]
    if word in ENV_SPLIT_OPTS:
        text, rest = " ".join(words[1:2]), words[2:]
    else:
        text, rest = word.removeprefix(next(p for p in reversed(ENV_SPLIT_PREFIXES) if word.startswith(p))), words[1:]
    try:
        return [*shlex.split(text), *rest]
    except ValueError:  # a text cut at its blanks: the quote mark is no part of the word
        return [text.strip("'\""), *rest]


def _folder_value(words: Sequence[str]) -> list[str]:
    """-> the folder that the env option WORDS[0] names (`-C DIR`, `-CDIR`, `--chdir=DIR`), [] for another option."""
    name, eq, value = words[0].partition("=")
    if name in ENV_FOLDER_OPTS:
        return [value] if eq else list(words[1:2])
    return [words[0][2:]] if words[0].startswith(ENV_FOLDER_OPTS[0]) else []


def _prefix(words: Sequence[str]) -> tuple[list[str], bool, list[str]]:
    """-> (WORDS from the command head on, True when they set the environment, the folders `env -C DIR` moves into): assignments, redirects and PREFIX_WORDS
    with their options go. `env` alone counts as setting it, unless it only names a folder."""
    rest = list(words)
    owner, pending, assigned, folders, env_word = "", 0, False, [], False
    while rest:
        word, name = rest[0], os.path.basename(rest[0])
        drop = 1
        if VAR_WORD.match(word):
            assigned = True
        elif REDIRECT_WORD_RE.match(word):
            drop = 2 if REDIRECT_OP_ALONE_RE.match(word) else 1
        elif name in PREFIX_WORDS:
            owner, pending, env_word = name, WRAPPER_POSITIONAL.get(name, 0), env_word or name == "env"
        elif owner == "env" and word.startswith(ENV_SPLIT_PREFIXES + ENV_SPLIT_OPTS):
            rest, drop = _split_value(rest), 0
        elif word.startswith("-"):
            folders += _folder_value(rest) if owner == "env" else []
            drop = 2 if word in WRAPPER_VALUE_OPTS.get(owner, ()) else 1
        elif pending:
            pending -= 1
        else:
            break
        del rest[:drop]
    return rest, assigned or (env_word and not folders), folders


def strip_prefix(words: list[str]) -> tuple[list[str], bool]:
    """-> (words from the command head on, True when an env prefix or a VAR=value word was dropped)."""
    rest, env, _folders = _prefix(words)
    return rest, env


def prefix_folders(words: Sequence[str]) -> list[str]:
    """-> the folders the `env -C DIR` before the command of WORDS moves into, in their order."""
    return _prefix(words)[2]


CASE_ARM = re.compile(r"[^$(`]*\)")  # the pattern of a case arm: `a)`, `*)`
FUNCTION_HEAD = re.compile(r"[\w-]+\(\)")
GROUP_END = "}"


def _close(word: str, open_ends: list[tuple[str, bool]]) -> bool:
    """-> True when WORD ends an open structure: that one and what stands open in it leave OPEN_ENDS."""
    at = next((i for i in reversed(range(len(open_ends))) if open_ends[i][0] == word.rstrip(")")), None)
    if at is None:
        return False
    del open_ends[at:]
    return True


def _opens(words: list[str]) -> tuple[str, bool, int] | None:
    """-> (closing word, True for more than a plain group, count of words of its head) of the structure WORDS start with, None when they start none."""
    word = words[0]
    if word in CONTROL_CLOSERS:
        names_words = word in ("for", "select", "case")  # their other words are no command, but for what follows the first arm of a case
        arm = next((i + 1 for i, w in enumerate(words) if word == "case" and w.endswith(")")), len(words))
        return CONTROL_CLOSERS[word], True, arm if names_words else 1
    if FUNCTION_HEAD.fullmatch(word):
        return GROUP_END, True, 2 if words[1:2] == ["{"] else 1
    return (GROUP_END, False, 1) if word == "{" else None


def _leading_controls(segment: str, open_ends: list[tuple[str, bool]]) -> tuple[str, bool]:
    """-> (SEGMENT without the shell words of a control structure it starts with, True when a `!` was one). OPEN_ENDS, the closing word of each structure
    that is open and whether it is more than a group, is brought up to date."""
    words, negated = segment.lstrip("( ").split(), False
    while words:
        opened = _opens(words)
        if opened:
            open_ends.append(opened[:2])
            words = words[opened[2] :]
            continue
        arm = open_ends[-1:] == [(CONTROL_CLOSERS["case"], True)] and CASE_ARM.fullmatch(words[0])
        if not (arm or words[0] in CONTROL_INNER or _close(words[0], open_ends)):
            break
        negated = negated or words[0] == "!"
        words = words[1:]
    return " ".join(words), negated


def inside_control(segments: Sequence[str]) -> list[str]:
    """-> for each of SEGMENTS, the parts of one command line, its command text when it stands inside a loop, an `if`, a `case`, a function or behind `!`;
    "" for every other part."""
    open_ends: list[tuple[str, bool]] = []
    found = []
    for segment in segments:
        head, negated = _leading_controls(segment, open_ends)
        found.append(head if negated or any(control for _end, control in open_ends) else "")
    return found


def drop_controls(segment: str) -> str:
    """-> SEGMENT, its quotes and blanks kept, without an opening bracket and the shell words of a control structure it starts with."""
    text = segment.lstrip("( ")
    gone = len(text.split()) - len(_leading_controls(segment, [])[0].split())
    return re.sub(rf"^\s*(?:\S+\s*){{{gone}}}", "", text, count=1) if gone else text


def command_head(segment: str) -> str:
    """-> the command text of one SEGMENT from the command word on: `FOO=1 env timeout 5 cs-qrun -- a` gives `cs-qrun -- a`. The hook and the plan check both read a qrun call through this."""
    return " ".join(strip_prefix(segment.lstrip("({ ").split())[0])
