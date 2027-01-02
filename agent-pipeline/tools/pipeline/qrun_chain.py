"""Head predicates of the qrun chain rule, shared by the hook (cmd_guard) and the plan check (plan_testcmd).

A `Test:` line (plan_testcmd) lets only `&&` follow a qrun call, and each later part is another qrun call or one simple read-only command.
The hook also lets plain parts follow (plain_part): a session reads the result that qrun prints.
"""

import os
import re

from .configuration import QRUN_CHAIN_READ_ONLY, QRUN_HEAD_WRAPPERS, QRUN_PATTERN, QRUN_PIPE_TAIL, QRUN_STATUS_WORDS, TIMEOUT_VALUE_FLAGS

QRUN_HEAD = re.compile(rf"(?:{QRUN_PATTERN})(?=\s|$)")  # the head of a qrun call: `python3 -I .../qrun.py`, a bare path to it, or cs-qrun
SUBSTITUTION = re.compile(r"\$\(|`|<\(")  # command substitution or process substitution runs a second command
REDIRECT = re.compile(r"[<>]")  # any redirect: a read-only tail may not write or read a file
STATUS_READ = re.compile(r"\$\{?\?|PIPESTATUS")  # `$?`, `${?}`: a part that reads or passes on the exit status
GROUP_MARKS = "{}()!"  # a part that opens or closes a group, or negates
VAR_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")  # a `VAR=value` word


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


def _after_timeout(words: list[str]) -> list[str]:
    """-> the words after `timeout [flags] DURATION` (the words start at `timeout`)."""
    words = words[1:]
    while words and words[0].startswith("-"):
        takes_value = words.pop(0) in TIMEOUT_VALUE_FLAGS
        if takes_value and words:
            words.pop(0)  # the value of `-k 5` or `-s TERM` is not the duration
    return words[1:]  # the duration


def strip_prefix(words: list[str]) -> tuple[list[str], bool]:
    """-> (words from the command head on, True when an env prefix, wrapper or VAR=value word was dropped)."""
    env = False
    while words:
        w = words[0]
        if w in QRUN_HEAD_WRAPPERS or w.startswith("-"):
            env = env or w == "env"
            words.pop(0)
        elif w == "timeout":
            words = _after_timeout(words)
        elif VAR_WORD.match(w):
            env = True
            words.pop(0)
        else:
            break
    return words, env


def command_head(segment: str) -> str:
    """-> the command text of one SEGMENT from the command word on: `FOO=1 env timeout 5 cs-qrun -- a` gives `cs-qrun -- a`. The hook and the plan check both read a qrun call through this."""
    return " ".join(strip_prefix(segment.lstrip("({ ").split())[0])
