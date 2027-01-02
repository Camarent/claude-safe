"""Head predicates of the qrun chain rule, shared by the hook (cmd_guard) and the plan check (plan_testcmd).

A `Test:` line (plan_testcmd) lets only `&&` follow a qrun call, and each later part is another qrun call or one simple read-only command.
The hook also takes `;` and a new line there (may_follow): a session reads the result that qrun prints.
"""

import os
import re
import shlex
from collections.abc import Sequence
from typing import NamedTuple

from .configuration import QRUN_CHAIN_READ_ONLY, QRUN_PATTERN, QRUN_PIPE_TAIL, QRUN_SEQUENCE_READ_ONLY, QRUN_SHELL_ENDERS, QRUN_WRAPPER
from .configuration.wrappers import (
    CONTROL_CLOSERS,
    CONTROL_INNER,
    ENV_END_OPT,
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
QUOTE_MARK = re.compile(r"['\"\\]")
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


def may_follow(head: str, text: str, operator: str) -> bool:
    """-> True when one part after a qrun call (HEAD, TEXT), joined by OPERATOR, leaves the result of the run as it is: a read-only command with no redirect,
    no substitution and no read of `$?`. Behind `;` or a new line `test` is none: it sets the exit status."""
    words = head.split()
    if operator != "&&" and words and os.path.basename(words[0]) not in QRUN_SEQUENCE_READ_ONLY:
        return False
    return read_only_tail(head, text) and not STATUS_READ.search(text)


def pipe_tail_ok(head: str, text: str) -> bool:
    """-> True when the last part of a pipe after qrun (HEAD, TEXT) is one of QRUN_PIPE_TAIL and is a read-only tail (read_only_tail)."""
    words = head.split()
    return bool(words) and os.path.basename(words[0]) in QRUN_PIPE_TAIL and read_only_tail(head, text)


def unquoted(word: str) -> str:
    """-> WORD, cut from a text at its blanks, without the quotes and escapes the shell removes; WORD itself when a quote in it runs on."""
    if not QUOTE_MARK.search(word):
        return word
    try:
        plain = shlex.split(word)
    except ValueError:
        return word
    return plain[0] if len(plain) == 1 and plain[0] else word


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


def option_value(words: Sequence[str], value_opts: Sequence[str]) -> tuple[str, str, int]:
    """-> (the option of VALUE_OPTS that WORDS[0] is, its value, the count of words it takes): `-C DIR`, `-CDIR`, `-iC DIR`, `--chdir=DIR`, `--chd DIR`.
    ("", "", 1) for an option without a value."""
    word, after = words[0], words[1] if len(words) > 1 else ""
    if word.startswith("--"):
        name, eq, value = word.partition("=")
        full = next((opt for opt in value_opts if len(name) > len("--") and opt.startswith(name)), "")
        return (full, value, 1) if full and eq else (full, after, 2) if full else ("", "", 1)
    for at, letter in enumerate(word[1:], start=1):
        if f"-{letter}" in value_opts:
            value = word[at + 1 :]
            return (f"-{letter}", value, 1) if value else (f"-{letter}", after, 2)
    return "", "", 1


class Prefix(NamedTuple):
    """What stands before a command: the WORDS from the command on, whether it changes the environment (ENV), the FOLDERS that `env -C DIR` moves into and the
    prefix words that were dropped (NAMES)."""

    words: list[str]
    env: bool
    folders: list[str]
    names: list[str]


def _changes_env(word: str, folder_option: str) -> bool:
    """-> True when the option WORD of env does more than name a folder (with FOLDER_OPTION) or end the options: `-i`, `-uX`, `-iC DIR`."""
    return not word.startswith(folder_option[:3]) if folder_option else word != ENV_END_OPT


def read_prefix(words: Sequence[str]) -> Prefix:
    """-> the Prefix of WORDS: assignments, redirects and PREFIX_WORDS with their options go. `env` counts as a change of the environment unless it only names
    a folder."""
    rest = list(words)
    owner, pending, changed, folders, names = "", 0, False, [], []
    bare = False  # an `env` that has named no folder yet
    while rest:
        word, name, drop = rest[0], os.path.basename(rest[0]), 1
        if VAR_WORD.match(word):
            changed = True
        elif REDIRECT_WORD_RE.match(word):
            drop += bool(REDIRECT_OP_ALONE_RE.match(word))  # its target is the next word
        elif name in PREFIX_WORDS:
            changed, bare = changed or bare, name == "env"
            owner, pending = name, WRAPPER_POSITIONAL.get(name, 0)
            names.append(name)
        elif owner == "env" and word.startswith(ENV_SPLIT_PREFIXES + ENV_SPLIT_OPTS):
            rest, drop = _split_value(rest), 0
        elif word.startswith("-"):
            option, value, drop = option_value(rest, WRAPPER_VALUE_OPTS.get(owner, ()))
            if owner == "env":
                folder = option in ENV_FOLDER_OPTS
                folders += [value] * folder
                bare = bare and not folder
                changed = changed or _changes_env(word, option if folder else "")
        elif pending:
            pending -= 1
        else:
            break
        del rest[:drop]
    return Prefix(rest, changed or bare, folders, names)


def strip_prefix(words: list[str]) -> tuple[list[str], bool]:
    """-> (words from the command head on, True when an env prefix or a VAR=value word was dropped)."""
    found = read_prefix(words)
    return found.words, found.env


def prefix_folders(words: Sequence[str]) -> list[str]:
    """-> the folders the `env -C DIR` before the command of WORDS moves into, in their order."""
    return read_prefix(words).folders


def read_head(segment: str) -> tuple[str, bool]:
    """-> (the command text of SEGMENT from the command word on, True when its prefix changes the environment). The command word loses its quotes."""
    raw = segment.lstrip("({ ").split()
    words, env = strip_prefix([unquoted(w) for w in raw])
    if not words:
        return "", env
    return " ".join([words[0], *(raw[len(raw) - len(words) + 1 :] if len(words) <= len(raw) else words[1:])]), env


CASE_ARM = re.compile(r"[^$(`\s]*\)")  # the pattern of a case arm: `a)`, `*)`
CASE_HEAD = re.compile(r"case\s.*?\sin\s+[^)]*\)", re.S)  # up to the first arm
FUNCTION_HEAD = re.compile(r"(?:[\w.-]+\s*\(\)|function\s+[\w.-]+(?:\s*\(\))?)\s*(?:\{(?=[\s(]|$))?")
COPROC = re.compile(r"coproc\s+(?:\w+\s+(?=[{(]))?")  # with the name of its group: `coproc P { a`
SHELL_WORD = re.compile(r"[^\s(]+")  # a shell word a bracket may follow without a blank: `then(a)`, `{(a)`
BRACKETS = "( \t\n"
RUN_FUNCTION = re.compile(rf"[\s({{]*(?:function\s+{QRUN_WRAPPER}(?![\w.-])|{QRUN_WRAPPER}\s*\(\))")
RUN_ALIAS = re.compile(rf"^[\s({{]*(?:(?:builtin|command)\s+)*alias\s(?:.*\s)?{QRUN_WRAPPER}=", re.S)
GROUP_END = "}"


def _close(word: str, open_ends: list[tuple[str, bool]]) -> bool:
    """-> True when WORD ends an open structure: that one and what stands open in it leave OPEN_ENDS."""
    at = next((i for i in reversed(range(len(open_ends))) if open_ends[i][0] == word.rstrip(")")), None)
    if at is None:
        return False
    del open_ends[at:]
    return True


def _opens(text: str) -> tuple[str, bool, str] | None:
    """-> (closing word, True for more than a plain group, the text after its head) of the structure TEXT starts with, None when it starts none."""
    if named := FUNCTION_HEAD.match(text):
        return GROUP_END, True, text[named.end() :]
    found = SHELL_WORD.match(text)
    word = found.group() if found else ""
    if word == "{":
        return GROUP_END, False, text[1:]
    if word not in CONTROL_CLOSERS:
        return None
    rest = text[len(word) :]
    if word == "case":
        arm = CASE_HEAD.match(text)
        rest = text[arm.end() :] if arm else ""
    elif word in ("for", "select"):  # their other words are no command
        rest = ""
    return CONTROL_CLOSERS[word], True, rest


def _leading_controls(segment: str, open_ends: list[tuple[str, bool]]) -> tuple[str, bool]:
    """-> (SEGMENT without the brackets and shell words of control structures it starts with, in any order; True when a `!` or `coproc` was one). OPEN_ENDS,
    the closing word of each structure that is open and whether it is more than a group, is brought up to date."""
    text, negated = segment.lstrip(BRACKETS), False
    while text:
        opened = _opens(text)
        arm = CASE_ARM.match(text) if open_ends[-1:] == [(CONTROL_CLOSERS["case"], True)] else None
        if opened:
            open_ends.append(opened[:2])
            rest = opened[2]
        elif arm:
            rest = text[arm.end() :]
        elif coproc := COPROC.match(text):  # it runs in the background
            negated, rest = True, text[coproc.end() :]
        else:
            word = SHELL_WORD.match(text)
            if word is None or not (word.group() in CONTROL_INNER or _close(word.group(), open_ends)):
                break
            negated = negated or word.group() == "!"
            rest = text[word.end() :]
        text = rest.lstrip(BRACKETS)
    return text, negated


def inside_control(segments: Sequence[str]) -> list[str]:
    """-> for each of SEGMENTS, the parts of one command line, its command text when it stands inside a loop, an `if`, a `case`, a function or behind `!` or
    `coproc`; "" for every other part."""
    open_ends: list[tuple[str, bool]] = []
    found = []
    for segment in segments:
        head, negated = _leading_controls(segment, open_ends)
        found.append(head if negated or any(control for _end, control in open_ends) else "")
    return found


def drop_controls(segment: str) -> str:
    """-> SEGMENT, its quotes and blanks kept, without the opening brackets and the shell words of the control structures it starts with."""
    return _leading_controls(segment, [])[0]


def shell_changes(segment: str) -> list[str]:
    """-> the words of SEGMENT that change the running shell before a later part: `exec` (its output or its end), the command word."""
    found = read_prefix([unquoted(w) for w in drop_controls(segment).split()])
    return [*(name for name in found.names if name in QRUN_SHELL_ENDERS), *found.words[:1]]


def redefines_run(segment: str) -> bool:
    """-> True when SEGMENT gives the name of the run wrapper to an alias or a function: the later call is then no run."""
    return bool(RUN_FUNCTION.match(segment) or RUN_ALIAS.search(QUOTE_MARK.sub("", segment)))


def command_head(segment: str) -> str:
    """-> the command text of one SEGMENT from the command word on: `FOO=1 env timeout 5 cs-qrun -- a` gives `cs-qrun -- a`. The hook and the plan check both read a qrun call through this."""
    return read_head(segment)[0]
