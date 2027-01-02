#!/usr/bin/env python3
"""review_guard: PreToolUse hook for Edit, Write, NotebookEdit and Bash. Lets the reviewer run mutation checks in its scratch copy only.

Active when the env var PIPELINE_REVIEW_DIR (pipeline.configuration.ENV_REVIEW_DIR) holds the job worktree path, and for any session whose hook input names the `reviewer` agent
(`agent_type`): without the variable that session has no worktree, so it may write only report files and run no mutating command (fail closed). Every other session is untouched, except that Edit/Write/NotebookEdit naming a file in the main checkout from inside a linked worktree is denied (main_checkout_why), except a file under the stage scratch dir named by ENV_SCRATCH_DIR when that dir is strictly inside the main checkout and outside its git folder (main_scratch_write). When pipeline.shellwords cannot be imported, every session is denied (fail closed), since the cuts are unknown.
Then
1. Edit/Write/NotebookEdit are allowed only for real paths (symlinks and `..` resolved) under the job worktree, or a report file `.work/<stage>/reports/<file>`;
2. a Bash command is denied when it visibly writes outside the job worktree (`mktemp` may create files under the scratch dir env TMPDIR,
   `mkdir` and `cat` are not checked; the command behind nice, env, timeout, snip, cs-qrun or `uv run`, and the text of `sh -c`, `eval` or `python -c`,
   is judged as if it stood alone): a redirect, `tee`, `sed -i`, `rm`/`mv`/`cp`/`touch`/`ln`/`chmod`/`dd of=`,
   `git checkout -- <paths>` and `git restore` (undo a mutation) only with the cwd or `-C` inside the job worktree, the read-only forms of `branch`, `tag`, `remote`, `stash`, `worktree`, `config`
   anywhere, and every other git command that changes the work tree, index or shared repo (commit, add, reset, clean, push, update-ref ...) never; `xargs` (unless it runs only ls/cat/head/tail/wc/grep/file/stat/test), `sudo`, `find -delete/-exec` and `--output=` are denied.
3. a Bash test run through qrun starts in the job worktree: from another folder it would test other code than the mutated one.
Known limits: no full shell parser. `$(...)`, variables in a path (denied when they are a write target), files that `python -c`/`node -e` text writes and
scripts that write files are NOT detected; the brief and the agent file carry the rest of the rule.
A malformed hook input (with the env var set) exits 2 with the reason on stderr (fail closed).

Reads the hook JSON on stdin; prints a deny decision, or nothing to allow. Exit 0,
except 2 for malformed input and for any error of the hook itself (fail closed).
"""

import json
import os
import re
import shlex
import sys


def _deny_on_crash(kind, err, _trace):
    """sys.excepthook of the hook: any error that ends it, a failed import too, denies the call.
    Python's own exit code 1 would let it through."""
    sys.stderr.write(f"review_guard: crashed ({kind.__name__}: {err}); every call is denied until it runs again. Restore the tools directory.\n")
    sys.stderr.flush()
    os._exit(2)


if __name__ == "__main__":  # before the pipeline imports: they can fail too
    sys.excepthook = _deny_on_crash

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cmd_guard
import denial_log
from pipeline import report_guard
from pipeline.configuration import ENV_AGENT_KIND, ENV_REPORT_FILE, ENV_REVIEW_DIR

try:
    import cmd_guard_rules
    from pipeline import command_wrap, guard_deadline
    from pipeline.shellwords import plain_words, short_flag, split_commands

    PARSER_FAILURE = ""
except ImportError as err:  # fail closed: main() denies every call until the shared parser imports (a crashing hook does not block)
    PARSER_FAILURE = f"review_guard: cannot import pipeline.shellwords ({err}); every call is denied until it imports again. Restore the tools directory."

    def short_flag(arg, letters) -> bool:
        """Placeholder used only when pipeline.shellwords cannot be imported (main() denies first)."""
        return False

    def split_commands(cmd, pipe=True, amp=True, newline=True) -> list[str]:
        """Placeholder used only when pipeline.shellwords cannot be imported (main() denies first)."""
        return [cmd]

    def plain_words(cmd) -> list[str] | None:
        """Placeholder used only when pipeline.shellwords cannot be imported (main() denies first)."""
        return None


from pipeline.qrun_chain import is_qrun, prefix_folders, strip_prefix
from review_guard_rules import (
    CONFIG_SCOPE_OPTS,
    DENIED_HEADS,
    DEST_ONLY,
    DEVNULL,
    FIND_DENIED,
    GIT_BIN,
    GIT_CMD_CONFIG,
    GIT_DENIED,
    GIT_ENV,
    GIT_EXPORT,
    GIT_REDIRECT_CONFIG,
    GIT_REDIRECT_OPTS,
    GIT_TIMEOUT,
    GIT_VALUE_OPTS,
    LIST_WHEN_BARE,
    NO_WORKTREE,
    PATH_KEYS,
    READONLY_GIT,
    REDIRECT,
    REVIEWER_AGENT,
    SHELL_KEYWORDS,
    TARGET_DIR_CMDS,
    TOOLS_DENIED,
    UNDO_GIT,
    UNKNOWN_CWD,
    WRITERS,
    XARGS_BAD_ARGS,
    XARGS_READ_ONLY,
    XARGS_VALUE_OPTS,
    after_option,
    cd_target,
    config_args,
    file_verdict,
    git_allowed,
    git_split,
    git_verdict,
    in_scratch,
    in_scratch_write,
    is_fix_report,
    is_report,
    is_reviewer,
    main_checkout_why,
    malformed,
    misplaced_report_why,
    moves_git,
    outside,
    readonly_form,
    readonly_git,
    real_scratch,
    redirect_verdict,
    report_target,
    resolve,
    runs_command,
    scratch_dir,
    target_dir,
    target_ok,
    test_run_why,
    under,
)

__all__ = [  # the names moved to review_guard_rules.py: re-exported here so the entry and its tests keep importing them
    "PATH_KEYS",
    "DEST_ONLY",
    "WRITERS",
    "GIT_DENIED",
    "TOOLS_DENIED",
    "NO_WORKTREE",
    "REVIEWER_AGENT",
    "is_reviewer",
    "SHELL_KEYWORDS",
    "DENIED_HEADS",
    "XARGS_READ_ONLY",
    "XARGS_VALUE_OPTS",
    "XARGS_BAD_ARGS",
    "FIND_DENIED",
    "LIST_WHEN_BARE",
    "UNDO_GIT",
    "GIT_VALUE_OPTS",
    "READONLY_GIT",
    "UNKNOWN_CWD",
    "GIT_REDIRECT_OPTS",
    "GIT_REDIRECT_CONFIG",
    "GIT_CMD_CONFIG",
    "CONFIG_SCOPE_OPTS",
    "GIT_EXPORT",
    "GIT_ENV",
    "TARGET_DIR_CMDS",
    "REDIRECT",
    "DEVNULL",
    "GIT_BIN",
    "GIT_TIMEOUT",
    "under",
    "is_fix_report",
    "is_report",
    "resolve",
    "malformed",
    "outside",
    "main_checkout_why",
    "file_verdict",
    "target_ok",
    "report_target",
    "test_run_why",
    "in_scratch_write",
    "moves_git",
    "after_option",
    "runs_command",
    "git_split",
    "config_args",
    "readonly_git",
    "readonly_form",
    "git_allowed",
    "git_verdict",
    "redirect_verdict",
    "target_dir",
    "cd_target",
    "real_scratch",
    "scratch_dir",
    "in_scratch",
]


def mktemp_verdict(args, cwd, root):
    """-> deny reason when mktemp would create a file outside ROOT or the scratch dir, else ''. A bare template lands in TMPDIR."""
    targets = []
    for i, a in enumerate(args):
        if a in ("-p", "--tmpdir") and i + 1 < len(args):
            targets.append(args[i + 1])
        elif a.startswith("--tmpdir="):
            targets.append(a.split("=", 1)[1])
        elif not a.startswith("-") and "/" in a:
            targets.append(a)
    bad = [t for t in targets if not (target_ok(t, cwd, root) or in_scratch(t, cwd, root))]
    return outside(f"`mktemp {bad[0]}`", root) if bad else ""


def write_files(cmd, args):
    files = [a for a in args if not a.startswith("-")]
    if cmd == "sed" and not any(a in ("-e", "-f") or a.startswith(("--expression", "--file")) for a in args):
        return files[1:]  # the first word is the script, not a path
    if cmd in TARGET_DIR_CMDS and (tgt := target_dir(args)):
        return [tgt]
    if cmd in DEST_ONLY:
        return files[-1:]  # a source is only read
    return files


def write_ok(tok, cwd, root):
    """True when TOK is inside the job worktree."""
    return target_ok(tok, cwd, root)


PROOF_ASK = (
    " This command stands in a `python3 -c` text. For a proof in a repository of its own, write the code to a script file in the stage scratch dir and run it "
    "by its path: `python3 -I <scratch dir>/proof.py`."
)


def wrapped_verdict(h, cwd, root, exported):
    """-> deny reason for what the call H starts: the command behind snip, cs-qrun or `uv run`, and each text a shell, eval or python runs, judged as if it
    stood alone; the log file a run writes counts as a write. Else ''."""
    inner = command_wrap.started(h)
    if inner is None:
        why = next(filter(None, (chain_verdict(text, cwd, root, exported)[0] for text in command_wrap.run_texts(h))), "")
        return f"{why}{PROOF_ASK}" if why and command_wrap.is_python(h) else why
    if inner.log and not write_ok(inner.log, cwd, root):
        return outside(f"the log file `{inner.log}`", root)
    return chain_verdict(shlex.join(inner.words), resolve(inner.folder, cwd) if inner.folder else cwd, root, exported)[0]


def xargs_denied(args):
    """True unless the command xargs runs is one of XARGS_READ_ONLY with no writing flag (no sh -c, rm, cp, sed -i ...)."""
    i = 0
    while i < len(args) and args[i].startswith("-") and args[i] != "--":
        i += 2 if args[i] in XARGS_VALUE_OPTS else 1
    i += args[i : i + 1] == ["--"]
    rest = args[i:]
    return not rest or os.path.basename(rest[0]) not in XARGS_READ_ONLY or any(a.split("=")[0] in XARGS_BAD_ARGS or short_flag(a, "o") for a in rest[1:])


def head_denied(cmd, args):
    """True for a head that is never allowed: sudo, doas, xargs of a writer, find -delete/-exec and the like."""
    return cmd in DENIED_HEADS or (cmd == "find" and bool(FIND_DENIED & set(args))) or (cmd == "xargs" and xargs_denied(args))


def _writes_files(cmd, args):
    """-> True when CMD is a file writer: tee, a WRITERS command, or sed in place (-i, --in-place)."""
    return cmd == "tee" or cmd in WRITERS or (cmd == "sed" and any(a.startswith("--in-place") or short_flag(a, "i") for a in args))


def writer_verdict(cmd, args, cwd, root):
    """-> deny reason when CMD writes a file outside ROOT (tee, WRITERS, sed -i, dd of=), else ''."""
    files = write_files(cmd, args)
    if _writes_files(cmd, args):
        bad = [f for f in files if not write_ok(f, cwd, root)]
        if bad:
            return outside(f"`{cmd} {bad[0]}`", root)
    if cmd == "dd" and any(a.startswith("of=") and not target_ok(a[3:], cwd, root) for a in args):
        return outside("the `dd of=` target", root)
    return ""


def seg_words(seg):
    """Words of SEG with quotes kept, or None when unparsable."""
    try:
        lex = shlex.shlex(seg, posix=False)
        lex.whitespace_split = True
        lex.commenters = ""
        words = list(lex)
        shlex.split(seg, posix=True)
    except ValueError:
        return search_words(seg)
    return words


def _plain_git_grep(plain):
    """-> True when the words PLAIN are a `git grep` that starts no program and works in no other repository."""
    if not plain or plain[0] != "git" or runs_command(plain[1:]):
        return False
    sub, rest, _cwd, moved = git_split(plain[1:], os.sep)
    return sub == "grep" and not moved and not any(a.startswith("--op") or short_flag(a, "O") for a in rest)


def search_words(seg):
    """Words of SEG with quotes kept when it is one plain `git grep` or `grep` that the lexer of seg_words cannot read, because its text holds an escaped
    quote; None for every other command, a grep that starts a program (-O) or sets an environment variable included."""
    words = plain_words(seg)
    try:
        plain = shlex.split(seg)
    except ValueError:
        return None
    if not words or not plain or cmd_guard_rules.parse(seg)[0]:
        return None
    if command_wrap.is_snip(plain[0]) and plain[1:2] == ["run"]:
        plain = plain[3:] if plain[2:3] == ["--"] else plain[2:]
    return words if plain[:1] == ["grep"] or _plain_git_grep(plain) else None


def denied_form(cmd):
    return f"Reviewer sessions may not run `{cmd}` with this form: it can write or delete outside the job worktree."


def head_words(seg):
    """-> (command words of SEG without leading shell keywords, assignments and wrappers such as nice, the folders `env -C` names); no words when none or
    unparsable."""
    try:
        words = shlex.split(command_wrap.bare_command(seg))  # `do rm x`, `(rm x)`: the command is what follows
    except ValueError:
        return [], []
    while words and words[0] in SHELL_KEYWORDS:
        words = words[1:]
    return strip_prefix(words)[0], prefix_folders(words)


def segment_verdict(seg, cwd, root, exported=False, text=""):
    """-> (deny reason or '', new cwd). TEXT: SEG with the quoted separators that SEG shows as `_`, for the code of a `python -c`."""
    words = seg_words(seg)
    if words is None:
        return (
            "Run one plain command per Bash call (no unbalanced quotes, no `;` or `&&` chain). review_guard: unparsable command; cannot check where it writes.",
            cwd,
        )
    why = redirect_verdict(words, cwd, root)
    if why:
        return why, cwd
    h, folders = head_words(text or seg)
    if not h:
        return "", cwd
    place = cwd
    for folder in folders:
        place = cd_target([folder], place)
    why = _head_verdict(h, place, root, exported or any(GIT_ENV.match(w) for w in words))
    move = next((call for call in command_wrap.layers(h) if os.path.basename(call[0]) == "cd"), None)
    return why, cd_target(move[1:], cwd) if move else cwd


def run_folder_why(h, cwd, root):
    """-> deny reason when the command words H are a qrun call in CWD that names a folder outside the job worktree ROOT as its place, for the run
    (`--cwd`) or for its command (`npm --prefix`, `make -C`): it would test other code than the mutated one. '' for a session with no worktree."""
    words = strip_prefix(list(h))[0]
    if not os.path.isdir(root) or not is_qrun(" ".join(words)):
        return ""
    bad = next((f for f in command_wrap.named_folders(words) if re.search(r"[$`*?]", f) or not under(resolve(f, cwd), root)), None)
    if bad is None:
        return ""
    return f"Run tests in the job worktree: this run names the folder {bad}, outside it, and would test other code than the one you mutated. Use {root}."


def _head_verdict(h, cwd, root, exported):
    """-> deny reason or '' for the command words H of one segment that runs in CWD (EXPORTED: a GIT_ variable is set for it)."""
    cmd, args = os.path.basename(h[0]), h[1:]
    if head_denied(cmd, args):
        return denied_form(cmd)
    if any(os.path.basename(x) in TOOLS_DENIED for x in h[:3]):
        return "Reviewer sessions may not run commit.py or wt.py: the driver commits and resets."
    if why := run_folder_why(h, cwd, root) or test_run_why(h, cwd, root) or wrapped_verdict(h, cwd, root, exported):
        return why
    if cmd == "git":
        return git_verdict(args, cwd, root, exported)
    if cmd == "mktemp":
        return mktemp_verdict(args, cwd, root)
    return writer_verdict(cmd, args, cwd, root)


def chain_verdict(cmd, cwd, root, exported=False):
    """-> (deny reason or '', cwd after CMD). Each `sh -c` body is judged on its own; each segment moves the cwd for the next."""
    for body in cmd_guard.shell_c_bodies(cmd):
        why = chain_verdict(body, cwd, root)[0]
        if why:
            return why, cwd
    exported = exported or bool(GIT_EXPORT.search(cmd))  # `export GIT_DIR=..;` on an earlier segment moves every later git
    masked, whole = split_commands(cmd_guard.strip_quotes(cmd)), cmd_guard.unquoted_segments(cmd)
    for seg, text in zip(masked, whole if len(whole) == len(masked) else masked, strict=True):
        why, cwd = segment_verdict(seg, cwd, root, exported, text)
        if why:
            return why, cwd
    return "", cwd


def bash_verdict(cmd, cwd, root):
    """-> deny reason or '' for the command line CMD that starts in CWD."""
    return command_wrap.limit_why(cmd) or chain_verdict(cmd, cwd, root)[0]


def verdict(data, root):
    """-> deny reason or ''. data: the hook JSON (already checked by malformed)."""
    tool, ti = data["tool_name"], data["tool_input"]
    root = os.path.realpath(root)
    if tool in PATH_KEYS:
        return file_verdict(tool, ti, root)
    if tool == "Bash":
        c = ti.get("command")
        if not isinstance(c, str):
            return "review_guard: `command` must be a string; the call cannot be checked."
        return bash_verdict(c, data.get("cwd") or os.getcwd(), root)
    return ""


def main_checkout_deny(data):
    """Deny text for an Edit/Write/NotebookEdit call naming the session's report in a wrong folder (misplaced_report_why) or a file in the main
    checkout (main_checkout_why); '' otherwise."""
    if not isinstance(data, dict) or data.get("tool_name") not in PATH_KEYS or not isinstance(data.get("tool_input"), dict):
        return ""
    p = data["tool_input"].get(PATH_KEYS[data["tool_name"]])
    cwd = data.get("cwd") or os.getcwd()
    if not isinstance(p, str) or not p or not isinstance(cwd, str):
        return ""
    return misplaced_report_why(p, cwd, os.environ.get(ENV_REPORT_FILE, "")) or main_checkout_why(p, cwd)


def report_only_deny(data):
    """Deny text for a write tool call of an agent that may write only its own report (report_guard); '' for every other call. The report path counts only
    for the agent the driver started: an agent that another session starts has none, so each write is denied."""
    kind = os.environ.get(ENV_AGENT_KIND, "")
    call = data if isinstance(data, dict) else {}
    tool, agent = call.get("tool_name"), call.get("agent_type")
    if tool == "Bash" or not report_guard.is_guarded(tool if isinstance(tool, str) else "", kind, agent):
        return ""
    known = not agent or report_guard.plain_name(agent) == report_guard.plain_name(kind)
    ti, cwd = call.get("tool_input"), call.get("cwd")
    path = ti.get(PATH_KEYS.get(tool, "")) if isinstance(ti, dict) and isinstance(tool, str) else None
    report = os.environ.get(ENV_REPORT_FILE, "") if known else ""
    return report_guard.deny_reason(path, cwd if isinstance(cwd, str) else os.getcwd(), report, kind, agent)


def log_denial(rule, data):
    """Record a deny in the stage denial log: the Bash command, or the Edit/Write path, with the session cwd."""
    tool = data.get("tool_name")
    ti = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    command = ti.get(PATH_KEYS.get(tool, "command") if isinstance(tool, str) else "command")
    cwd = data.get("cwd")
    denial_log.append(rule, command if isinstance(command, str) else "", cwd if isinstance(cwd, str) else os.getcwd())


def _deny(reason):
    """Print the PreToolUse deny decision for REASON."""
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": reason}}))


def main():
    if PARSER_FAILURE:
        _deny(PARSER_FAILURE)
        return 0
    root = os.environ.get(ENV_REVIEW_DIR)
    try:
        data = json.load(sys.stdin)
    except ValueError:
        data = None
    if why := report_only_deny(data):  # malformed input too: a read-only agent's call that cannot be read is denied
        log_denial("report_only", data if isinstance(data, dict) else {})
        _deny(why)
        return 0
    why = main_checkout_deny(data)  # every session: a linked worktree never writes the main checkout
    if why:
        log_denial("main_checkout", data)
        _deny(why)
        return 0
    if not root:
        if not (isinstance(data, dict) and is_reviewer(data.get("agent_type"))):
            return 0  # not a reviewer session
        root = NO_WORKTREE  # a reviewer the driver did not start: report files only
    bad = malformed(data)
    if bad:
        print(bad, file=sys.stderr)
        return 2
    why = verdict(data, root)
    if why:
        log_denial("guard", data)
        _deny(why)
    return 0


if __name__ == "__main__":
    if not PARSER_FAILURE:
        guard_deadline.arm("review_guard")
    sys.exit(main())
