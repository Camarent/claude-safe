"""plan_check rule: a Test: or Done: clause greps a regex over a directory or many doc paths with no anchor, so a substring hit in any doc line passes."""

import os
import re
import shlex

from .configuration import (
    REGEX_ANCHOR_PREFIX,
    REGEX_ANCHOR_RE,
    REGEX_CLAUSE_RE,
    REGEX_GREP_FIXED_LETTER,
    REGEX_GREP_FIXED_LONG,
    REGEX_GREP_RECURSIVE_LETTERS,
    REGEX_GREP_RECURSIVE_LONG,
    REGEX_GREP_VALUE_OPTS,
)
from .plan_commands import _strip_wrappers
from .shellwords import short_flag, split_commands
from .util import read_text


def _commands_of(clause):
    """-> the texts to scan for a clause: its backquoted spans when it has any (a Done line quotes its command), else the whole clause."""
    spans = re.findall(r"`([^`]*)`", clause)
    return spans if spans else [clause]


def _grep_parts(cmd):
    """-> (pattern, paths, recursive, fixed) of one grep command part; None when the part does not start with grep (after wrappers), or its words do not parse."""
    try:
        words = _strip_wrappers(shlex.split(cmd))
    except ValueError:
        return None
    if not words or words[0] != "grep":
        return None
    pattern, positional, recursive, fixed = _scan_grep_args(words[1:])
    if pattern is None and positional:
        pattern = positional.pop(0)
    return pattern, positional, recursive, fixed


def _is_recursive(a):
    """-> True when the option word asks grep to recurse."""
    return a in REGEX_GREP_RECURSIVE_LONG or short_flag(a, REGEX_GREP_RECURSIVE_LETTERS)


def _is_fixed(a):
    """-> True when the option word asks for fixed strings (-F)."""
    return a == REGEX_GREP_FIXED_LONG or short_flag(a, REGEX_GREP_FIXED_LETTER)


def _scan_grep_args(args):
    """-> (pattern, paths, recursive, fixed) from the words after `grep`."""
    pattern, positional, recursive, fixed = None, [], False, False
    i, options = 0, True
    while i < len(args):
        a = args[i]
        if options and a == "--":
            options = False
        elif options and a == "-e" and i + 1 < len(args):
            pattern = args[i + 1]
            i += 1
        elif options and a in REGEX_GREP_VALUE_OPTS:
            i += 1
        elif options and a.startswith("-") and a != "-":
            recursive = recursive or _is_recursive(a)
            fixed = fixed or _is_fixed(a)
        else:
            positional.append(a)
        i += 1
    return pattern, positional, recursive, fixed


def _many_paths(paths, recursive, repo):
    """-> True when the grep reads a tree or more than one file: a recursive flag, several paths, a glob, a folder path, or no path at all with -r."""
    if recursive:
        return True
    if len(paths) > 1:
        return True
    return any("*" in p or p.endswith("/") or os.path.isdir(os.path.join(repo, p)) for p in paths)


def check_regex_clause(d, tid, repo) -> list[str]:
    """`regex-anchor:` error for one task: a Test:/Done: grep part runs a regex (no -F) over a directory or many paths, and the regex has no anchor (^, \\b, \\<, \\>, a full path:line)."""
    text = read_text(os.path.join(d, tid + ".md"))
    problems = []
    for m in re.finditer(REGEX_CLAUSE_RE, text):
        for span in _commands_of(m[1]):
            for part in split_commands(span.replace("`", " "), amp=False, newline=False):
                got = _grep_parts(part.strip())
                if got is None:
                    continue
                pattern, paths, recursive, fixed = got
                if pattern is None or fixed or not _many_paths(paths, recursive, repo):
                    continue
                if re.search(REGEX_ANCHOR_RE, pattern):
                    continue
                problems.append(
                    f"{REGEX_ANCHOR_PREFIX} {tid}: `{part.strip()}` greps the regex `{pattern}` over many paths with no anchor: "
                    "a substring hit in any doc line passes; anchor it (^, \\b, path:line) or use -F"
                )
    return problems
