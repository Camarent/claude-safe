"""vibe_guard: confinement of a Mistral Vibe session to its job worktree.

- confine(worktree, home): writes the job config (TOML) under the job scratch dir (ENV_SCRATCH_DIR), never under the user's ~/.vibe.
  The config denies outside-workdir access, drops the project context and auto-allows bash; a process_start hook and a pre_tool hook are wired.
- enabled_tools(agent_tools) maps the agent frontmatter tools (Claude names) to Vibe tool names through VIBE_TOOL_MAP; unmapped tools are dropped.
- add_dirs(home): the practices folder, passed with --add-dir (read-only: every write outside the worktree and scratch is denied).
- diff_check(worktree, base, allowed_paths, allow_claude): post-run violations of the job diff.
- check and hook_main live in vibe_confine (the bash and write rules); they are re-exported here.
"""

import json
import os
import threading
import re
import shlex
import sys

from . import gitx
from .configuration import ENV_SCRATCH_DIR, PRACTICES_DIR
from .vibe_confine import _under, check, hook_main

__all__ = [  # check and hook_main are re-exported: callers reach the hook rules through vibe_guard
    "add_dirs",
    "check",
    "confine",
    "diff_check",
    "enabled_tools",
    "frontmatter_tools",
    "hook_main",
    "report_verdict_ok",
]


VIBE_TOOL_MAP = {"Read": "read", "Edit": "edit", "Write": "write", "Grep": "grep", "Bash": "bash"}  # agent frontmatter tool -> Vibe tool name
VIBE_CONFIG_DIR = "vibe-home"  # dir under the job scratch dir that holds the job config
VIBE_CONFIG_NAME = "config.toml"
VIBE_KEY_FILE = ".env"  # where Vibe keeps the API key in its home; the job home gets a link to the user's file (this code never reads the key)
VIBE_HOME_DIR = ".vibe"  # the user's Vibe home: the job config never goes there
REPORT_RE = re.compile(r"^report-.*\.md$")
VERDICT_START = "VERDICT:"
CLAUDE_DIR = ".claude"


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


def add_dirs(home=None) -> list[str]:
    """-> the dirs given to vibe --add-dir: the pipeline's practices folder (PRACTICES_DIR, next to the tools that run; HOME is the user's home and is not used:
    `~/practices` does not exist, the folder is `~/.claude/practices`), read-only for the session."""
    return [PRACTICES_DIR]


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
    code = f"import sys; sys.path.insert(0, {tools!r}); from pipeline.vibe_confine import hook_main; sys.exit(hook_main(sys.argv[1:]))"
    return " ".join(shlex.quote(a) for a in (sys.executable, "-I", "-c", code, mode, worktree, scratch))


def confine(worktree, home, scratch=None) -> str:
    """Writes the job config under the job scratch dir and -> its path. SCRATCH is the job scratch dir the driver passes per job (env_extra); without it the process
    environment (ENV_SCRATCH_DIR) is read. Refuses a scratch dir under the user's Vibe home."""
    scratch = scratch or os.environ.get(ENV_SCRATCH_DIR, "")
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
    _link_key(d, home)
    return path


def _link_key(job_home, home) -> None:
    """Link the user's Vibe key file into the job's Vibe home: VIBE_HOME points at the job dir, so Vibe looks for its key there. The link is replaced on every run; no
    link when the user has no key file (Vibe then reports the missing key itself). This code never opens the file."""
    src = os.path.join(os.path.abspath(home), VIBE_HOME_DIR, VIBE_KEY_FILE)
    dst = os.path.join(job_home, VIBE_KEY_FILE)
    if not os.path.isfile(src):
        return
    tmp = f"{dst}.{os.getpid()}.{threading.get_ident()}"  # a unique name, then an atomic replace: sessions of one job dir may call this at once
    try:
        os.symlink(src, tmp)
        os.replace(tmp, dst)
    finally:
        if os.path.lexists(tmp):
            os.remove(tmp)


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
