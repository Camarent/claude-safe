#!/usr/bin/env python3
"""cmd_guard: PreToolUse hook for Bash. Denies four always-wrong command shapes with a clear message (rule 4 is rewritten when that is safe).

1. What hides or changes the result of a `qrun.py` call: a pipe (except one last pipe into QRUN_PIPE_TAIL), `||`, `&`, a `{...}` or `(...)` group,
   a part that sets or reads the exit status (QRUN_STATUS_WORDS, `$?`), a part with a redirect or a substitution, and a `;` or newline after a run whose
   output goes to a file (then neither the output nor the exit status shows). Plain sequencing is fine (`;`, `&&`, newline): qrun prints
   `FAIL exit N` itself. A run inside a loop, `if`, `case`, function or behind `!` is refused. The texts that `sh -c`, `eval` and `python -c` run are
   checked too, and every rule reads the command behind nice, env, timeout, snip, cs-qrun, `uv run` and xargs (pipeline/command_wrap.py).
2. An `env`, `VAR=value` or `export` before a test command (qrun.py, node --test, pytest, cargo test, npm test, ctest, make test ...; list = configuration TEST_RUNNERS or the setting `test_runners`), also behind `timeout N`:
   headless agents are denied anyway and qrun injects the test env itself.

3. A `python -m http.server` without `--bind 127.0.0.1` (configuration SERVE_HOST): a UI check may serve on the loopback address only, never 0.0.0.0.

4. `cd <dir>` followed (same command, through `&&` or `;`) by `git ...` or `snip run -- git ...`: Claude Code's built-in rule denies it anyway
   (a cd before a version-control command can pick up untrusted hooks). The hook REWRITES the command (`cd D && git x | head` -> `git -C D x | head`,
   `-C D` right after `git`, also behind `snip run --`) when that is equivalent: the cd target is a plain word (no `~`, `$`, quote, glob), the cd is
   joined by `&&` or `;`, and no later segment up to the next cd depends on the cwd (see `cwd_dependent`: relative path or bare word argument, no argument,
   redirect, substitution). The rewrite is printed as `updatedInput` (no permissionDecision: normal permission rules still judge the new text) and
   only when `verdict()` of the new text is clean. Otherwise the call is denied with the message `git -C <dir> <args>`.
   A `cd` into the hook's own cwd (the job worktree) is not denied: it is dropped by the rewrite (`cd . && git x` -> `git x`).

Quoted text and heredoc bodies are data, not commands, except the body of `sh -c` / `bash -c`.
Known limit (A11): `$(...)` and backtick subshells and `(...)` groups are not split, so a qrun call inside them is not checked.
A hook failure denies the call: main() exits 2 on an error or an unreadable input, and the cs-cmd-guard wrapper
turns any other exit code (1 for a syntax error) into 2.
Setup: settings.json runs `python3 -I /root/.claude/tools/cmd_guard.py`; if that path is missing python exits 2 and blocks every Bash
call, so restore the file (or fix the hook path) rather than the guard.

Reads the hook JSON on stdin; prints a deny decision, a rewrite (updatedInput), or nothing to allow. Exit 0, except 2 for unreadable input and for any error of the hook itself.
"""

import json
import os
import re
import shlex
import sys
from pathlib import Path

IMPORT_FAILURE = ""  # set when the pipeline package does not import: verdict() then denies every command (fail closed)
try:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import denial_log
    from cmd_guard_queue import queue_write_why
    from cmd_guard_rules import (
        BENIGN_REDIRECT,
        backlog_why,
        busy_loop_why,
        parse,
        sed_why,
        servectl_why,
    )
    from pipeline.command_wrap import layers, run_head, run_texts, segment_layers
    from pipeline.configuration import (
        CLEANUP_WT_DIR,
        QRUN_PATTERN,
        QRUN_PIPE_TAIL,
        SERVE_HOST,
        TOOLS_DIR,
    )
    from pipeline.qrun_chain import REDIRECT, SUBSTITUTION, command_head, inside_control, is_qrun, pipe_tail_ok, plain_part
    from pipeline.shellwords import join_continuations, quote_masked, split_commands, strip_heredocs
except ImportError as err:  # fail closed: the guard cannot split commands, so it denies them all with a clear reason
    IMPORT_FAILURE = f"cmd_guard: cannot import the pipeline package ({err}); every Bash command is denied until it imports again. Restore the tools directory."
    QRUN_PATTERN = r"(?:python3?\s+(?:-\w+\s+)*)?[\"']?\S*qrun\.py[\"']?|(?:\S*/)?cs-qrun"  # placeholder, never used for a verdict
    SERVE_HOST = "127.0.0.1"
    QRUN_PIPE_TAIL = ()  # placeholder: verdict() denies everything first
    SUBSTITUTION = re.compile(r"(?!)")  # placeholder: never matches, verdict() denies everything first
    REDIRECT = re.compile(r"(?!)")  # placeholder, same reason
    TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
    FALLBACK_SPLIT = re.compile(r"&&|\|\||;|\||\n")

    def is_qrun(head: str) -> bool:
        """Placeholder used only when pipeline.qrun_chain cannot be imported (verdict() denies first)."""
        return False

    def plain_part(head: str, text: str) -> bool:
        """Placeholder used only when pipeline.qrun_chain cannot be imported (verdict() denies first)."""
        return False

    def pipe_tail_ok(head: str, text: str) -> bool:
        """Placeholder used only when pipeline.qrun_chain cannot be imported (verdict() denies first)."""
        return False

    def split_commands(cmd, pipe=True, amp=True, newline=True) -> list[str]:
        """Minimal splitter used only when pipeline.shellwords cannot be imported (verdict() denies first)."""
        return FALLBACK_SPLIT.split(cmd)

    def strip_heredocs(cmd, keep_opener=True) -> str:
        """Fallback: heredoc bodies stay in the text (verdict() denies first)."""
        return cmd

    def quote_masked(cmd) -> str:
        """Fallback: quotes are not masked (verdict() denies first)."""
        return cmd

    def join_continuations(cmd) -> str:
        """Fallback: continuations are not joined (verdict() denies first)."""
        return cmd


ENV_PROJECT_DIR = "PIPELINE_PROJECT_DIR"  # project dir holding pipeline.json (default: the hook's cwd)


def load_runners():
    """Test-run head patterns: configuration TEST_RUNNERS. Fail-safe: the qrun pattern when the configuration package cannot be imported."""
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    try:
        from pipeline.configuration import test_runners
    except ImportError:
        return (QRUN_PATTERN,)
    return test_runners()


def compile_runners(runners):
    """-> (one head pattern for the runners that compile, the entries that do not)."""
    good, bad = [], []
    for r in runners:
        try:
            re.compile(r)
            good.append(f"(?:{r})(?=\\s|$)")
        except re.error:
            bad.append(r)
    return re.compile("|".join(good) if good else r"(?!)"), bad


TEST_HEAD, BAD_RUNNERS = compile_runners(load_runners())
if BAD_RUNNERS:
    print(f"cmd_guard: ignoring invalid test runner patterns: {BAD_RUNNERS}", file=sys.stderr)
SHELL_C = re.compile(r"\b(?:ba|z|da)?sh\s+(?:-\w+\s+)*-\w*c\s+('[^']*'|\"(?:\\.|[^\"\\])*\")", re.S)  # the quoted body, escapes kept


def shell_c_bodies(cmd):
    """-> the body of each `sh -c` / `bash -c` argument, quotes and escapes removed (shlex reads the quoted token)."""
    return [shlex.split(quoted)[0] for quoted in SHELL_C.findall(strip_heredocs(cmd))]


def strip_quotes(cmd):
    """Heredoc bodies go; inside quotes `;`, `|`, `&` and newline become `_` so they do not count as operators. Quote marks stay. A backslash-newline becomes one space first."""
    return quote_masked(join_continuations(strip_heredocs(cmd)))


def unquoted_segments(cmd):
    """-> the pieces of CMD (quotes kept) cut at each command separator outside quotes, found by the shellwords scanner. A quoted `;` or newline stays inside its piece (sed scripts keep theirs)."""
    return split_commands(join_continuations(strip_heredocs(cmd)))


SERVE_HEAD = re.compile(r"python3?\s+(?:-\w+\s+)*-m\s+http\.server\b")
SERVE_BIND = re.compile(r"(?:--bind|-b)\s+(\S+)")


def serve_why(seg):
    """-> deny reason for a `python -m http.server` that is not bound to the loopback address only, else ''."""
    if not SERVE_HEAD.search(seg):
        return ""
    binds = SERVE_BIND.findall(seg)  # python takes the last --bind, so every one must be the loopback address
    if binds and all(b == SERVE_HOST for b in binds):
        return ""
    return f"A static serve must bind {SERVE_HOST} only: `python3 -m http.server --bind {SERVE_HOST} <port>`. No default bind, no 0.0.0.0. Stop the server you started when the check ends."


OPERATORS = re.compile(r"(\|\||&&|;|\||(?<![<>])&(?!>)|\n)")
STREAM_JOIN = re.compile(r"\s\d?>&\d\b")  # `2>&1`: the output of the run still shows
QRUN_MSG = (
    "Run `cs-qrun -- <command>` alone (a leading `cd dir &&` is fine): one qrun per Bash call. "
    f"This form hides the test result (a red or empty run looks green): no pipe except one last pipe into {', '.join(QRUN_PIPE_TAIL)}, no `||`, `&`, group or `$?`, "
    "no redirect or `$(...)` in another part, no `;` after a run whose output goes to a file, no loop, `if`, `case`, function or `!` around it. "
    "To see the result, run the command bare and read the exit code; qrun already trims the output and prints `FAIL exit N`."
)


def _in_group(segs, i):
    """-> True when a `{` or `(` group opens at or before segment i: a pipe or redirect behind the group would take the output of the run."""
    return any(seg.lstrip().startswith(("{", "(")) for seg in segs[: i + 1])


def _part_ok(seg):
    """-> True when SEG, a part after a qrun call, is another qrun call without a substitution or a plain_part."""
    head = run_head(parse(seg)[1])
    if is_qrun(head):
        return not SUBSTITUTION.search(seg)
    return all(plain_part(" ".join(call), BENIGN_REDIRECT.sub(" ", seg)) for call in (*layers(head.split()), head.split()))


def _chain_ok(segs, ops, i):
    """-> True when nothing after qrun segment i hides or changes the result of the run: every segment is joined by `&&`, `;` or a newline and is another
    qrun call or a plain_part, or is the last segment, joined by one `|`, and a pipe_tail_ok command (`| tail -5`: it only trims or counts the output).
    `;` and a newline need a run that is in no group and keeps its output in the reply.
    A blank segment is ignored only after a newline: after `&` (background) or `&&` it is a deny."""
    last = len(segs) - 1
    sequence = {"&&"} if _in_group(segs, i) or REDIRECT.search(STREAM_JOIN.sub(" ", segs[i])) else {"&&", ";", "\n"}
    for k, (op, seg) in enumerate(zip(ops[i:], segs[i + 1 :], strict=True), start=i + 1):  # equal length: one op before each later segment
        if not seg.strip() and op == "\n":
            continue
        if op == "|":  # only the qrun segment itself may feed the pipe, and the tail must be the last segment
            if k != i + 1 or k != last or not pipe_tail_ok(parse(seg)[1], seg):
                return False
        elif op == ";" and not seg.strip() and k == last:
            continue  # `cs-qrun -- x;`
        elif op not in sequence or not _part_ok(seg):
            return False
    return True


def qrun_why(text):
    """-> deny reason when something after a qrun call hides or changes its result (_chain_ok) or the call stands in a control structure, else ''."""
    parts = OPERATORS.split(text)
    segs, ops = parts[0::2], parts[1::2]
    controlled = [is_qrun(run_head(command_head(inner))) for inner in inside_control(segs)]
    for i, seg in enumerate(segs):
        if controlled[i] or (is_qrun(run_head(parse(seg)[1])) and not _chain_ok(segs, ops, i)):
            cd = next((s.split()[1] for s in segs[:i] if s.split()[:1] == ["cd"] and len(s.split()) > 1), "")
            if cd:
                return (
                    QRUN_MSG
                    + f" Your command starts with `cd {cd}`: run the qrun call as its own Bash call from `{cd}` (the Test: working dir), and the other parts as separate calls."
                )
            return QRUN_MSG
    return ""


def git_words(seg):
    """-> the words of a `git ...` command (also behind `snip run --`), else []."""
    words = [w.strip("\"'") for w in parse(seg)[1].split()]
    if len(words) > 1 and os.path.basename(words[0]) == "snip" and words[1] == "run":
        words = words[2:]
        if words[:1] == ["--"]:
            words = words[1:]
    return words if words and words[0] == "git" else []


def in_cwd(directory):
    """-> True when DIRECTORY is the hook's cwd (the job worktree): a plain `cd` there changes nothing."""
    return not UNSAFE_DIR.search(directory) and os.path.realpath(directory) == os.path.realpath(os.getcwd())


def git_suggestion(seg, directory):
    """-> the git command of SEG as `git -C DIRECTORY ...`, quotes kept (the real segment text); `<args>` when it has none."""
    new = insert_git_c(seg.strip(), directory) or f"git -C {directory}"
    return new if len(git_words(seg)) > 1 else f"{new} <args>"


def cd_git_why(segs):
    """-> deny reason for a `cd <dir>` segment followed by a git command without its own `-C` in the same command line, else ''."""
    cd_dir = ""
    for seg in segs:
        words = seg.split()
        if words[:1] == ["cd"]:
            cd_dir = words[1] if len(words) > 1 else "<dir>"
            if in_cwd(cd_dir):
                cd_dir = ""
        elif cd_dir and git_words(seg) and git_words(seg)[1:2] != ["-C"]:
            in_wt = CLEANUP_WT_DIR in Path(os.getcwd()).parts  # the hook's cwd is a job worktree
            return (
                f"Run `{git_suggestion(seg, cd_dir)}`"
                + (" (or plain `git <args>` when your cwd is already the job worktree)" if in_wt else "")
                + f" instead of `cd {cd_dir}` before git: Claude Code denies a cd before a version-control command (untrusted hooks). "
                "`-c safe.directory` is not needed."
            )
    return ""


UNSAFE_DIR = re.compile(r"[~$`\"'\\*?\[\]{}()<>|&;!#=%]")  # a cd target the rewrite cannot carry over to `git -C` unchanged
ANY_ARGS_OK = {"echo", "true", "false", ":", "printf"}  # never read the cwd by themselves
STDIN_FILTERS = {"head", "tail", "wc", "sort", "uniq", "cat", "tac", "rev"}  # after a pipe with no file argument they read stdin
REDIRECT_SUBST = re.compile(f"{REDIRECT.pattern}|{SUBSTITUTION.pattern}")


def cwd_dependent(seg, piped=False):
    """-> True when SEG may behave differently if the cwd is not the cd target (relative path or bare word argument, no argument, redirect, substitution). Unsure means True."""
    if REDIRECT_SUBST.search(BENIGN_REDIRECT.sub(" ", seg)):
        return True
    words = parse(seg)[1].split()
    if not words:
        return True
    head, args = os.path.basename(words[0]), [w for w in words[1:] if not w.startswith("-")]
    if head in ANY_ARGS_OK:
        return False
    if piped and head in STDIN_FILTERS:
        return any(not a.startswith("/") for a in args)
    return not args or any(not a.startswith("/") for a in args)


def plain_cd(words, op):
    """-> True for `cd DIR` (one plain word) joined to the next segment by `&&` or `;`, not backgrounded."""
    match words:
        case [_, target]:
            return not UNSAFE_DIR.search(target) and not target.startswith("-") and op in ("&&", ";")
        case _:
            return False


def insert_git_c(seg, directory):
    """-> SEG with `-C DIRECTORY` right after its `git` word, or '' when there is not exactly one such word."""
    new, n = re.subn(r"(^|\s)git(?=\s|$)", lambda m: f"{m.group(1)}git -C {directory}", seg, count=1)
    return new if n == 1 else ""


def git_seg_with_dir(seg_text, orig, directory):
    """-> the git segment ORIG with `-C DIRECTORY`, or '' when its redirect or substitution may depend on the cwd."""
    if REDIRECT_SUBST.search(BENIGN_REDIRECT.sub(" ", seg_text)):
        return ""
    return insert_git_c(orig, directory)


def _cd_target(words):
    """-> the directory a plain `cd` WORDS moves into, '' for a cd into the cwd (dropped: the cwd does not change)."""
    return "" if in_cwd(words[1]) else words[1]


def _segment_rows(cmd):
    """-> (segment text, original text, operator, piped) per command segment of CMD, or None when CMD has a shape the rewrite skips."""
    text = strip_quotes(cmd)
    pieces = OPERATORS.split(text)
    # heredoc / continuation strip changes offsets; groups are not split; a background command is not rewritten
    if len(text) != len(cmd) or re.search(r"[(){}]|<<", text) or "&" in pieces[1::2]:
        return None
    rows, pos = [], 0
    for i in range(0, len(pieces), 2):
        seg_text = pieces[i]
        orig = cmd[pos : pos + len(seg_text)]
        op = pieces[i + 1] if i + 1 < len(pieces) else ""
        pos += len(seg_text) + len(op)
        rows.append((seg_text, orig, op, i > 0 and pieces[i - 1] == "|"))
    return rows


class _CdScope:
    """The `cd DIR` in effect for the rest of a command line; GROUP is set when a cwd-dependent command needs the cd kept in a subshell."""

    def __init__(self):
        self.dir, self.seen, self.group = "", False, False
        self.at, self.entry = 0, ("", "")  # the cd's index in the output pairs and its (text, operator) pair

    def enter(self, words, orig, op, at):
        self.dir = _cd_target(words)  # a cd into the cwd is dropped: the cwd does not change
        self.seen, self.at, self.entry = True, at, (orig, op)

    def keep_cd(self, seg_text, piped, rewrote):
        """-> False when SEG needs the cd but a git command already ran (no rewrite); else True. A cwd-dependent SEG sets GROUP."""
        if not self.dir or git_words(seg_text) or not cwd_dependent(seg_text, piped):
            return True
        self.group = True  # the cd stays with this command: a subshell, not a dropped cd
        return not rewrote

    def git_seg(self, out, seg_text, orig, rewrote):
        """-> the git segment ORIG with `-C DIR` (closing the pending subshell first), or '' when it cannot be rewritten."""
        if self.group:
            joiner = out[-1][1]  # the operator between the last cwd command and git
            if rewrote or joiner == "|":
                return ""
            out[self.at :] = [(" (" + _group_body([self.entry, *out[self.at :]]) + ") ", joiner)]
            self.group = False
        return git_seg_with_dir(seg_text, orig, self.dir)


def rewrite_cd_git(cmd):
    """-> CMD with every `cd DIR` dropped and each git command after it changed to `git -C DIR ...`, or '' when that is not provably equivalent.
    A cwd-dependent command (`ls`) before the first git keeps its cd in a subshell: `(cd DIR && ls) && git -C DIR ...`."""
    rows = _segment_rows(cmd)
    if rows is None:
        return ""
    out: list[tuple[str, str]] = []  # (segment text, operator) pairs
    scope, rewrote = _CdScope(), False
    for seg_text, orig, op, piped in rows:
        words = seg_text.split()
        if words[:1] == ["cd"]:
            if not plain_cd(words, op) or scope.group:
                return ""
            scope.enter(words, orig, op, len(out))
            continue
        rewrote = _append_seg(scope, out, rewrote, (seg_text, orig, op, piped))
        if rewrote is None:
            return ""
    if scope.group:
        return ""  # no git command after the cd: nothing to rewrite
    return "".join(o + p for o, p in out).strip() if rewrote else ""


def _append_seg(scope, out, rewrote, row):
    """-> `rewrote` after the non-cd segment ROW (text, orig, op, piped) is appended to OUT, or None when it cannot be kept equivalent."""
    seg_text, orig, op, piped = row
    new = scope.git_seg(out, seg_text, orig, rewrote) if scope.dir and git_words(seg_text) else orig
    if not new or not scope.keep_cd(seg_text, piped, rewrote):
        return None
    out.append((new, op))
    return rewrote or (scope.seen and bool(git_words(seg_text)))


def _group_body(pairs):
    """-> the commands of PAIRS (text, operator) joined as one line, for a `( ... )` subshell."""
    return " ".join(f"{o.strip()} {p}".strip() for o, p in pairs[:-1]) + " " + pairs[-1][0].strip()


def segments_why(segs):
    """-> deny reason for a serve call or a test command with an env prefix in SEGS, else ''."""
    seen_assign = False
    for seg in segs:
        env, head, assigns = parse(seg)
        why = serve_why(seg)
        if why:
            return why
        seen_assign = seen_assign or assigns
        if TEST_HEAD.match(head) and env and is_qrun(head):
            return (
                f"Allowed form: run `{head}` alone, without the env prefix: qrun applies the test env itself. "
                "To set a variable for the test, set it inside the test script, or put `env` in a script file and run that file."
            )
        if TEST_HEAD.match(head) and env:
            return (
                f"Allowed form: `python3 -I {TOOLS_DIR}/qrun.py -- <command>`, with no variable prefix. "
                "Set the variable inside the test script, or put `env` in a script file and run that file."
            )
        if TEST_HEAD.match(head) and seen_assign:
            return (
                "Write absolute paths in the command instead: no variable assignment before a command (`export` or `VAR=x`). "
                f"Then run the test as `python3 -I {TOOLS_DIR}/qrun.py -- <command>`."
            )
    return ""


def verdict_rule(cmd, agent=False):
    """-> (rule, deny reason) or ('', '') when allowed; the rule names the check that denied (denial log). AGENT: the call comes from an agent session (the hook payload has agent_type), so the cs-backlog rule applies."""
    if IMPORT_FAILURE:
        return "import", IMPORT_FAILURE
    texts = [text for seg in unquoted_segments(cmd) for call in segment_layers(seg) for text in run_texts(call)]
    for body in dict.fromkeys([*shell_c_bodies(cmd), *texts]):
        rule, why = verdict_rule(body, agent)
        if why:
            return rule, why
    text = strip_quotes(cmd)
    segs = split_commands(text)
    for rule, why in (
        ("qrun", lambda: qrun_why(text)),
        ("cd_git", lambda: cd_git_why(segs)),
        ("servectl", lambda: servectl_why(segs)),
        ("sed", lambda: sed_why(unquoted_segments(cmd))),
        ("busy_loop", lambda: busy_loop_why(text)),
    ) + ((("backlog", lambda: backlog_why(segs) or queue_write_why(cmd)),) if agent else ()):
        reason = why()
        if reason:
            return rule, reason
    reason = segments_why(segs)
    return ("segments", reason) if reason else ("", "")


def verdict(cmd, agent=False):
    """-> deny reason or ''."""
    return verdict_rule(cmd, agent)[1]


def check():
    payload = json.load(sys.stdin)  # unreadable input raises here or below: main() denies it
    tool_input = payload.get("tool_input", {})
    cmd = tool_input.get("command", "")
    if not isinstance(cmd, str):
        raise TypeError("`command` must be a string")
    agent = bool(payload.get("agent_type"))  # an agent session (a subagent) names its agent_type; the lead's hook payload does not
    rule, why = verdict_rule(cmd, agent)
    if not why or rule == "cd_git":  # a cd into the cwd is allowed by verdict but still rewritten: Claude Code denies any cd before git
        new = rewrite_cd_git(cmd)
        if new and not verdict(new, agent):
            ti = dict(tool_input)
            ti["command"] = new
            print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": ti}}))
            return 0
    if why:
        if not IMPORT_FAILURE:  # the log module imports the pipeline package too: no log when that failed
            denial_log.append(rule, cmd, os.getcwd())
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": why}}))
    return 0


def main():
    """Fail closed: an unexpected exception denies the command (exit 2, reason on stderr), it never allows it."""
    try:
        return check()
    except Exception as err:  # noqa: BLE001  # KEEP: fail closed, any error must deny (exit 2), narrowing would let it exit 1 = allow
        print(f"cmd_guard: unexpected error ({err}); the Bash command is denied. Fix the hook and retry.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
