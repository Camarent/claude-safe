"""agent_files' tool implementations: the read-only tools the explorer model calls (find, nav, bash, git, read) and their result cut (split from agent_files, task-17).

run_tool dispatches one tool call; every tool answers with text or raises _ToolFinalError with its last answer. Callers import these names from localmodel.agent_files_rules.
"""

import os
import subprocess

from pipeline import gitx
from pipeline.shellwords import short_flag
from pipeline.util import swallowed

MAX_RESULT = 3000  # chars of one tool result handed back to the model
READ_LINES = 80
GIT_OK = ("ls-files", "log", "grep", "show")
BOXES: dict[str, str] = {}  # {repo name: live repo dir}; when set, the read-only `bash` tool runs there, confined by safeshell (see explore.py)


def _lp(repo, *args, t=60):
    try:
        return subprocess.run(["lp", *args], cwd=repo, capture_output=True, text=True, timeout=t, check=False).stdout
    except (OSError, subprocess.TimeoutExpired) as ex:
        swallowed("agent_files_rules._lp", ex)  # lp missing or too slow: the tool result is empty
        return ""


def repo_rel(root, path):
    """Repo-relative path of PATH (absolute or relative; symlinks and `..` resolved); None when it is not a path inside ROOT."""
    base = os.path.realpath(root)
    rel = os.path.relpath(os.path.realpath(os.path.join(base, path)), base)
    return None if rel in (os.curdir, os.pardir) or rel.startswith(os.pardir + os.sep) else rel


class _ToolFinalError(Exception):
    """A tool result that is returned as is: an error line, or output already cut to its own limit."""


_NAV_ARGS = {  # tool -> (nav subcommand, argument keys, timeout)
    "outline": ("outline", ("file",), 60),
    "refs": ("refs", ("name",), 60),
    "def": ("def", ("file", "symbol"), 90),
    "hover": ("hover", ("file", "symbol"), 90),
    "symbols": ("symbols", ("name",), 90),
    "diag": ("diag", ("file",), 90),
}


def _tool_bash(a):
    if a.get("repo") not in BOXES:
        raise _ToolFinalError("error: no shell in this run")
    import safeshell

    raise _ToolFinalError(safeshell.run(str(a["cmd"]), BOXES[a["repo"]])[: MAX_RESULT * 2])


def _tool_git(root, a):
    import shlex

    argv = shlex.split(str(a["args"]))
    if not argv or argv[0] not in GIT_OK or any(x.startswith(("--output", "--ext-diff", "-c")) for x in argv):
        raise _ToolFinalError("error: allowed git commands: " + ", ".join(GIT_OK))
    if argv[0] == "grep" and any(x == "-f" or x.startswith(("--file", "--open-files")) or short_flag(x, "fO") for x in argv):
        raise _ToolFinalError("error: git grep: no -f, --file or -O (reads a file or runs a pager)")
    return gitx.run(root, "--no-pager", *argv).stdout


def _tool_read(root, a):
    rel = repo_rel(root, str(a["file"]))
    if rel is None:
        raise _ToolFinalError("error: path outside the repo")
    p = os.path.join(os.path.realpath(root), rel)
    s, e = max(int(a["start"]), 1), int(a["end"])
    with open(p, encoding="utf-8", errors="replace") as fh:
        lines = fh.read().splitlines()[s - 1 : min(e, s + READ_LINES - 1)]
    return "\n".join(f"{s + i}: {x}" for i, x in enumerate(lines))


def _tool_out(root, name, a):
    """Raw result of tool NAME; raises _ToolFinalError for a result that skips the common cut."""
    if name == "find":
        return _lp(root, "find", str(a["query"]), "--no-model")
    if name in _NAV_ARGS:
        sub, keys, t = _NAV_ARGS[name]
        return _lp(root, "nav", sub, *[str(a[k]) for k in keys], t=t)
    if name == "bash":
        return _tool_bash(a)
    if name == "git":
        return _tool_git(root, a)
    if name == "read":
        return _tool_read(root, a)
    raise _ToolFinalError("error: unknown tool")


def run_tool(repos, name, a):
    """Result text of one tool call; an unknown repo or a bad argument gives a one-line error, never an exception."""
    root = repos.get(a.get("repo"))
    if root is None:
        return "error: unknown repo; use one of " + ", ".join(repos)
    try:
        out = _tool_out(root, name, a)
    except _ToolFinalError as fin:
        return str(fin)
    except (KeyError, ValueError, OSError, subprocess.TimeoutExpired) as ex:
        return f"error: {str(ex)[:100]}"
    return (out.strip() or "(no result)")[:MAX_RESULT]
