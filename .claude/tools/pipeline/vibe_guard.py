"""vibe_guard: confinement of a Mistral Vibe session to its job worktree.

- confine(worktree, home): writes the job config (TOML) under the job scratch dir (ENV_SCRATCH_DIR), never under the user's ~/.vibe.
  The config denies outside-workdir access, drops the project context and auto-allows bash; a process_start hook and a pre_tool hook are wired.
- enabled_tools(agent_tools) maps the agent frontmatter tools (Claude names) to Vibe tool names through VIBE_TOOL_MAP; unmapped tools are dropped.
- add_dirs(home): the practices folder, passed with --add-dir (read-only: every write outside the worktree and scratch is denied).
- check(data, worktree, scratch): the pre_tool verdict, '' to allow or the deny reason. hook_main runs it as the hook process.
- diff_check(worktree, base, allowed_paths, allow_claude): post-run violations of the job diff.
"""

import json
import os
import re
import shlex
import sys

from . import gitx
from .configuration import ENV_SCRATCH_DIR, PRACTICES_DIR, test_runners

VIBE_TOOL_MAP = {"Read": "read", "Edit": "edit", "Write": "write", "Grep": "grep", "Bash": "bash"}  # agent frontmatter tool -> Vibe tool name
VIBE_CONFIG_DIR = "vibe-home"  # dir under the job scratch dir that holds the job config
VIBE_CONFIG_NAME = "config.toml"
VIBE_HOME_DIR = ".vibe"  # the user's Vibe home: the job config never goes there
WRITE_TOOLS = ("file_system.write_file", "file_system.edit")  # Vibe tools that write a file (the tool_input path key is PATH_KEYS)
BASH_TOOL = "bash"
PATH_KEYS = ("path", "file_path")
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
REPORT_RE = re.compile(r"^report-.*\.md$")
VERDICT_START = "VERDICT:"
CLAUDE_DIR = ".claude"
DEV_NULL = "/dev/null"


def enabled_tools(agent_tools) -> list[str]:
    """-> the Vibe tool names for the agent frontmatter tools list, in order, without duplicates; unmapped tools (Task, Glob, ...) are dropped."""
    out = []
    for t in agent_tools:
        v = VIBE_TOOL_MAP.get(t)
        if v and v not in out:
            out.append(v)
    return out


def frontmatter_tools(role_file) -> list[str]:
    """-> the `tools:` list of an agent role file (YAML frontmatter between the first two `---` lines); [] when there is none."""
    with open(role_file, encoding="utf-8") as f:
        lines = f.read().splitlines()
    if not lines or lines[0].strip() != "---":
        return []
    for line in lines[1:]:
        if line.strip() == "---":
            break
        if line.startswith("tools:"):
            return [t.strip() for t in line[len("tools:") :].split(",") if t.strip()]
    return []


def add_dirs(home) -> list[str]:
    """-> the dirs given to vibe --add-dir: the practices folder under `home`, read-only for the session."""
    return [os.path.join(home, os.path.basename(PRACTICES_DIR))]


def _toml_str(s) -> str:
    """A TOML basic string for S (JSON string escapes are valid TOML escapes)."""
    return json.dumps(s)


def _config_text(worktree, scratch) -> str:
    """-> the job config TOML: outside-workdir deny, no project context, bash auto-allowed, the two hooks."""
    hook = _hook_command("pre-tool", worktree, scratch)
    start = _hook_command("start", worktree, scratch)
    return "\n".join(
        [
            "# job config written by vibe_guard.confine: one per job, under the job scratch dir",
            'outside_workdir = "deny"',
            "include_project_context = false",
            "# bash is auto-allowed: the pre_tool hook checks shell redirects only; outside_workdir = deny bounds every other shell write (cp, tee, rm, sed -i, ...);",
            "# LIMIT: a file an interpreter writes (python3 -c open(...)) is not checked by the hook.",
            "",
            "[tools.bash]",
            'permission = "always"',
            "",
            "[[hooks]]",
            'event = "process_start"',
            f"command = {_toml_str(start)}",
            "",
            "[[hooks]]",
            'event = "pre_tool"',
            f"command = {_toml_str(hook)}",
            "",
        ]
    )


def _hook_command(mode, worktree, scratch) -> str:
    """-> the shell command of a hook: `python3 -I -c` that puts the tools dir on sys.path and runs hook_main(mode, worktree, scratch)."""
    tools = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    code = f"import sys; sys.path.insert(0, {tools!r}); from pipeline.vibe_guard import hook_main; sys.exit(hook_main(sys.argv[1:]))"
    return " ".join(shlex.quote(a) for a in (sys.executable, "-I", "-c", code, mode, worktree, scratch))


def confine(worktree, home) -> str:
    """Writes the job config under the job scratch dir (ENV_SCRATCH_DIR) and -> its path. Refuses a scratch dir under the user's Vibe home."""
    scratch = os.environ.get(ENV_SCRATCH_DIR, "")
    if not scratch:
        raise ValueError(f"{ENV_SCRATCH_DIR} is not set: the job config needs the job scratch dir")
    scratch = os.path.abspath(scratch)
    if _under(scratch, os.path.join(os.path.abspath(home), VIBE_HOME_DIR)):
        raise ValueError(f"job scratch dir {scratch} is under the user Vibe home: refused")
    d = os.path.join(scratch, VIBE_CONFIG_DIR)
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, VIBE_CONFIG_NAME)
    with open(path, "w", encoding="utf-8") as f:
        f.write(_config_text(os.path.abspath(worktree), scratch))
    return path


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


def _bash_reason(cmd, worktree, scratch) -> str:
    """'' when the shell command is allowed; else the deny text of the first rule it breaks. A shell `-c` string is checked as a command of its own. Shell redirects are checked here; every other shell write (cp, tee, rm, sed -i, ...) is bounded by outside_workdir in the job config, and a file an interpreter writes is not checked (LIMIT in the config comment)."""
    for seg in _segments(cmd):
        argv = _argv(seg)
        body = _shell_c_body(argv)
        if body is not None:
            why = _bash_reason(body, worktree, scratch)
            if why:
                return why
        why = _git_reason(argv)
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
    """-> '' to allow the Vibe tool call DATA ({tool_name, args}), or the deny reason."""
    tool = data.get("tool_name")
    args = data.get("args") if isinstance(data.get("args"), dict) else {}
    if tool in WRITE_TOOLS:
        p = next((args[k] for k in PATH_KEYS if isinstance(args.get(k), str) and args.get(k)), "")
        if not p:
            return f"{tool} call has no usable path key ({'/'.join(PATH_KEYS)}); the call is denied. Pass the target path."
        return _write_reason(p, worktree, scratch)
    if tool == BASH_TOOL:
        cmd = args.get("command")
        if not isinstance(cmd, str):
            return "bash call has no usable command string; the call is denied. Pass the command as a string."
        return _bash_reason(cmd, worktree, scratch)
    return ""


def hook_main(argv) -> int:
    """Hook entry: `start` prepares the scratch dir; `pre-tool` reads the hook JSON on stdin and prints {decision, reason} on deny. Fails closed on bad input and on too few arguments."""
    if len(argv) < 3:
        print(json.dumps({"decision": "deny", "reason": "vibe_guard: hook called without mode, worktree and scratch; the call is denied."}))
        return 0
    mode, worktree, scratch = argv[0], argv[1], argv[2]
    if mode == "start":
        os.makedirs(scratch, exist_ok=True)
        return 0
    try:
        data = json.load(sys.stdin)
        if not isinstance(data, dict):
            raise ValueError("hook input is not a JSON object")
        why = check(data, os.path.abspath(worktree), os.path.abspath(scratch))
    except (ValueError, OSError) as err:
        why = f"vibe_guard: hook input cannot be checked ({err}); the call is denied."
    if why:
        print(json.dumps({"decision": "deny", "reason": why}))
    return 0


def _is_report(p) -> bool:
    return bool(REPORT_RE.match(os.path.basename(p)))


def report_verdict_ok(path) -> bool:
    """True when the report file's first line starts with VERDICT:."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            first = f.readline()
    except OSError:
        return False
    return first.startswith(VERDICT_START)


def _allowed(p, allowed_paths) -> bool:
    return any(p == a or p.startswith(a.rstrip("/") + "/") for a in allowed_paths)


def _changed(worktree, base) -> list[str]:
    """-> the paths the job changed: diff against BASE plus every untracked file, git-ignored ones included."""
    diff = gitx.out(worktree, "diff", "--name-only", base).splitlines()
    untracked = gitx.out(worktree, "ls-files", "-o").splitlines()
    return sorted({p for p in diff + untracked if p})


def diff_check(worktree, base, allowed_paths, allow_claude=False) -> list[str]:
    """-> the violations of the job diff (empty when clean): paths outside ALLOWED_PATHS, .claude/ paths unless ALLOW_CLAUDE, git-ignored paths, `..` or a symlink out of the worktree, a report without VERDICT:.
    Caller contract: git-ignored files are violations, and the untracked list keeps them, so the caller must remove test caches (`__pycache__`, `*.pyc`) from the worktree before this check, or every job that ran a test fails."""
    root = os.path.abspath(worktree)
    bad = []
    try:
        changed = _changed(root, base)
    except RuntimeError as err:
        bad.append(f"base: {base} cannot be diffed: {err}")
        return bad
    ignored = set(gitx.ignored(root, changed))
    for p in changed:
        if ".." in p.split("/"):
            bad.append(f"dotdot: {p} has `..` and leaves the worktree")
            continue
        real = os.path.join(root, p)
        if os.path.islink(real) and not _under(os.path.realpath(real), root):
            bad.append(f"symlink: {p} points outside the worktree")
        if not allow_claude and (p == CLAUDE_DIR or p.startswith(CLAUDE_DIR + "/")):
            bad.append(f"claude: {p} is under .claude/ and was not allowed")
        if p in ignored:
            bad.append(f"ignored: {p} is git-ignored")
        if not _allowed(p, allowed_paths):
            bad.append(f"outside: {p} is not in the allowed set")
        if _is_report(p) and os.path.isfile(real) and not report_verdict_ok(real):
            bad.append(f"report: {p} first line does not start with {VERDICT_START}")
    return bad
