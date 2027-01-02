"""vibe_confine_rules: the recursive-grep rewrite of the Vibe bash hook.

A recursive grep over plain files is rewritten to the same reads without the recursive flag, and an absolute operand under the worktree becomes relative.
rewrite_command is the entry; callers name this module (vibe_confine no longer re-exports these names).
"""

import glob
import os
import re
import shlex
from dataclasses import dataclass

from .configuration import CD_CHAIN_MIN_PARTS, test_runners
from .shellwords import split_with_separators, unquoted_text
from .vibe_deny import retryable
from .vibe_git import argv_of


@dataclass(frozen=True, slots=True)
class GuardContext:
    """The guard settings one bash call passes down together: the job WORKTREE, the READ_DIRS a read may reach (the pipeline dirs plus READ, only when the command only reads), the READ project work dir, the REPORT path, the SCRATCH dir and the STAGE_REPORT dir a cd may enter (set only when the command only reads)."""

    worktree: str
    read_dirs: tuple[str, ...]
    read: str
    report: str
    scratch: str
    stage_report: str
    wrapped: bool = False


RECURSIVE_GREPS = ("grep", "egrep", "fgrep", "zgrep", "rgrep")
RECURSIVE_OPT_RE = re.compile(r"^(--(dereference-)?recursive|-[A-Za-z0-9]*[rR][A-Za-z0-9]*)$")  # -r, -R, -rn, -nR, -rA3, --recursive
REDIRECT_WORD_RE = re.compile(r"^(\d*>>?|&>>?|\d*<)(.*)$")  # a shell redirect word: `2>/dev/null` (target attached) or `>` (target is the next word)
GREP_VALUE_LETTERS = "efmABC"  # short grep options that take a value: the rest of the bundle, else the next word
GREP_VALUE_LONG = ("--regexp", "--file", "--max-count", "--after-context", "--before-context", "--context", "--include", "--exclude", "--exclude-dir")
DEV_NULL = "/dev/null"
WRITE_WORDS = (
    "tee",
    "cp",
    "mv",
    "rm",
    "touch",
    "install",
    "ln",
    "mkdir",
    "rmdir",
    "truncate",
    "dd",
    "chmod",
    "chown",
    "unlink",
    "shred",
)  # shell words that write or delete the files they name; `sed -i` is checked on its own
READ_ONLY_WORDS = (
    "ls",
    "cat",
    "grep",
    "egrep",
    "fgrep",
    "find",
    "head",
    "tail",
    "wc",
    "test",
)  # words that read files and write none (a find with an action is refused on its own)
NO_WRITE_WORDS = ("printf", "echo", "true", "false", "cd")  # shell words that write no file themselves (a redirect is checked on its own)
SUBSHELL_MARKS = ("$(", "`", "<(", ">(")  # substitutions: a command run inside a word that the segment split does not show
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
REDIRECT_RE = re.compile(
    r"(?:\d*>>?\|?|\d*>&|&>)\s*((?:\"[^\"]*\"|'[^']*'|[^\s;&|<>\"'])+)"
)  # `>|` noclobber, `>&file` and `&>` redirect forms too; a quoted target keeps its spaces and is unquoted by redirect_path
QUOTED_REDIRECT_RE = re.compile(
    r"""(['"])(\d*[<>]+&?\d*[^'"\s]+)\1"""
)  # a quoted word that is one redirect (`'2>/dev/null'`): its target has at least one char, so `'>'` as a pattern stays a pattern
QRUN_HEAD_RE = re.compile(r"^cs-qrun\b")  # a command that already opens with the qrun wrapper


def redirect_path(raw) -> str:
    """-> the file name a shell redirect RAW writes to, with its quoting removed (`"/etc/x"` -> `/etc/x`); RAW itself when it does not parse."""
    try:
        return "".join(shlex.split(raw))
    except ValueError:
        return raw


def quoted_words(seg) -> set:
    """-> the words of SEG that the raw text quotes (`'>'` -> `>`): shlex.split drops the quotes, so QUOTED tells a quoted redirect word apart from a bare one."""
    lexer = shlex.shlex(seg, posix=False)
    lexer.whitespace_split = True
    lexer.commenters = ""  # a `#` inside a word is not a comment: it must not end the lexing early
    quoted = set()
    try:
        for tok in lexer:
            if len(tok) > 1 and tok[0] in "'\"" and tok[-1] == tok[0]:
                try:
                    (word,) = shlex.split(tok)
                except ValueError:
                    continue
                quoted.add(word)
    except ValueError:  # unbalanced quotes: the words found so far are still the quoted ones
        pass
    return quoted


def unquoted_words(seg, glob_re) -> set:
    """-> the words of SEG with a GLOB_RE match outside quotes and escapes (`-d*` for `'-d'*`): the shell expands such a glob, even when the same text is also quoted elsewhere in SEG."""
    bare = set()
    for span in re.finditer(r"\S+", unquoted_text(seg)):
        if glob_re.search(span.group()):
            try:
                bare.update(shlex.split(seg[span.start() : span.end()]))
            except ValueError:  # an ANSI-C or substitution run shlex cannot read: its `$` refuses the word anyway
                continue
    return bare


def without_redirect_words(argv, quoted=frozenset()) -> list:
    """-> ARGV with its shell redirect words dropped: a word that carries its own target (`2>/dev/null`, quoted or not) is dropped alone, and a bare unquoted `>` also drops its target word. A quoted bare redirect (`'>'`) is a pattern, not a redirect: shlex has lost the quotes, so QUOTED tells it apart and the word after it stays checked as a path operand (`ls -R '>' DIR`)."""
    out, i = [], 0
    while i < len(argv):
        word = argv[i]
        m = REDIRECT_WORD_RE.match(word)
        if m and (m.group(2) or word not in quoted):
            i += 1 + (not m.group(2))
            continue
        out.append(word)
        i += 1
    return out


def plain_redirects(text) -> str:
    """-> TEXT with each quoted redirect word unquoted (`'2>/dev/null'` -> `2>/dev/null`), so the same verdict as the unquoted word. REDIRECT_RE reads the raw text: a quoted target would run on to the next quote in the command."""
    return QUOTED_REDIRECT_RE.sub(r"\2", text)


def relative_redirect_reason(seg, cwd, worktree) -> str:
    """'' when SEG has no relative redirect, or runs in a directory inside WORKTREE; else the deny text. The shell resolves a relative redirect against the directory a cd moved it to (the stage dir, say), not the worktree the guard checks against, so it is refused there."""
    if cwd is not None and under(cwd, worktree):
        return ""
    for m in REDIRECT_RE.finditer(plain_redirects(seg)):
        target = redirect_path(m.group(1))
        if target in (DEV_NULL, "-") or target.isdigit() or os.path.isabs(target):
            continue
        return retryable(
            f"shell redirect to `{target}` is relative, and the shell runs it outside the job worktree {worktree} after a cd, so the guard cannot place it. "
            "Redirect to an absolute path under the worktree.",
            f"`printf x > {worktree}/file.md`, the full path under the worktree.",
        )
    return ""


def _writes_in_place(name, words) -> bool:
    """True when the command NAME with WORDS writes a file: a WRITE_WORDS word, or `sed` with an in-place option (`-i`, `--in-place`)."""
    if name != "sed":
        return name in WRITE_WORDS
    return any(w.startswith("-") and not w.startswith("--") and "i" in w or w.startswith("--in-place") for w in words)


def reads_only(cmd, segs) -> bool:
    """True when every segment of SEGS (the split of CMD) runs a READ_ONLY_WORDS or NO_WRITE_WORDS word, and CMD has no substitution: nothing the shell runs then writes a file, so a cd into a stage dir may be allowed."""
    if any(mark in cmd for mark in SUBSHELL_MARKS):
        return False
    return all(os.path.basename(argv[0]) in READ_ONLY_WORDS + NO_WRITE_WORDS for argv in map(argv_of, segs) if argv)


def _first_relative_operand(name, words):
    """-> the first WORDS entry that names a relative file (not an option, redirect or absolute path), or None. For `sed` the first such word is the script, not a file, so it is skipped."""
    operands = [w for w in words if not (w.startswith("-") or REDIRECT_WORD_RE.match(w) or os.path.isabs(w))]
    if name == "sed":
        operands = operands[1:]
    return operands[0] if operands else None


def relative_write_reason(argv, cwd, worktree) -> str:
    """'' when ARGV is no write-capable word (WRITE_WORDS, `sed -i`), or runs in a directory inside WORKTREE, or names only absolute operands; else the deny text. Like a relative redirect, a relative operand names a file in the shell's directory, which is outside the worktree after a cd to the stage dir."""
    if not argv or (cwd is not None and under(cwd, worktree)):
        return ""
    name = os.path.basename(argv[0])
    if not _writes_in_place(name, argv[1:]):
        return ""
    operand = _first_relative_operand(name, argv[1:])
    if operand is None:
        return ""
    return retryable(
        f"`{name} {operand}` names a relative file, and the shell runs it outside the job worktree {worktree} (after a cd), so the guard cannot tell which file is written. Name the file with an absolute path under the worktree.",
        f"`tee {worktree}/file.md`, the full path under the worktree.",
    )


def runner_reason(argv) -> str:
    """'' when ARGV is not a bare test run, or already opens with cs-qrun; else the deny text: the run must be wrapped in `cs-qrun --`."""
    head = shlex.join(argv)
    if argv and not QRUN_HEAD_RE.match(head) and any(re.match(r, head) for r in test_runners()):
        return retryable(
            f"test run `{head}` is not wrapped in cs-qrun. Run it as `cs-qrun -- {head}`.", f"`cs-qrun -- {head}`, the same command after `cs-qrun --`."
        )
    return ""


def under(path, d) -> bool:
    """True when the real PATH is D or inside it (both resolved)."""
    p, base = os.path.realpath(path), os.path.realpath(d)
    return p == base or p.startswith(base.rstrip(os.sep) + os.sep)


def grep_parts(argv):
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
        if op == "-" or not found or not all(os.path.isfile(f) and under(f, cwd) for f in found):
            return False
    return True


def _relative_operand(op, cwd):
    """-> the worktree-relative form of OP when it is an absolute path under CWD (the real path, so a symlink out is not), else None."""
    if not os.path.isabs(op) or not under(op, cwd):
        return None
    return os.path.relpath(os.path.realpath(op), os.path.realpath(cwd))


def _rewrite_segment(seg, cwd):
    """-> SEG with a grep's recursive options dropped (when its operands are all files under CWD) and its absolute operands under CWD made relative, else None (not a grep,
    a real recursion, or nothing to change, or a rewrite the re-parse does not confirm)."""
    argv = argv_of(seg)
    if not argv or os.path.basename(argv[0]) not in RECURSIVE_GREPS:
        return None
    operands, recursive = grep_parts(argv)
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
    return sorted(after) == sorted(expected) and not grep_parts(after)[1]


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
    if len(parts) >= CD_CHAIN_MIN_PARTS and parts[1].strip() in CD_JOINERS and parts[2].strip() and _cd_to_cwd(parts[0], cwd):
        del parts[:2]
        parts[0] = parts[0].lstrip()
    return "".join(parts)
