"""Gate-run record: which command passed on which working tree. `tree_hash` names the tracked tree, nested repos included,
through a temp index, so the real index is never touched; a tree with untracked files has no name. `record` appends one JSON line per gate run to
<git common dir>/gate-runs.jsonl; `find_passed` looks up a green run of the same command on the same tree.
Nothing here raises on a git or file error: a failure means "no record" (None)."""

import contextlib
import hashlib
import json
import os
import re
import shlex
import shutil
import tempfile
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path

from . import worktree_base
from .configuration import SHELL_ESCAPE_RE, SHELL_QUOTE_RE, SHELL_SYNTAX_RE
from .gitx import try_run
from .util import strip_qrun_prefix

RECORD_FILE = "gate-runs.jsonl"
QRUN_NAMES = ("cs-qrun", "qrun.py")  # launcher names stripped from the front of argv: the same gate run either way
END_OF_OPTIONS = "--"
INDEX_NAME = "index"
PASSED_RC = 0


def _git(cwd, *args, env=None):
    """git -C cwd args -> stdout (str) on exit 0, else None; a timeout, a missing git or a failed call is None."""
    r = try_run(cwd, *args, env=env)
    return r.stdout.strip() if r and r.returncode == 0 else None


def tree_hash(cwd) -> str | None:
    """Name of the repo state at cwd -> str, or None (not a repo, any git error, or an untracked file that is not ignored:
    a tracked-only scan passes over it, so its green would not hold once it is committed).
    The tracked files count, ignored ones included. A repo with nested repos gives a digest over its own tree and each
    nested state (same rules), so a change the root tree cannot see changes the name."""
    top = _git(cwd, "rev-parse", "--show-toplevel")
    if not top:
        return None
    nested = sorted(worktree_base.nested_repos(top))
    parts = [_own_tree(top, nested)]
    for rel in nested:
        sub = tree_hash(os.path.join(top, rel))
        parts.append(sub and f"{rel}:{sub}")
    if None in parts:
        return None
    return hashlib.sha256("\n".join(map(str, parts)).encode("utf-8")).hexdigest() if nested else parts[0]


def _paths(top, *args) -> list[str] | None:
    """`git ls-files -z ARGS` in TOP -> the paths, or None on a git error."""
    r = try_run(top, "ls-files", "-z", *args)
    return [p for p in r.stdout.split("\0") if p] if r and r.returncode == 0 else None


def _file_state(path) -> bytes:
    """The mode and content of the file or link at PATH; b"" when it is gone or a folder."""
    try:
        data = os.fsencode(os.readlink(path)) if os.path.islink(path) else Path(path).read_bytes()
        return str(os.lstat(path).st_mode).encode() + hashlib.sha256(data).digest()
    except OSError:
        return b""


def tree_state(cwd) -> str | None:
    """Digest of the files of the repo at cwd and of the repos nested in it, as they are on disk: equal before and after a run when it changed none.
    Untracked files count too, ignored ones do not. "" in no repo; None on a git error (nothing is known)."""
    top = _git(cwd, "rev-parse", "--show-toplevel")
    if not top:
        return ""
    digest = hashlib.sha256()
    for rel in ("", *sorted(worktree_base.nested_repos(top))):
        repo = os.path.join(top, rel)
        index, changed = _git(repo, "ls-files", "-s"), _paths(repo, "--modified", "--others", "--exclude-standard")
        if index is None or changed is None:
            return None
        digest.update(f"{rel}\0{index}\0".encode())
        for path in changed:
            digest.update(os.fsencode(path) + b"\0" + _file_state(os.path.join(repo, path)))
    return digest.hexdigest()


def _is_link_view(path) -> bool:
    """True for a symlink wt.py puts into a job worktree: a shared folder (worktree_base.LINK) or a view of another repo."""
    return os.path.islink(path) and (os.path.basename(path) in worktree_base.LINK or os.path.exists(os.path.join(path, ".git")))


def _is_aside(top, nested, path) -> bool:
    """True for an untracked PATH of TOP that is no work of TOP: a repo of NESTED, a linked worktree of TOP itself or a link view."""
    return path.rstrip("/") in nested or worktree_base.is_own_worktree(top, path) or _is_link_view(os.path.join(top, path))


def _own_tree(top, nested) -> str | None:
    """Tree sha of the files of the repo at TOP (NESTED repos and its own linked worktrees aside) -> str, or None (untracked file, git error)."""
    untracked = _paths(top, "--others", "--exclude-standard")
    ignored = _paths(top, "--cached", "--ignored", "--exclude-standard")
    if untracked is None or ignored is None or any(not _is_aside(top, nested, p) for p in untracked):
        return None
    tmp = tempfile.mkdtemp(prefix="gate-tree-")
    try:
        env = {**os.environ, "GIT_INDEX_FILE": os.path.join(tmp, INDEX_NAME)}
        if _git(top, "add", "-A", env=env) is None:
            return None
        tracked = [p for p in ignored if os.path.lexists(os.path.join(top, p))]  # `add -A` leaves them out of a new index
        if tracked and _git(top, "--literal-pathspecs", "add", "-f", "--", *tracked, env=env) is None:
            return None
        return _git(top, "write-tree", env=env) or None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def cmd_key(argv) -> list[str]:
    """argv of a gate command -> the list that identifies it: a leading cs-qrun/qrun.py and a leading `--` are dropped."""
    args = list(argv)
    if args and os.path.basename(args[0]) in QRUN_NAMES:
        args = args[1:]
    if args and args[0] == END_OF_OPTIONS:
        args = args[1:]
    return args


def env_key(env) -> str | None:
    """The project's test_env setting (a dict) -> a digest that keys a record, or None when it is empty: a run with no test_env keeps the records of before."""
    if not env:
        return None
    return hashlib.sha256(json.dumps(sorted(env.items())).encode("utf-8")).hexdigest()


def _log_path(cwd):
    """<git common dir>/gate-runs.jsonl (shared by every worktree of the repo) -> path, or None outside a repo."""
    common = _git(cwd, "rev-parse", "--git-common-dir")
    return os.path.join(cwd, common, RECORD_FILE) if common else None


def _head(cwd):
    return _git(cwd, "rev-parse", "HEAD")


def skip_note(cwd, rec) -> str:
    """Text of a skipped gate line for the green record REC: its tree, the record log path and the pass time (UTC, ISO)."""
    at = datetime.fromtimestamp(rec["ts"], UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    return f"identical passed tree {rec['tree']}, record {os.path.abspath(_log_path(cwd) or RECORD_FILE)} passed at {at}"


_TREE_NOW = object()  # record(tree=...) default: hash the tree at the call


def record(cwd, argv, rc, now=None, tree=_TREE_NOW, timing=(None, None), kind=None, env=None) -> None:
    """Append {run, cmd, tree, base, rc, ts, secs, level, kind} for this gate run; writes nothing when there is no tree or no log path.
    tree: the tree hash taken before the run (a test may write files during it); default: taken now.
    timing: (secs, level): measured wall seconds of the run and how it was executed (e.g. parallel, serial), each None when the caller does not say;
    kind: which gate the run belongs to (GATE_KIND_TASK, GATE_KIND_MERGE, ...; None when the caller does not say);
    env: the project's test_env setting the run had (see env_key)."""
    if tree is _TREE_NOW:
        tree = tree_hash(cwd)
    path = _log_path(cwd)
    if tree is None or path is None:
        return
    entry = {
        "run": uuid.uuid4().hex,
        "cmd": cmd_key(argv),
        "tree": tree,
        "base": _head(cwd),
        "rc": rc,
        "ts": time.time() if now is None else now,
        "secs": timing[0],
        "level": timing[1],
        "kind": kind,
        "env": env_key(env),
    }
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
    except OSError:
        return


def _entries(path):
    """Parsed lines of the record log (bad lines skipped); [] when the log does not exist."""
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def records(cwd) -> list[dict]:
    """Every record of the gate-run log of the repo at cwd, oldest first; [] when there is no log or no repo."""
    path = _log_path(cwd)
    return _entries(path) if path else []


def shell_argv(cmd) -> list[str]:
    """The argv under which a project gate command (a shell string) is recorded: `sh -c <cmd without its qrun prefix>`."""
    return ["sh", "-c", strip_qrun_prefix(cmd)]


def needs_shell(cmd) -> bool:
    """True when CMD reads differently with and without a shell (an unquoted operator, glob, expansion or assignment):
    a run without a shell must not record it, or reuse a record, as `shell_argv`."""
    bare = re.sub(SHELL_ESCAPE_RE + "|'[^']*'", " ", strip_qrun_prefix(cmd))
    if "$" in bare or "`" in bare:  # expanded inside double quotes too
        return True
    return re.search(SHELL_SYNTAX_RE, re.sub(SHELL_QUOTE_RE, " ", bare)) is not None


def record_argvs(cmd) -> list[list[str]]:
    """The argvs a green record of gate command CMD may carry: `shell_argv` (what final_check records), and the direct split
    when no shell changes the reading (a direct `cs-qrun -- <cmd>` run records that argv)."""
    argvs = [shell_argv(cmd)]
    if not needs_shell(cmd):
        with contextlib.suppress(ValueError):  # an unbalanced quote: no direct record exists
            argvs.append(shlex.split(strip_qrun_prefix(cmd)))
    return argvs


def passed_gates(cwd, cmds, env=None) -> dict[str, dict]:
    """The gate commands of CMDS (shell strings) with a green record on the current tree of CWD under test_env ENV -> {cmd: record}."""
    tree = tree_hash(cwd)
    if tree is None:
        return {}
    hits = {}
    for c in cmds:
        for argv in record_argvs(c):
            if rec := find_passed(cwd, argv, tree=tree, env=env):
                hits[c] = rec
                break
    return hits


def find_passed(cwd, argv, tree=None, base=None, env=None) -> dict | None:
    """The newest record for the same command on the same tree (and base, when given) under the same test_env (env, see env_key) -> dict when its rc
    is 0, else None: a later red takes an earlier green back."""
    try:
        tree = tree_hash(cwd) if tree is None else tree
        path = _log_path(cwd)
        if tree is None or path is None:
            return None
        key = cmd_key(argv)
        for rec in reversed(_entries(path)):
            if rec.get("cmd") == key and rec.get("tree") == tree and rec.get("env") == env_key(env) and (base is None or rec.get("base") == base):
                return rec if rec.get("rc") == PASSED_RC else None
    except (OSError, ValueError, TypeError):
        return None
    return None
