"""vibe_confine: the bash and file-write rules of a Mistral Vibe job session.

- check(data, worktree, scratch): the pre_tool verdict, '' to allow or the deny reason. hook_main runs it as the hook process.
- _bash_reason and _write_reason: the rules check applies; _segments and _argv split a shell command into the words the shell runs.
"""

import json
import os
import re
import shlex
import sys

from .configuration import test_runners

WRITE_TOOLS = ("file_system.write_file", "file_system.edit")  # Vibe tools that write a file (the tool_input path key is PATH_KEYS)
BASH_TOOLS = (
    "file_system.bash",
    "process_start",
)  # the pre_tool `tool_name` of a shell command: Vibe sends the qualified name (its reference: hooks, wire protocol)
PATH_KEYS = ("path", "file_path")
CALLS_LOG = "vibe-calls.jsonl"  # the pre_tool calls of one session, one JSON line each (the state dir of the session)
BLOCKED_LOG = "vibe-blocked.jsonl"  # the calls that waited for an approval, one JSON line each
RECURSIVE_GREPS = ("grep", "egrep", "fgrep", "zgrep", "rgrep")
RECURSIVE_OPT_RE = re.compile(r"^(--(dereference-)?recursive|-[A-Za-z]*[rR][A-Za-z]*)$")  # -r, -R, -rn, -nR, --recursive
LS_RECURSIVE_RE = re.compile(r"^(--recursive|-[A-Za-z]*R[A-Za-z]*)$")
COMMAND_LOG_MAX = 200  # characters of a command kept in the logs
GIT_VALUE_OPTS = (
    "-C",
    "-c",
    "--git-dir",
    "--work-tree",
    "--namespace",
    "--super-prefix",
    "--config-env",
)  # global git options that take the next token as value
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_]\w*=")
REDIRECT_RE = re.compile(
    r"(?:\d*>>?\|?|\d*>&|&>)\s*((?:\"[^\"]*\"|'[^']*'|[^\s;&|<>\"'])+)"
)  # `>|` noclobber, `>&file` and `&>` redirect forms too; a quoted target keeps its spaces and is unquoted by _redirect_path
SEGMENT_SPLIT_RE = re.compile(r"&&|\|\||;|\||&|\n|[(){}`]")  # subshell, group and backtick bodies split too: a git or test call inside them is its own segment
SHELL_WORDS = ("bash", "sh", "zsh", "dash")  # shells whose `-c` string is a command line of its own
SHELL_C_RE = re.compile(r"^-[A-Za-z]*c[A-Za-z]*$")  # `-c`, `-lc`, `-ec`
WRAPPER_WORDS = (
    "env",
    "command",
    "exec",
    "nohup",
    "timeout",
    "nice",
    "ionice",
    "stdbuf",
    "xargs",
    "sudo",
    "time",
)  # words that run the next word as the command
WRAPPER_POSITIONAL = {"timeout": 1}  # wrapper words that take N positional words before the command (timeout DURATION)
WRAPPER_VALUE_OPTS = {  # per wrapper: the options that take the next token as their value
    "env": ("-u", "--unset", "-C", "--chdir"),
    "exec": ("-a",),
    "timeout": ("-s", "--signal", "-k", "--kill-after"),
    "nice": ("-n", "--adjustment"),
    "ionice": ("-c", "-n", "-p", "-P", "-u"),
    "stdbuf": ("-i", "-o", "-e"),
    "xargs": ("-a", "-d", "-E", "-I", "-L", "-n", "-P", "-s"),
    "sudo": ("-u", "-g", "-C", "-h", "-p", "-r", "-U"),
    "time": ("-f", "-o"),
}
ENV_SPLIT_OPTS = ("-S", "--split-string")  # `env -S 'cmd args'`: the value is a command line of its own
ENV_SPLIT_PREFIXES = ("-S", "--split-string=")  # the same option with the value attached
QRUN_HEAD_RE = re.compile(r"^cs-qrun\b")
DEV_NULL = "/dev/null"


def _under(path, d) -> bool:
    """True when the real PATH is D or inside it (both resolved)."""
    p, base = os.path.realpath(path), os.path.realpath(d)
    return p == base or p.startswith(base.rstrip(os.sep) + os.sep)


def _segments(cmd) -> list[str]:
    """-> the command split at chain operators, each stripped."""
    return [s.strip() for s in SEGMENT_SPLIT_RE.split(cmd) if s.strip()]


def _write_reason(path, worktree, scratch) -> str:
    """'' when PATH may be written: inside the worktree or the scratch dir; else the deny text. A `~` or `$` left after expansion is denied: the guard cannot resolve it."""
    expanded = os.path.expandvars(os.path.expanduser(path))
    if expanded.startswith("~") or "$" in expanded:
        return f"write {path} has a `~` or `$` the guard cannot resolve; the target is denied. Write to a literal path inside the worktree."
    real = os.path.join(worktree, expanded) if not os.path.isabs(expanded) else expanded
    if _under(real, worktree) or _under(real, scratch):
        return ""
    return f"write {path} is outside the job worktree {worktree} and scratch {scratch}; the practices folder is read-only. Write inside the worktree."


def _redirect_path(raw) -> str:
    """-> the file name a shell redirect RAW writes to, with its quoting removed (`"/etc/x"` -> `/etc/x`); RAW itself when it does not parse."""
    try:
        return "".join(shlex.split(raw))
    except ValueError:
        return raw


def _argv(seg) -> list[str]:
    """-> the words of SEG as the shell runs them: VAR=value words, wrapper words (WRAPPER_WORDS) with their options and positional words dropped, and the command line of `env -S`; argv[0] is reduced to its basename so `/usr/bin/git` and `./git` match the same rules as `git`."""
    try:
        argv = shlex.split(seg)
    except ValueError:
        argv = re.findall(r"[^\s\"']+", seg)
    owner, pending = "", 0  # owner: the wrapper word the loop is inside; pending: its positional words still to skip
    while argv:
        raw = argv[0]
        head = os.path.basename(raw)
        if ENV_ASSIGN_RE.match(raw):
            argv = argv[1:]
        elif head in WRAPPER_WORDS:
            owner, pending = head, WRAPPER_POSITIONAL.get(head, 0)
            argv = argv[1:]
        elif owner == "env" and (raw in ENV_SPLIT_OPTS or raw.startswith(ENV_SPLIT_PREFIXES)):
            return _env_split(raw, argv)
        elif owner and raw.startswith("-"):
            argv = argv[2:] if raw in WRAPPER_VALUE_OPTS.get(owner, ()) else argv[1:]
        elif owner and pending:
            pending -= 1
            argv = argv[1:]
        else:
            break
    if argv:
        argv = [os.path.basename(argv[0]), *argv[1:]]
    return argv


def _env_split(raw, argv) -> list[str]:
    """-> the words of an `env -S` call: the split string (a command line of its own) then the words after it. RAW is argv[0] of ARGV."""
    if raw in ENV_SPLIT_OPTS:  # the value is the next word
        return _argv(argv[1] if len(argv) > 1 else "") + argv[2:]
    text = raw.split("=", 1)[1] if raw.startswith("--split-string=") else raw[2:]  # the value is attached to the option
    return _argv(text) + argv[1:]


def _shell_c_body(argv):
    """-> the command string of a shell `-c` call in ARGV (every word after the `-c`), None when ARGV is not one."""
    if not argv or argv[0] not in SHELL_WORDS:
        return None
    for i in range(1, len(argv)):
        if SHELL_C_RE.match(argv[i]):
            return " ".join(argv[i + 1 :])
        if not argv[i].startswith("-"):
            break
    return None


def _git_subcommand(argv) -> str:
    """-> the git subcommand of ARGV (global options skipped, value options consume their value), '' when ARGV is not a git call."""
    if not argv or argv[0] != "git":
        return ""
    i = 1
    while i < len(argv):
        if argv[i] in GIT_VALUE_OPTS:
            i += 2
        elif argv[i].startswith("-"):
            i += 1
        else:
            return argv[i]
    return ""


def _git_reason(argv) -> str:
    """'' when ARGV is not a git push or commit; else the deny text."""
    sub = _git_subcommand(argv)
    if sub == "push":
        return "git push is not allowed in a job: the driver publishes. Remove the push."
    if sub == "commit":
        return "git commit is not allowed except through `wt.py commit`. Use `python3 -I .claude/tools/wt.py commit`."
    return ""


def _recursive_reason(argv) -> str:
    """The deny text for a recursive search (`grep -r`, `ls -R`): Vibe always asks for an approval for a recursive reader (it "can open sensitive files it never names"),
    and a headless run cannot give one, so the call would only be refused with no hint. Telling the model the way out saves its turns."""
    if not argv:
        return ""
    name = os.path.basename(argv[0])
    opts = []
    for a in argv[1:]:
        if a == "--":
            break
        opts.append(a)
    recursive = (name in RECURSIVE_GREPS and any(RECURSIVE_OPT_RE.match(a) for a in opts)) or (name == "ls" and any(LS_RECURSIVE_RE.match(a) for a in opts))
    if not recursive:
        return ""
    return (
        f"`{name}` with a recursive option needs an approval that this run cannot give, so it is refused. Do not retry it in another form. "
        "Name the files instead: `ls DIR`, then `grep PATTERN DIR/one.md DIR/two.md` (a glob such as `DIR/*.md` works)."
    )


def _bash_reason(cmd, worktree, scratch) -> str:
    """'' when the shell command is allowed; else the deny text of the first rule it breaks. A shell `-c` string is checked as a command of its own. Shell redirects are checked here; every other shell write (cp, tee, rm, sed -i, ...) is bounded by outside_workdir in the job config, and a file an interpreter writes is not checked (LIMIT in the config comment)."""
    for seg in _segments(cmd):
        argv = _argv(seg)
        body = _shell_c_body(argv)
        if body is not None:
            why = _bash_reason(body, worktree, scratch)
            if why:
                return why
        why = _git_reason(argv) or _recursive_reason(argv)
        if why:
            return why
        head = shlex.join(argv)
        if argv and not QRUN_HEAD_RE.match(head) and any(re.match(r, head) for r in test_runners()):
            return f"test run `{head}` is not wrapped in cs-qrun. Run it as `cs-qrun -- {head}`."
    for m in REDIRECT_RE.finditer(cmd):
        target = _redirect_path(m.group(1))
        if target == DEV_NULL:
            continue
        if _write_reason(target, worktree, scratch):
            return f"shell redirect to {target} is outside the job worktree {worktree} and scratch {scratch}. Redirect inside the worktree."
    return ""


def check(data, worktree, scratch) -> str:
    """-> '' to allow the Vibe pre_tool call DATA ({tool_name, tool_input}, the payload of Vibe's hooks), or the deny reason."""
    tool = data.get("tool_name")
    args = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    if tool in WRITE_TOOLS:
        p = next((args[k] for k in PATH_KEYS if isinstance(args.get(k), str) and args.get(k)), "")
        if not p:
            return f"{tool} call has no usable path key ({'/'.join(PATH_KEYS)}); the call is denied. Pass the target path."
        return _write_reason(p, worktree, scratch)
    if tool in BASH_TOOLS:
        cmd = args.get("command")
        if not isinstance(cmd, str):
            return "bash call has no usable command string; the call is denied. Pass the command as a string."
        return _bash_reason(cmd, worktree, scratch)
    return ""


def _append(path, record) -> None:
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")


def _rows(path) -> list[dict]:
    """-> the JSON lines of the log at PATH (none when it does not exist or a line is not JSON)."""
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if isinstance(row, dict):
                    rows.append(row)
    except OSError:
        return []
    return rows


def _record_call(data, state) -> None:
    """Log the pre_tool call: the approval notice that follows names only the tool, so the command is read from here."""
    tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    cmd = tool_input.get("command") or tool_input.get("path") or tool_input.get("file_path") or ""
    _append(os.path.join(state, CALLS_LOG), {"tool": data.get("tool_name"), "command": str(cmd)[:COMMAND_LOG_MAX]})


def _record_blocked(data, state) -> None:
    """An `approval_requested` notice: a headless run cannot answer it, so the call is refused. Log it with the command of the last pre_tool call."""
    if data.get("notification_type") != "approval_requested":
        return
    calls = _rows(os.path.join(state, CALLS_LOG))
    last = calls[-1] if calls else {}
    _append(os.path.join(state, BLOCKED_LOG), {"tool": data.get("tool_name") or last.get("tool"), "command": last.get("command", "")})


def _log_blocked(state, tool, why) -> None:
    """Count a call the guard refused: the model sees the reason, and too many refusals stop the run (stop_reason)."""
    try:
        calls = _rows(os.path.join(state, CALLS_LOG))
        last = calls[-1] if calls else {}
        _append(os.path.join(state, BLOCKED_LOG), {"tool": last.get("tool") or tool, "command": last.get("command", ""), "why": str(why)[:COMMAND_LOG_MAX]})
    except OSError:
        pass


def stop_reason(state, limit, mark) -> str:
    """-> the answer that ends the run when LIMIT or more calls waited for an approval (LIMIT 0: never), else ''. It starts with MARK."""
    blocked = _rows(os.path.join(state, BLOCKED_LOG))
    if not limit or len(blocked) < limit:
        return ""
    seen = "; ".join(f"{b.get('command') or b.get('tool')}" for b in blocked[:limit])
    return (
        f"{mark}: {len(blocked)} tool calls were refused and not run (the guard denied them, or they needed an approval that a headless run cannot give): {seen}. "
        "Stopped instead of trying more forms of the same call."
    )


def _json_in():
    data = json.load(sys.stdin)
    if not isinstance(data, dict):
        raise ValueError("hook input is not a JSON object")
    return data


def hook_main(argv) -> int:
    """Hook entry: `hook_main([mode, worktree, scratch, state, limit, mark])`. Modes: `start` prepares the scratch dir; `pre-tool` prints {decision, reason} on deny and logs the call
    in the state dir; `notify` logs an approval request as blocked; `pre-llm` ends the run (deny) once LIMIT calls were blocked. `pre-tool` fails closed on bad input; `notify` and `pre-llm` fail open."""
    if len(argv) < 3:
        print(json.dumps({"decision": "deny", "reason": "hook called without mode, worktree and scratch; the call is denied."}))
        return 0
    mode, worktree, scratch = argv[0], argv[1], argv[2]
    state = argv[3] if len(argv) > 3 else scratch
    if mode == "start":
        os.makedirs(scratch, exist_ok=True)
        return 0
    if mode in ("notify", "pre-llm"):
        try:
            if mode == "notify":
                _record_blocked(_json_in(), state)
            else:
                why = stop_reason(state, int(argv[4]) if len(argv) > 4 else 0, argv[5] if len(argv) > 5 else "blocked")
                if why:
                    print(json.dumps({"decision": "deny", "reason": why}))
        except (ValueError, OSError):
            pass
        return 0
    try:
        data = _json_in()
        why = check(data, os.path.abspath(worktree), os.path.abspath(scratch))
        _record_call(data, state)
    except (ValueError, OSError) as err:
        why = f"hook input cannot be checked ({err}); the call is denied."
    if why:
        _log_blocked(state, "refused by the guard", why)
        print(json.dumps({"decision": "deny", "reason": why}))
    return 0
