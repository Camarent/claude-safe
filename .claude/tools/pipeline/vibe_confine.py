"""vibe_confine: the bash and file-write rules of a Mistral Vibe job session.

- check(data, worktree, scratch): the pre_tool verdict, '' to allow or the deny reason. hook_main runs it as the hook process.
- _bash_reason and _write_reason: the rules check applies; _segments and _argv split a shell command into the words the shell runs.
"""

import glob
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
RECURSIVE_OPT_RE = re.compile(r"^(--(dereference-)?recursive|-[A-Za-z0-9]*[rR][A-Za-z0-9]*)$")  # -r, -R, -rn, -nR, -rA3, --recursive
REDIRECT_WORD_RE = re.compile(r"^(\d*>>?|&>>?|\d*<)(.*)$")  # a shell redirect word: `2>/dev/null` (target attached) or `>` (target is the next word)
GREP_VALUE_LETTERS = "efmABC"  # short grep options that take a value: the rest of the bundle, else the next word
GREP_VALUE_LONG = ("--regexp", "--file", "--max-count", "--after-context", "--before-context", "--context", "--include", "--exclude", "--exclude-dir")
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
GIT_CONFIG_OPTS = ("-c", "--config-env")  # global git options whose value is `NAME=...`: NAME is a config key
GIT_ALIAS_PREFIX = "alias."  # an alias can hide a push or commit behind any other subcommand name
GIT_ALIAS_DENY = "git -c alias.* is not allowed in a job: an alias can hide a push or commit. Remove the alias config."
GIT_ENV_CONFIG_RE = re.compile(r"^GIT_CONFIG_(COUNT|PARAMETERS|KEY_\d+|VALUE_\d+)$")  # env vars that git reads as config pairs, the env form of `-c`
GIT_CONFIG_READ_OPTS = ("--get", "--get-all", "--get-regexp", "--get-urlmatch", "--list", "-l")  # `git config` reads: no write
GIT_CONFIG_WRITE_OPTS = ("--unset", "--unset-all", "--add", "--replace-all", "--rename-section", "--remove-section")
GIT_CONFIG_READ_SUBS = ("get", "get-all", "get-regexp", "get-urlmatch", "list")  # `git config <subcommand>` forms that only read
GIT_CONFIG_WRITE_SUBS = ("set", "add", "unset", "unset-all", "replace-all", "rename-section", "remove-section")  # `git config <subcommand>` forms that write
GIT_CONFIG_FILE_OPTS = ("-f", "--file", "--blob")  # `git config` options that take the next word as value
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
CD_SEGMENT_RE = re.compile(rf"^cd\s+(?P<target>[^;&|<>]+?)(?:\s+2>{re.escape(DEV_NULL)})?$")  # `cd TARGET`, optional stderr redirect to DEV_NULL
CD_JOINERS = ("&&", ";")  # the chain operators after a leading cd that the cd can be dropped with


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


def _split_words(seg) -> list[str]:
    """-> the shell words of SEG, raw: VAR=value words and wrapper words are kept (quotes removed)."""
    try:
        return shlex.split(seg)
    except ValueError:
        return re.findall(r"[^\s\"']+", seg)


def _argv(seg) -> list[str]:
    """-> the words of SEG as the shell runs them: VAR=value words, wrapper words (WRAPPER_WORDS) with their options and positional words dropped, and the command line of `env -S`; argv[0] is reduced to its basename so `/usr/bin/git` and `./git` match the same rules as `git`."""
    argv = _split_words(seg)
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


def _git_sub_index(argv) -> int:
    """-> the index in ARGV of the git subcommand (global options skipped, value options consume their value), -1 when ARGV is not a git call or has none."""
    if not argv or argv[0] != "git":
        return -1
    i = 1
    while i < len(argv):
        if argv[i] in GIT_VALUE_OPTS:
            i += 2
        elif argv[i].startswith("-"):
            i += 1
        else:
            return i
    return -1


def _git_subcommand(argv) -> str:
    """-> the git subcommand of ARGV, '' when ARGV is not a git call."""
    i = _git_sub_index(argv)
    return argv[i] if i >= 0 else ""


def _config_positionals(args) -> list[str]:
    """-> the positional words of the `git config` ARGS, the value of a file option (`-f FILE`) skipped with its value and the other options dropped."""
    positional, j = [], 0
    while j < len(args):
        if args[j] in GIT_CONFIG_FILE_OPTS:
            j += 2
        elif args[j].startswith("-"):
            j += 1
        else:
            positional.append(args[j])
            j += 1
    return positional


def _config_alias_write(argv) -> bool:
    """True when ARGV is a `git config` call that writes an alias.* key (a set, add, unset or replace). A read (`--get`, `--list`, or the key alone) is not a write."""
    i = _git_sub_index(argv)
    if i < 0 or argv[i] != "config":
        return False
    args = argv[i + 1 :]
    if any(a in GIT_CONFIG_READ_OPTS for a in args):
        return False
    positional = _config_positionals(args)
    if not positional or positional[0] in GIT_CONFIG_READ_SUBS:
        return False
    sub_write = positional[0] in GIT_CONFIG_WRITE_SUBS
    if sub_write:
        positional = positional[1:]
    if not positional or not positional[0].lower().startswith(GIT_ALIAS_PREFIX):
        return False
    return sub_write or len(positional) >= 2 or any(a in GIT_CONFIG_WRITE_OPTS for a in args)


def _is_git_call(cmd) -> bool:
    """True when some segment of CMD is a git call: argv[0] is git, or a shell `-c` body of a segment contains one (checked recursively, so `sh -c 'git ...'` counts)."""
    for seg in _segments(cmd):
        argv = _argv(seg)
        if argv and argv[0] == "git":
            return True
        body = _shell_c_body(argv)
        if body is not None and _is_git_call(body):
            return True
    return False


def _env_config_reason(cmd, git_call) -> str:
    """'' unless GIT_CALL (the command has a git call, see _is_git_call) is true and a word of CMD sets a git env config name (`GIT_CONFIG_COUNT=1 git ...`, or an earlier `export GIT_CONFIG_COUNT=1` segment): git reads those as config pairs, so an alias can be set this way. Scanned on the raw words of CMD, since _argv drops the VAR=value words."""
    if not git_call:
        return ""
    for word in _split_words(cmd):
        if ENV_ASSIGN_RE.match(word) and GIT_ENV_CONFIG_RE.match(word.split("=", 1)[0]):
            return "git env config (GIT_CONFIG_COUNT or GIT_CONFIG_KEY_<n>) is not allowed in a job: it can set an alias that hides a push or commit. Remove the env assign."
    return ""


def _git_config_names(argv) -> list[str]:
    """-> the config names that the global `-c NAME=VALUE` and `--config-env NAME=ENVVAR` options of git ARGV set (before the subcommand, both the separate and the attached forms)."""
    if not argv or argv[0] != "git":
        return []
    names, i = [], 1
    while i < len(argv):
        word = argv[i]
        if word in GIT_VALUE_OPTS:
            if word in GIT_CONFIG_OPTS and i + 1 < len(argv):
                names.append(argv[i + 1].split("=", 1)[0])
            i += 2
        elif word.startswith("--config-env="):
            names.append(word[len("--config-env=") :].split("=", 1)[0])
            i += 1
        elif word.startswith("-c") and not word.startswith("--") and len(word) > 2:
            names.append(word[2:].split("=", 1)[0])  # attached form `-cNAME=VALUE`
            i += 1
        elif word.startswith("-"):
            i += 1
        else:
            break
    return names


def _git_reason(argv) -> str:
    """'' when ARGV is not a git push or commit or alias config; else the deny text."""
    if any(name.lower().startswith(GIT_ALIAS_PREFIX) for name in _git_config_names(argv)):
        return GIT_ALIAS_DENY
    sub = _git_subcommand(argv)
    if sub == "config" and _config_alias_write(argv):
        return GIT_ALIAS_DENY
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
        "Name the files instead, with Vibe's grep tool or bash: `ls DIR`, then `grep PATTERN DIR/one.md DIR/two.md` (a glob such as `DIR/*.md` works)."
    )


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
    argv = _argv(seg)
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
    after = _argv(new)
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
    parts = re.split(f"({SEGMENT_SPLIT_RE.pattern})", cmd)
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


def _bash_reason(cmd, worktree, scratch) -> str:
    """'' when the shell command is allowed; else the deny text of the first rule it breaks. A shell `-c` string is checked as a command of its own. Shell redirects are checked here; every other shell write (cp, tee, rm, sed -i, ...) is bounded by outside_workdir in the job config, and a file an interpreter writes is not checked (LIMIT in the config comment)."""
    segs = _segments(cmd)
    why = _env_config_reason(cmd, _is_git_call(cmd))
    if why:
        return why
    for seg in segs:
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
    _append(
        os.path.join(state, BLOCKED_LOG),
        {
            "tool": data.get("tool_name") or last.get("tool"),
            "command": last.get("command", ""),
            "why": str(data.get("message") or data.get("reason") or "needs an approval")[:COMMAND_LOG_MAX],
        },
    )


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
    seen = "; ".join(f"{b.get('command') or b.get('tool')} [{b.get('why') or 'refused'}]" for b in blocked[:limit])
    return (
        f"{mark}: {len(blocked)} tool calls were refused and not run (the guard denied them, or they needed an approval that a headless run cannot give): {seen}. "
        "Stopped instead of trying more forms of the same call."
    )


def _rewritten(data, worktree):
    """-> (True, DATA with the rewritten command) when a bash call has a recursive grep over plain files, else (False, DATA): the call then runs without the approval Vibe asks for a recursive reader."""
    tool_input = data.get("tool_input") if isinstance(data.get("tool_input"), dict) else {}
    cmd = tool_input.get("command")
    if data.get("tool_name") not in BASH_TOOLS or not isinstance(cmd, str):
        return False, data
    new = rewrite_command(cmd, str(data.get("cwd") or worktree))
    if new is None:
        return False, data
    return True, {**data, "tool_input": {**tool_input, "command": new}}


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
    rewritten = False
    try:
        data = _json_in()
        rewritten, data = _rewritten(data, os.path.abspath(worktree))
        why = check(data, os.path.abspath(worktree), os.path.abspath(scratch))
        _record_call(data, state)
    except (ValueError, OSError) as err:
        why = f"hook input cannot be checked ({err}); the call is denied."
    if why:
        _log_blocked(state, "refused by the guard", why)
        print(json.dumps({"decision": "deny", "reason": why}))
    elif rewritten:
        print(json.dumps({"decision": "allow", "hook_specific_output": {"tool_input": data["tool_input"]}}))
    return 0
