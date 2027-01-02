"""The cs-qrun rule of cmd_guard: nothing around a test run may hide or change its result."""

import itertools
import re
from collections.abc import Iterator

from cmd_guard_rules import BENIGN_REDIRECT, STREAM_JOIN, is_plain_read, parse, read_name
from pipeline.command_wrap import past_snip, run_head
from pipeline.configuration import QRUN_CHAIN_READ_ONLY, QRUN_PIPE_TAIL, QRUN_SHELL_ENDERS, QRUN_SHELL_TEXTS
from pipeline.qrun_chain import (
    REDIRECT,
    SUBSTITUTION,
    command_head,
    inside_control,
    is_qrun,
    may_follow,
    pipe_tail_ok,
    redefines_run,
    shell_changes,
)
from pipeline.shellwords import unquoted_text

OPERATORS = re.compile(r"(\|\||&&|;|\||(?<![<>])&(?!>)|\n)")
HEREDOC = re.compile(r"(?<!<)<<(?!<)")
QRUN_MSG = (
    "Run `cs-qrun -- <command>` alone (a leading `cd dir &&` is fine): one qrun per Bash call. "
    f"This form hides the test result (a red or empty run looks green): no pipe except one last pipe into {', '.join(QRUN_PIPE_TAIL)}, "
    "no `||`, `&`, group or `$?`, no `exec` or `trap` before it, after it only another run or a plain read (ls, cat, grep, `git status`, `git diff`) "
    "without a pipe, a redirect or `$(...)`, no heredoc, no `;` after a run whose output goes to a file, no loop, `if`, `case`, function or `!` around it. "
    "To see the result, run the command bare and read the exit code; qrun already trims the output and prints `FAIL exit N`."
)


def _part_ok(seg, op, written):
    """-> True when SEG, a part joined to a qrun call by OP, is another qrun call without a substitution or a plain read (is_plain_read of WRITTEN, the same
    part with its quoted texts as they stand in the command, or may_follow of a command called by its bare name)."""
    head = parse(seg)[1]
    if is_qrun(run_head(head)):
        return not SUBSTITUTION.search(seg)
    if is_plain_read(written):
        return True
    bare = BENIGN_REDIRECT.sub(" ", seg)
    return read_name(written) in QRUN_CHAIN_READ_ONLY and may_follow(past_snip(head), bare, op)


def _chain_ok(segs, ops, i, plain, after_text):
    """-> True when nothing after qrun segment i hides or changes the result of the run: every segment is joined by `&&`, `;` or a newline and is another
    qrun call or a plain read (PLAIN[k], see _part_ok), or is the last segment, joined by one `|`, and a pipe_tail_ok command (`| tail -5`: it only trims or
    counts the output). `;` and a newline need a run that is in no group, keeps its output in the reply and stands behind no text that may have changed the
    shell (AFTER_TEXT, which holds for a group too).
    A blank segment is ignored only after a newline: after `&` (background) or `&&` it is a deny."""
    last = len(segs) - 1
    sequence = {"&&"} if after_text or REDIRECT.search(STREAM_JOIN.sub(" ", segs[i])) else {"&&", ";", "\n"}
    for k in range(i + 1, len(segs)):
        op, blank = ops[k - 1], not segs[k].strip()
        if blank and op == "\n":
            continue
        if op == "|":  # only the qrun segment itself may feed the pipe, and the tail must be the last segment
            if k != i + 1 or k != last or not pipe_tail_ok(parse(segs[k])[1], segs[k]):
                return False
        elif op == ";" and blank and k == last:
            continue  # `cs-qrun -- x;`
        elif op not in sequence or not plain[k]:
            return False
    return True


def _shell_states(segs: list[str], runs: list[bool]) -> Iterator[tuple[bool, bool]]:
    """-> for each of SEGS (RUNS: the qrun calls): (a part before it ended or redirected the shell or gave the name of the run to something
    else, a part up to it opened a group or a part before it ran a text no guard reads)."""
    ended = unread = False
    for seg, run in zip(segs, runs, strict=True):
        unread = unread or seg.lstrip().startswith(("{", "("))  # a pipe or redirect behind the group would take the output of the run
        yield ended, unread
        changes = set() if run else set(shell_changes(seg))
        ended = ended or redefines_run(seg) or not changes.isdisjoint(QRUN_SHELL_ENDERS)
        unread = unread or not changes.isdisjoint(QRUN_SHELL_TEXTS)


def _run_hidden(segs, ops, written, heredoc):
    """-> the index of the first qrun call among SEGS (joined by OPS; WRITTEN: see _part_ok) whose result something hides or changes; None when
    there is none. With a HEREDOC in the command it is the first qrun call: which lines are text and which run is then not certain."""
    runs = [is_qrun(run_head(parse(seg)[1])) for seg in segs]
    controlled = [bool(inner) and is_qrun(run_head(command_head(inner))) for inner in inside_control(segs)]
    if not any(runs) and not any(controlled):
        return None
    plain = [False, *(_part_ok(*part) for part in zip(segs[1:], ops, written[1:], strict=True))]
    for i, (ended, unread) in enumerate(_shell_states(segs, runs)):
        if controlled[i] or (runs[i] and (heredoc or ended or not _chain_ok(segs, ops, i, plain, unread))):
            return i
    return None


def qrun_why(text, written):
    """-> deny reason when something around a qrun call hides or changes its result (_run_hidden), else ''. TEXT is the command WRITTEN with the operators
    inside its quotes masked, each at its place."""
    parts = OPERATORS.split(text)
    ends = list(itertools.accumulate(map(len, parts)))
    segs = parts[0::2]
    found = _run_hidden(
        segs, parts[1::2], [written[end - len(part) : end] for part, end in zip(segs, ends[0::2], strict=True)], bool(HEREDOC.search(unquoted_text(written)))
    )
    if found is None:
        return ""
    cd = next((s.split()[1] for s in segs[:found] if s.split()[:1] == ["cd"] and len(s.split()) > 1), "")
    if cd:
        return (
            QRUN_MSG + f" Your command starts with `cd {cd}`: run the qrun call as its own Bash call from `{cd}` (the Test: working dir), "
            "and the other parts as separate calls."
        )
    return QRUN_MSG
