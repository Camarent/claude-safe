"""vibe_cd: the cd rules of the vibe bash guard: the directory each shell segment runs in, and whether a `cd` may move the shell there.

- _segment_cwds(cmd, segs, ctx): for each segment the directory it runs in, None when the guard cannot tell.
- _cd_reason(argv, cwd, worktree, report): '' when a cd, pushd or popd may run, else the deny text. vibe_confine calls it per segment.
"""

import os
import re
import shlex
from dataclasses import dataclass

from .shellwords import split_with_separators, unquoted_text
from .vibe_confine_rules import CD_SEGMENT_RE, RECURSIVE_GREPS, REDIRECT_WORD_RE, TREE_READERS, GuardContext, _under
from .vibe_deny import CD_EXAMPLE, _retryable
from .vibe_git import _split_words, argv_of

GLOB_OR_BRACE_RE = re.compile(r"[*?\[{]")  # a shell pattern or brace list the guard does not expand: its operand is not checked as a literal path
SHELL_DIR_RE = re.compile(
    r"(?:^|[\s;&|(){}])(?:cd|pushd|popd)(?=[\s;&|(){}]|$)"
)  # a word that moves the shell: a recursive grep after it may read outside the worktree
BELOW_SHELL_RE = re.compile(
    r"[(){}`]|(?<![&<>])&(?![&>])"
)  # a group, subshell or background job, read from unquoted_text: a cd inside it may not reach the next command; `&&`, `>&` and `<&` are not background jobs. A pipe or `||` is checked per cd in _segment_cwds
PIPE_OPS = ("|", "||")  # the operators that run the cd beside them in a pipeline or as a fallback: the shell dir may not carry on past them
CD_NAMES = ("cd", "pushd", "popd")  # the shell words that move the shell's directory


def _cd_dir(seg, cur, roots):
    """-> the real directory that the `cd TARGET` segment SEG moves the shell to, from CUR, when TARGET is one plain word naming an existing directory under one of ROOTS; else None."""
    m = CD_SEGMENT_RE.match(seg.strip())
    if cur is None or not m:
        return None
    try:
        (target,) = shlex.split(m.group("target"))
    except ValueError:
        return None
    if "~" in target or "$" in target or GLOB_OR_BRACE_RE.search(target):
        return None
    path = os.path.realpath(os.path.join(cur, target))
    return path if os.path.isdir(path) and any(_under(path, root) for root in roots) else None


def _xargs_argv(seg, keep_path=False) -> list:
    """-> the words SEG runs through `xargs` (argv_of from that word on), [] when it runs none. `xargs` counts as any word, behind a wrapper or a shell keyword (`env xargs`, `then xargs`), unless a tree reader comes first (`grep -rn xargs d` searches for it). The words xargs adds come from stdin, which the guard cannot see."""
    words = _split_words(seg)
    for k, word in enumerate(words):
        name = os.path.basename(word)
        if name == "xargs":
            return argv_of(shlex.join(words[k:]), keep_path)
        if name in RECURSIVE_GREPS or name in TREE_READERS:
            break
    return []


@dataclass(frozen=True, slots=True)
class _Segment:
    """One shell segment and its place in the command, so the cwd rules take one value. SEG: the stripped text. IS_CD: a cd, pushd or popd. IN_PIPE: a pipe or `||` beside it that the dir does not survive. KEEPS: a read after a pipe that keeps the dir. LEADING: the first segment."""

    seg: str
    is_cd: bool
    in_pipe: bool
    keeps: bool
    leading: bool


def _segment_cwds(cmd, segs, ctx: GuardContext, keep_pipe=False) -> list:
    """-> for each of SEGS the directory the shell runs it in: CTX.worktree, or the directory that a leading `cd` before it moved the shell to (under CTX.worktree, or under one of CTX.read_dirs
    when the caller checked that the command only reads). None when the shell may run it elsewhere: a cd, pushd or popd that is not a plain `cd DIR` under those roots, a cd in a
    command with a subshell, group or background job, a cd beside a pipe or `||` (the cd may not persist to the next command), or a segment after a pipe or `||`. A `cd DIR && grep ... | head`
    keeps the directory for the grep before the pipe. KEEP_PIPE: a non-cd segment after a pipe or `||` keeps the directory too, when no cd follows the leading one (for reads only). An xargs segment has no known directory, piped or not: its words come from stdin."""
    if SHELL_DIR_RE.search(cmd) is not None and BELOW_SHELL_RE.search(unquoted_text(cmd)):
        return [None] * len(segs)
    parts = split_with_separators(cmd)
    cd_at = [k for k in range(0, len(parts), 2) if SHELL_DIR_RE.search(parts[k])]
    only_leading_cd = cd_at in ([], [0])
    cwds, cur = [], ctx.worktree
    for k in range(0, len(parts), 2):
        if not parts[k].strip():
            continue
        cwd, cur = _seg_cwd(_segment(parts, k, keep_pipe, only_leading_cd), cur, ctx)
        cwds.append(cwd)
    return cwds


def _segment(parts, k, keep_pipe, only_leading_cd) -> _Segment:
    """-> the _Segment of part K of PARTS: the stripped text and its neighbours (a pipe or `||` on either side). KEEPS: a non-cd segment keeps the dir after a pipe with KEEP_PIPE and no cd after the leading one."""
    seg = parts[k].strip()
    is_cd = SHELL_DIR_RE.search(seg) is not None
    left = parts[k - 1] if k else ""
    right = parts[k + 1] if k + 1 < len(parts) else ""
    in_pipe = left in PIPE_OPS or (is_cd and right in PIPE_OPS)
    return _Segment(seg, is_cd, in_pipe, keep_pipe and not is_cd and only_leading_cd, k == 0)


def _seg_cwd(hop: _Segment, cur, ctx: GuardContext):
    """-> (the directory segment HOP runs in, the directory after it). A cd beside a pipe or `||` may not persist, so the dir is unknown after it; a non-cd segment after a pipe keeps the dir only when HOP.keeps; an xargs segment has no known dir, piped or not."""
    cwd = None if _xargs_argv(hop.seg) or (hop.in_pipe and not hop.keeps) else cur
    return cwd, _cwd_after(hop, cur, ctx)


def _cwd_after(hop: _Segment, cur, ctx: GuardContext) -> str | None:
    """-> the directory the shell is in after segment HOP (CUR before it). Only a cd changes it: a cd beside a pipe or `||` may not run or persist, so the dir is
    unknown (None) after it; a read dir counts only for the leading cd."""
    if not hop.is_cd:
        return cur
    if hop.in_pipe:
        return None
    roots = (ctx.worktree, *ctx.read_dirs) if hop.leading else (ctx.worktree,)
    return _cd_dir(hop.seg, cur, roots)


def _stage_dir(report) -> str:
    """-> the stage work dir that the REPORT file sits in (`<stage>/reports/report-aN.md` gives `<stage>`). A cd there is allowed when a report is named and the rest of the command only reads (_reads_only): each write is still checked on its own, so only the report file is writable."""
    return os.path.dirname(os.path.dirname(report))


def _cd_target(argv):
    """-> the one target word of `cd ARGV` (redirects dropped), or None when there is no single target or the guard cannot resolve it (`-`, `~`, `$`, a glob or a brace list)."""
    targets = [w for w in argv[1:] if not REDIRECT_WORD_RE.match(w)]
    target = targets[0] if len(targets) == 1 else None
    if target is None or target == "-" or "~" in target or "$" in target or GLOB_OR_BRACE_RE.search(target):
        return None
    return target


def _cd_reason(argv, cwd, worktree, report="", reads=()) -> str:
    """'' when ARGV is no cd, pushd or popd, or one that moves the shell to a plain path inside WORKTREE (relative to CWD, None when the shell may be elsewhere: then only an
    absolute path counts), into the stage work dir of REPORT (when named) or into one of READS (the read-only dirs; the caller passes them only when the whole command only reads).
    Else the deny text: a directory outside the worktree (`..`, `/etc`, a link out) or one the guard cannot resolve (`~`, `$`, a glob, `-`, no target)."""
    if not argv:
        return ""
    name = argv[0].lstrip("({")
    if name not in CD_NAMES:
        return ""
    if name != "cd":
        return _retryable(
            f"`{name}` moves the shell in a way the guard does not follow. Move with `cd DIR` to a plain path under the worktree {worktree}.", CD_EXAMPLE
        )
    target = _cd_target(argv)
    if target is None:
        return _retryable(
            f"`cd` target cannot be resolved by the guard, so the shell may leave the job worktree {worktree}. Move with `cd DIR` to a plain path under the worktree.",
            CD_EXAMPLE,
        )
    if cwd is None and not os.path.isabs(target):
        return _retryable(
            f"`cd {target}` runs after a pipe, group or `||`, where the guard cannot tell the directory. Use an absolute path under the worktree {worktree}.",
            CD_EXAMPLE,
        )
    path = target if os.path.isabs(target) or cwd is None else os.path.join(cwd, target)
    if _under(path, worktree) or (report and _under(path, _stage_dir(report))) or any(_under(path, d) for d in reads):
        return ""
    return _retryable(
        f"`cd {target}` leaves the job worktree {worktree}. Work inside the worktree; name files there with relative paths.",
        f"`ls {worktree}`, the worktree as an absolute path, with no cd.",
    )
