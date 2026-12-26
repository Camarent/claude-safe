"""vibe_brace: the words of a shell command the shell may expand after the guard reads them (a `$`, a brace list, an unquoted glob, a backtick substitution).

find_hidden_word and find_brace_list find such a word in a `find` call; find_hidden_deny is its deny text; shell_commands cuts a command line without cutting a brace list.
backtick_read finds a tree read beside a backtick substitution (the segment split cuts it out of the read), backtick_deny is its deny text.
"""

import os
import re

from .shellwords import unquoted_text
from .vibe_deny import retryable
from .vibe_git import split_words

BRACE_LIST_RE = re.compile(r"\{[^{}\s]*(?:,|\.\.)[^{}\s]*\}")  # a brace list bash expands (`{a,b}`, `{a..b}`)
COMMAND_END_RE = re.compile(
    r"[;\n]|(?<!>)\||(?<![<>|])&(?!>)"
)  # where one command of an unquoted_text mask ends: a redirect (`2>&1`, `>|`) and a brace or paren do not end it
LINE_JOIN_RE = re.compile(r"(?<!\\)((?:\\\\)*)\\\n")  # a backslash-newline the shell removes: the two lines are one command
SHELL_EXPANSION_CHAR = "$"  # a word holding this may expand into words the guard does not see
RECURSIVE_READ_CMD_RE = re.compile(r"(?:^|[\s;&|(])(grep|ls)\b[^;&|]*\s(?:-[A-Za-z]*[rR][A-Za-z]*|--recursive|--dereference-recursive)\b")
GLOB_CHARS_RE = re.compile(r"[*?[]")  # a glob the shell expands when the word is unquoted (`-d*`, `-d?lete`, `-[d]elete`)


PLAIN_VARIABLE_RE = re.compile(r"\$\{[A-Za-z_]\w*\}")  # `${name}` with no operator: the same as `$name`
PLAIN_PREFIX_RE = re.compile(r"^\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))/")  # a command word that starts with a plain `$NAME/` or `${NAME}/` directory prefix
HIDING_FORMS = ("${", "$(", "`")  # expansions that can carry a whole command inside the directory part of a path


def find_hidden_word(argv, unquoted=None) -> str:
    """-> the find word of ARGV holding a `$` or a brace list, else the word of the raw segment holding an unquoted glob (`*`, `?`, `[`), which the shell expands into words the guard does not see (an action word may hide there); '' when none. UNQUOTED are the words of the raw segment that hold a glob outside quotes and escapes, and that is the test: shlex may read the raw words differently (a comment with an apostrophe), so an argv word is not required to match (None: all argv words are unquoted)."""
    hidden = next((w for w in argv[1:] if SHELL_EXPANSION_CHAR in w or BRACE_LIST_RE.search(w)), "")
    if hidden:
        return hidden
    if unquoted is None:
        return next((w for w in argv[1:] if GLOB_CHARS_RE.search(w)), "")
    return sorted(unquoted)[0] if unquoted else ""


def find_hidden_deny(word, worktree) -> str:
    """-> the deny text for a find call with the WORD holding a `$`, a brace list or an unquoted glob: the shell may expand it into an action word the guard does not check."""
    return retryable(
        f"`find` with the word `{word}`, which holds a `$`, a brace list or an unquoted glob the shell expands, may hide an action such as `-delete`, so it is refused. "
        "Quote a pattern (`-name '*.md'`), write the other path and predicate words with no `$` and no `{...,...}`, then find the files with `find DIR -name PATTERN`.",
        f"`find {worktree} -name '*.md'`, a find with literal words inside the worktree.",
    )


def command_word_reason(argv, cmd="") -> str:
    """-> '' when the command word of ARGV (the first word of ARGV: argv_of drops the leading assignments, redirects and group openers) holds no `$` and no backtick in its basename and no `${...}` operator form, `$(` or backtick in its directory part, else the deny text: the shell may expand the name into another command the guard does not check. A plain `$NAME/` or `${NAME}/` prefix is refused only when NAME appears elsewhere in CMD, the whole command (an assignment or a read of it can set the directory to a command); CMD '' skips that test."""
    word = argv[0] if argv else ""
    base = os.path.basename(word) if word else ""
    directory = PLAIN_VARIABLE_RE.sub("", word[: len(word) - len(base)]) if base else ""
    if not base:
        return ""
    prefix = PLAIN_PREFIX_RE.match(word)
    plain_name = prefix and (prefix.group(1) or prefix.group(2))
    hidden = SHELL_EXPANSION_CHAR in base or "`" in base or any(f in directory for f in HIDING_FORMS)
    if not hidden and not (plain_name and len(re.findall(rf"\b{re.escape(plain_name)}\b", cmd)) > 1):
        return ""
    return retryable(
        f"the command name `{word}` holds a `$` or a backtick substitution that can hide a command, so the shell may run another command than the guard checks, and it is refused. "
        "Write the command name literally, and for a script body use the write_file tool, then run the script by its name.",
        "`grep needle docs/a.md`, the command name written out.",
    )


def shell_commands(cmd) -> list:
    """-> [(text, mask)] of each command of CMD: continuation lines joined, cut only at the separators outside quotes. Unlike segments_of, a brace list stays with its command."""
    cmd = LINE_JOIN_RE.sub(r"\1", cmd)
    mask = unquoted_text(cmd)
    ends = [m.span() for m in COMMAND_END_RE.finditer(mask)]
    starts = [0, *(end for _, end in ends)]
    stops = [*(start for start, _ in ends), len(cmd)]
    return [(cmd[a:b], mask[a:b]) for a, b in zip(starts, stops, strict=True)]


def find_brace_list(cmd) -> str:
    """-> the first brace list outside quotes in a command of CMD that names `find` as a word (`/usr/bin/find`, `\\find` and `'find'` too), '' when none."""
    for text, mask in shell_commands(cmd):
        brace = BRACE_LIST_RE.search(mask)
        if brace and any(os.path.basename(w.lstrip("({`")) == "find" for w in split_words(text)):
            return text[brace.start() : brace.end()]
    return ""


def backtick_read(cmd) -> str:
    """-> the tree reader (`find`, recursive `grep` or `ls`) of a command of CMD that also holds a backtick substitution outside single quotes and escapes, '' when none. Its output becomes words of the command (a `find` action, an outside path), and no segment holds both."""
    for text, mask in shell_commands(cmd):
        if "`" not in mask:
            continue
        if any(os.path.basename(w.lstrip("({`")) == "find" for w in split_words(text)):
            return "find"
        if match := RECURSIVE_READ_CMD_RE.search(text):
            return match.group(1)
    return ""


def backtick_deny(name, worktree) -> str:
    """-> the deny text for the tree reader NAME in a command with a backtick substitution."""
    return retryable(
        f"`{name}` in a command with a backtick substitution is refused: its output becomes words the guard does not see (an action such as `-delete`, an outside path). "
        "Write the words out literally.",
        f"`find {worktree} -name '*.md'`, a find with literal words inside the worktree.",
    )
