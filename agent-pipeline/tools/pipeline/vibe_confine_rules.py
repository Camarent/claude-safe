"""vibe_confine_rules: the recursive-grep rewrite of the Vibe bash hook.

A recursive grep over plain files is rewritten to the same reads without the recursive flag, and an absolute operand under the worktree becomes relative.
rewrite_command is the entry; vibe_confine imports and re-exports these names, so its callers do not change.
"""

import glob
import os
import re
import shlex

from .vibe_git import argv_of, split_with_separators

RECURSIVE_GREPS = ("grep", "egrep", "fgrep", "zgrep", "rgrep")
RECURSIVE_OPT_RE = re.compile(r"^(--(dereference-)?recursive|-[A-Za-z0-9]*[rR][A-Za-z0-9]*)$")  # -r, -R, -rn, -nR, -rA3, --recursive
REDIRECT_WORD_RE = re.compile(r"^(\d*>>?|&>>?|\d*<)(.*)$")  # a shell redirect word: `2>/dev/null` (target attached) or `>` (target is the next word)
GREP_VALUE_LETTERS = "efmABC"  # short grep options that take a value: the rest of the bundle, else the next word
GREP_VALUE_LONG = ("--regexp", "--file", "--max-count", "--after-context", "--before-context", "--context", "--include", "--exclude", "--exclude-dir")
DEV_NULL = "/dev/null"
CD_SEGMENT_RE = re.compile(rf"^cd\s+(?P<target>[^;&|<>]+?)(?:\s+2>{re.escape(DEV_NULL)})?$")  # `cd TARGET`, optional stderr redirect to DEV_NULL
CD_JOINERS = ("&&", ";")  # the chain operators after a leading cd that the cd can be dropped with
TREE_READERS = ("ls", "find")  # the commands that walk a tree: allowed when every path they walk is inside (`ls -R DIR`, `find DIR -name X`)
FIND_ACTIONS = (
    "-exec",
    "-execdir",
    "-ok",
    "-okdir",
    "-delete",
    "-fprint",
    "-fprint0",
    "-fprintf",
    "-fls",
    "-files0-from",
)  # find predicates that run a command, write a file or read a file list from an unchecked path: always refused
FIND_LINK_OPTIONS = ("-follow",)  # GNU find words that make find follow symbolic links: refused like -L
FIND_EXPRESSION_START = ("-", "(", "!")  # a find word that starts its expression: the paths are the words before the first one
FIND_GLOBAL_PREFIXES = ("-H", "-L", "-P", "-O", "-D")  # find options that come before the paths: refused in front of them, the paths are then not shown


def _under(path, d) -> bool:
    """True when the real PATH is D or inside it (both resolved)."""
    p, base = os.path.realpath(path), os.path.realpath(d)
    return p == base or p.startswith(base.rstrip(os.sep) + os.sep)


def _grep_parts(argv):
    """-> (operands, recursive option words) of a grep call ARGV: the operands are the words after the pattern (all positionals when -e or -f gave the pattern)."""
    positional, recursive, from_option, i = [], [], False, 1
    while i < len(argv):
        word = argv[i]
        redirect = REDIRECT_WORD_RE.match(word)
        if redirect:
            i += 1 + (not redirect.group(2))  # the target of a bare `>` is the next word
            continue
        if word == "--":
            positional += argv[i + 1 :]
            break
        if word.startswith("--"):
            name = word.split("=", 1)[0]
            if RECURSIVE_OPT_RE.match(name):
                recursive.append(word)
            elif name in GREP_VALUE_LONG:
                from_option = from_option or name in ("--regexp", "--file")
                i += "=" not in word
        elif word.startswith("-") and len(word) > 1:
            if RECURSIVE_OPT_RE.match(word):
                recursive.append(word)
            for pos, letter in enumerate(word[1:]):
                if letter in GREP_VALUE_LETTERS:
                    from_option = from_option or letter in "ef"
                    i += pos == len(word) - 2
                    break
        else:
            positional.append(word)
        i += 1
    return (positional if from_option else positional[1:]), recursive


def _without_recursion(word) -> str:
    """-> the option WORD without its recursive letters ('' when nothing is left): `-rn` is `-n`, `--recursive` goes."""
    if word.startswith("--"):
        return ""
    letters = word[1:]
    cut = next((k for k, ch in enumerate(letters) if ch in GREP_VALUE_LETTERS), len(letters))
    kept = letters[:cut].replace("r", "").replace("R", "") + letters[cut:]
    return "-" + kept if kept else ""


def _all_files(operands, cwd) -> bool:
    """True when OPERANDS name at least one thing and every one (a glob expands first) is an existing regular file under CWD: recursion then reads nothing more."""
    if not operands:
        return False
    for op in operands:
        found = glob.glob(os.path.join(cwd, op)) if re.search(r"[*?\[]", op) else [os.path.join(cwd, op)]
        if op == "-" or not found or not all(os.path.isfile(f) and _under(f, cwd) for f in found):
            return False
    return True


def _relative_operand(op, cwd):
    """-> the worktree-relative form of OP when it is an absolute path under CWD (the real path, so a symlink out is not), else None."""
    if not os.path.isabs(op) or not _under(op, cwd):
        return None
    return os.path.relpath(os.path.realpath(op), os.path.realpath(cwd))


def _rewrite_segment(seg, cwd):
    """-> SEG with a grep's recursive options dropped (when its operands are all files under CWD) and its absolute operands under CWD made relative, else None (not a grep,
    a real recursion, or nothing to change, or a rewrite the re-parse does not confirm)."""
    argv = argv_of(seg)
    if not argv or os.path.basename(argv[0]) not in RECURSIVE_GREPS:
        return None
    operands, recursive = _grep_parts(argv)
    if recursive and not _all_files(operands, cwd):
        return None
    relative = _relative_forms(operands, cwd)
    edits = [(word, _without_recursion(word)) for word in recursive] + [(op, relative[op]) for op in operands if op in relative]
    if not edits:
        return None
    new = _apply_edits(seg, edits)
    if new is None or not _same_words(argv, new, recursive, relative):
        return None
    return new


def _relative_forms(operands, cwd) -> dict:
    """-> {absolute operand: worktree-relative form} for each OPERAND that is an absolute path under CWD and changes."""
    relative = {}
    for op in operands:
        rel = _relative_operand(op, cwd)
        if rel is not None and rel != op:
            relative[op] = rel
    return relative


def _apply_edits(seg, edits):
    """-> SEG with each (WORD, REPLACEMENT) edit applied once, in order, else None when a WORD is not found as a whole word."""
    new = seg
    for word, replacement in edits:
        gap = r"" if replacement else r"\s?"  # a dropped option takes one space with it
        new, hits = re.subn(rf"(?<!\S){re.escape(word)}(?!\S){gap}", replacement.replace("\\", "\\\\"), new, count=1)
        if not hits:
            return None
    return new


def _same_words(argv, new, recursive, relative) -> bool:
    """True when NEW has the words of ARGV with the recursive letters and the relative operands mapped, and no recursion left."""
    expected = []
    for word in argv:
        mapped = _without_recursion(word) if word in recursive else relative.get(word, word)
        if mapped:
            expected.append(mapped)
    after = argv_of(new)
    return sorted(after) == sorted(expected) and not _grep_parts(after)[1]


def _cd_to_cwd(seg, cwd) -> bool:
    """True when SEG is `cd TARGET` (optionally with `2>/dev/null`) and TARGET resolves to CWD: the cd changes nothing and can go."""
    m = CD_SEGMENT_RE.match(seg.strip())
    if not m:
        return False
    try:
        (target,) = shlex.split(m.group("target"))
    except ValueError:
        return False
    return os.path.realpath(os.path.join(cwd, target)) == os.path.realpath(cwd)


def rewrite_command(cmd, cwd):
    """-> CMD with every recursive grep over plain files made non-recursive (the same reads, no approval needed), else None when nothing changes. Only the option words of such a
    segment are edited: pipes, redirects and the other segments stay as written. A leading `cd` to CWD and its `&&` or `;` is dropped."""
    parts = split_with_separators(cmd)
    changed = False
    for k in range(0, len(parts), 2):
        new = _rewrite_segment(parts[k], cwd)
        if new is not None and new != parts[k]:
            parts[k], changed = new, True
    if not changed:  # a leading cd alone is never a rewrite: the command goes through as written
        return None
    if len(parts) > 2 and parts[1].strip() in CD_JOINERS and parts[2].strip() and _cd_to_cwd(parts[0], cwd):
        del parts[:2]
        parts[0] = parts[0].lstrip()
    return "".join(parts)
