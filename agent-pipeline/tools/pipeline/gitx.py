"""One git runner for the pipeline: `run` -> CompletedProcess, `out` raises on failure, `try_out` -> None on failure.
Every call carries the safe.directory setting (repos may be owned by another uid) and a timeout."""

import contextlib
import fcntl
import json
import os
import re
import subprocess
import time

from .configuration import (
    ENV_IN_PTEST,
    GIT_LOCK_RETRY_MAX,
    GIT_LOCK_RETRY_S,
    GIT_LONG_TIMEOUT_S,
    GIT_QUICK_TIMEOUT_S,
    GIT_REFLOG_ENV,
    GIT_REFLOG_PIPELINE,
    GIT_SAFE_DIR_ARGS,
    GIT_TIMEOUT_S,
)
from .configuration.sandbox import (
    GITLINK_MODE,
    PLAIN_REPO_KEYS_RE,
    REFUSE_SUBMODULES_ARGS,
    RUNNING_MARK,
    SESSION_GIT_ARGS,
    SESSION_MARK,
)
from .configuration.tuning import GIT_HEAD_MOVE_CMDS, GIT_LOCK_MARKERS, GIT_LOCK_RETRY_CMDS


def _marked(git_folder) -> list[str] | None:
    """-> the folders sandboxed sessions named in their marks in GIT_FOLDER, None when it has no mark. It is a real git folder, which no session can write."""
    found = None
    try:
        for name in os.listdir(git_folder):
            if name.startswith(SESSION_MARK):
                with open(os.path.join(git_folder, name), encoding="utf-8") as f:
                    found = [*(found or []), *f.read().splitlines()]
    except OSError:  # no git folder, or a mark that just went
        return found
    return found


def session_worked(folder) -> bool:
    """-> whether a sandboxed session worked in the checkout FOLDER: a second provider made at least a part of its changes."""
    own = _git_folder(folder)
    return bool(own) and _marked(own) is not None


def _running_marks(git_folder) -> list[tuple[bool, list]]:
    """-> (whether its session still runs, the entries it keeps) of each running mark in GIT_FOLDER. The driver of a session holds a lock on its mark,
    and the system drops that lock with the process: a mark nobody holds is left from a driver that was killed."""
    found: list[tuple[bool, list]] = []
    with contextlib.suppress(OSError):  # no git folder
        for name in os.listdir(git_folder):
            if name.startswith(RUNNING_MARK):
                with contextlib.suppress(OSError, ValueError), open(os.path.join(git_folder, name), encoding="utf-8") as f:  # a mark that just went
                    kept = json.load(f)
                    try:
                        fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    except BlockingIOError:
                        found.append((True, kept))
                    else:
                        found.append((False, kept))
    return found


def _git_folder(folder) -> str:
    """-> the git folder of the checkout FOLDER, "" when it is none."""
    dot = os.path.join(folder, ".git")
    if os.path.isdir(dot):
        return dot
    try:
        with open(dot, encoding="utf-8", errors="replace") as f:
            return os.path.join(folder, f.read().removeprefix("gitdir:").strip())
    except OSError:
        return ""


def _session_args(repo) -> tuple[str, ...]:
    """-> the git options for the folder REPO when a sandboxed session worked in its checkout or works in one around it, else none."""
    checkout, marked, running = "", False, False
    hooks: tuple[str, ...] = ()
    folder = os.path.abspath(repo)
    while True:
        own = _git_folder(folder)
        writable = _marked(own) if own else None
        if own and not checkout:
            checkout, hooks = folder, _hooks_args(folder, own, writable) if writable else ()
        marked, running = marked or writable is not None, running or (bool(own) and bool(_running_marks(own)))
        if folder == (folder := os.path.dirname(folder)):
            break
    if not marked and not running:
        return ()
    return (*SESSION_GIT_ARGS, *hooks, *(REFUSE_SUBMODULES_ARGS if running and _has_planted_submodule(checkout) else ()))


def submodules(checkout) -> list[str]:
    """-> the folders of the submodules in the index of the checkout folder CHECKOUT. Raises subprocess.SubprocessError when git cannot list them."""
    argv = ["git", *GIT_SAFE_DIR_ARGS, *SESSION_GIT_ARGS, "-C", checkout, "ls-files", "-s", "-z"]
    listed = subprocess.run(argv, capture_output=True, timeout=GIT_TIMEOUT_S, check=True).stdout
    return [os.path.join(checkout, os.fsdecode(entry.partition(b"\t")[2])) for entry in listed.split(b"\0") if entry.startswith(GITLINK_MODE)]


def _has_planted_submodule(checkout) -> bool:
    """-> whether a session planted a `.git` in a submodule folder of the checkout folder CHECKOUT, or that cannot be told. The sandbox keeps a session from
    that (sandbox_git.submodule_places); this holds also when it did not."""
    try:
        return any(is_planted(dot) for folder in submodules(checkout) if os.path.lexists(dot := os.path.join(folder, ".git")))
    except subprocess.SubprocessError:
        return True


def _hooks_args(folder, own, writable) -> tuple[str, ...]:
    """-> the options that keep the project's hooks on in the linked worktree FOLDER with the git folder OWN, but not from a folder a session could write:
    when core.hooksPath leads into one of WRITABLE, git uses the default hooks folder. Any other hooksPath stays: the settings and that folder were
    read-only for the session."""
    r = subprocess.run(
        ["git", *GIT_SAFE_DIR_ARGS, "-C", folder, "config", "--type=path", "--get", "core.hooksPath"],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=GIT_QUICK_TIMEOUT_S,
        check=False,
    )
    path = os.path.realpath(os.path.join(folder, r.stdout.rstrip("\n")))
    planted = r.returncode == 0 and any(os.path.commonpath((path, real)) == real for real in map(os.path.realpath, writable))
    return ("-c", f"core.hooksPath={os.path.join(os.path.dirname(os.path.dirname(own)), 'hooks')}") if planted else ()


def _nearest_dot(folder) -> str:
    """-> the `.git` entry that git finds from FOLDER upward, "" when there is none."""
    while True:
        dot = os.path.join(folder, ".git")
        if os.path.lexists(dot):
            return dot
        if folder == (folder := os.path.dirname(folder)):
            return ""


def _inside(path, folder) -> bool:
    """-> whether PATH is FOLDER or lies below it, both resolved; an empty PATH or FOLDER is nowhere."""
    if not path or not folder:
        return False
    real = os.path.realpath(folder)
    return os.path.commonpath((os.path.realpath(path), real)) == real


def _common_folder(own) -> str:
    """-> the real common git folder of the git folder OWN: a linked worktree's `commondir` names it, a main checkout's git folder is its own."""
    try:
        with open(os.path.join(own, "commondir"), encoding="utf-8", errors="replace") as f:
            return os.path.realpath(os.path.join(own, f.read().strip()))
    except OSError:
        return os.path.realpath(own)


def entry_identity(path) -> list[int] | None:
    """-> what tells the file or folder at PATH from another one put in its place later: its device and inode; None when there is none."""
    try:
        info = os.lstat(path)
    except OSError:
        return None
    return [info.st_dev, info.st_ino]


def _keeps(kept, dot) -> bool:
    """-> whether the entries KEPT of a running mark hold the `.git` entry DOT: the same entry, not one put in its place, or a folder around it that is
    read-only for the session (an entry with no identity)."""
    return any(_inside(dot, path) if identity is None else path == dot and identity == entry_identity(dot) for path, identity in kept)


def _plain_repo(own) -> bool:
    """-> whether the git folder OWN is one `git init` or `git clone` makes: no hook in it, and no setting that could name a program or lead to another
    folder."""
    if not own:
        return False
    try:
        hooks = os.listdir(os.path.join(own, "hooks")) if os.path.lexists(os.path.join(own, "hooks")) else []
    except OSError:
        return False
    if os.path.lexists(os.path.join(own, "commondir")) or any(not name.endswith(".sample") for name in hooks):
        return False
    listed = subprocess.run(
        ["git", "config", "--file", os.path.join(own, "config"), "--name-only", "-z", "--list"],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=GIT_QUICK_TIMEOUT_S,
        check=False,
    )
    return listed.returncode == 0 and all(re.fullmatch(PLAIN_REPO_KEYS_RE, key, re.S) for key in listed.stdout.split("\0") if key)


def _planted_nested(repo) -> str:
    """-> the enclosing checkout when REPO is below a nested `.git` that a sandboxed session planted, else "".
    It is planted when the running mark of any session in an enclosing checkout does not keep it and its git folder is not inside that checkout's common
    git folder (a linked worktree added by git is). A mark that keeps it does not vouch for the others. The session of a killed driver was never cleared,
    so its mark still counts, but only against a git folder that could run a program: a plain one is a repo somebody made later."""
    dot = _nearest_dot(os.path.abspath(repo))
    if not dot:
        return ""
    checkout = os.path.dirname(dot)
    nested_own = _git_folder(checkout)
    ancestor = os.path.dirname(checkout)
    while ancestor != checkout:
        own = _git_folder(ancestor)
        missing = [runs for runs, kept in (_running_marks(own) if own else []) if not _keeps(kept, dot)]
        if missing and not _inside(nested_own, _common_folder(own)) and (any(missing) or not _plain_repo(nested_own)):
            return ancestor
        checkout, ancestor = ancestor, os.path.dirname(ancestor)
    return ""


def is_planted(dot) -> bool:
    """-> whether the `.git` entry DOT is one a sandboxed session planted (see _planted_nested)."""
    return bool(_planted_nested(os.path.dirname(dot)))


def _argv(repo, args) -> list[str]:
    """-> the argv of the git call ARGS on REPO: any owner is fine, and after a sandboxed session no program the session could plant runs.
    Below a nested `.git` a session planted, the call runs on the enclosing checkout: --git-dir and --work-tree point at it, so the planted folder,
    its config, hooks and marks are read by no call."""
    enclosing = _planted_nested(repo)
    where = (f"--git-dir={_git_folder(enclosing)}", f"--work-tree={enclosing}") if enclosing else ()
    return ["git", *GIT_SAFE_DIR_ARGS, *where, *_session_args(enclosing or repo), "-C", repo, *args]


def _reflog_env(args, env):
    """-> ENV for a git call.

    A head-moving call (GIT_HEAD_MOVE_CMDS) gets the pipeline reflog action unless one is already set.
    Any other call, and any call inside a ptest run (ENV_IN_PTEST), keeps ENV (None: inherit).
    """
    base = os.environ if env is None else env
    if GIT_HEAD_MOVE_CMDS.isdisjoint(args) or ENV_IN_PTEST in base:
        return env
    return {GIT_REFLOG_ENV: GIT_REFLOG_PIPELINE, **base}


def run(repo, *args, timeout=GIT_TIMEOUT_S, stdin_text=None, env=None) -> subprocess.CompletedProcess:
    """git -C repo args -> CompletedProcess (STDIN_TEXT goes to stdin, ENV replaces the environment when given; text, never raises on a non-zero exit; a timeout raises subprocess.TimeoutExpired)."""
    return subprocess.run(
        _argv(repo, args),
        capture_output=True,
        text=True,
        errors="replace",
        timeout=timeout,
        check=False,
        input=stdin_text,
        env=_reflog_env(args, env),
    )


def run_stream(repo, *args, timeout=GIT_TIMEOUT_S) -> subprocess.CompletedProcess:
    """`run` with stdout left on the terminal (a commit's hook output shows as it runs).
    stderr is captured, so the caller can read a lock failure and print it."""
    return subprocess.run(_argv(repo, args), stderr=subprocess.PIPE, text=True, errors="replace", timeout=timeout, check=False, env=_reflog_env(args, None))


def run_files(repo, *args, given=None, stdin=None, stdout=None, env=None) -> subprocess.CompletedProcess:
    """`run` in bytes for a large input or output: from the bytes GIVEN or the open file STDIN to the open file STDOUT."""
    source = {"input": given} if given is not None else {"stdin": stdin}
    return subprocess.run(_argv(repo, args), stdout=stdout, stderr=subprocess.PIPE, timeout=GIT_LONG_TIMEOUT_S, check=False, env=env, **source)


def _lock_retried(args) -> bool:
    """True when the git call is one of GIT_LOCK_RETRY_CMDS (a commit, a worktree add)."""
    return any(tuple(args[: len(cmd)]) == cmd for cmd in GIT_LOCK_RETRY_CMDS)


def is_lock_failure(r) -> bool:
    """True when git failed because a lock file is held: the text names `index.lock` or an `Unable to create` message."""
    text = f"{r.stdout or ''}{r.stderr or ''}"
    return r.returncode != 0 and any(marker in text for marker in GIT_LOCK_MARKERS)


def run_locked(repo, *args, timeout=GIT_TIMEOUT_S, env=None, runner=None, sleep=None) -> subprocess.CompletedProcess:
    """`run` for a call that may meet a lock file: a commit or worktree add that fails on a lock is tried again,
    up to GIT_LOCK_RETRY_MAX times, GIT_LOCK_RETRY_S apart. After the last try the last result is returned unchanged;
    no other call is retried, and no lock file is ever deleted. RUNNER (default `run`) and SLEEP (default `time.sleep`)
    are injected by tests."""
    call = runner or run
    pause = sleep or time.sleep
    kw = {} if env is None else {"env": env}  # env only when given: fakes of `run` take none
    r = call(repo, *args, timeout=timeout, **kw)
    for _ in range(GIT_LOCK_RETRY_MAX if _lock_retried(args) else 0):
        if not is_lock_failure(r):
            break
        pause(GIT_LOCK_RETRY_S)
        r = call(repo, *args, timeout=timeout, **kw)
    return r


def raw_out(repo, *args, timeout=GIT_TIMEOUT_S) -> bytes:
    """stdout of a git call as BYTES (a diff must keep CRLF and non-UTF-8 text as they are; `run` decodes). Raises subprocess.CalledProcessError on a non-zero exit, subprocess.TimeoutExpired on a timeout."""
    return subprocess.run(_argv(repo, args), capture_output=True, timeout=timeout, check=True).stdout


def out(repo, *args, timeout=GIT_TIMEOUT_S, check=True) -> str:
    """stdout (trailing newline stripped) of a git call; RuntimeError with git's own message when it times out or (check) fails."""
    try:
        r = run_locked(repo, *args, timeout=timeout)
    except subprocess.TimeoutExpired as e:  # a merge killed mid-way may leave a nested repo half-merged: say so, do not trace back
        raise RuntimeError(f"git {' '.join(args)} in {repo} timed out after {e.timeout:.0f} s; check the repo for a half-done merge before retrying") from e
    if check and r.returncode:
        msg = "\n".join(x.strip() for x in (r.stdout, r.stderr) if x.strip())  # a pre-commit hook (gitleaks) writes to stdout; git's own error comes last
        raise RuntimeError(f"git {' '.join(args)} in {repo}: {msg[-500:]}")
    return r.stdout.rstrip("\n")  # keep leading spaces: ` M path` from `status --porcelain` is a column layout


def try_out(repo, *args, timeout=GIT_TIMEOUT_S) -> str | None:
    """stdout of a git call, None when it fails (callers decide what a failure means)."""
    r = run_locked(repo, *args, timeout=timeout)
    return r.stdout if r.returncode == 0 else None


def try_run(repo, *args, timeout=GIT_TIMEOUT_S, env=None) -> subprocess.CompletedProcess | None:
    """`run`, but None when git cannot start or times out (no exception)."""
    try:
        return run_locked(repo, *args, timeout=timeout, env=env)
    except (OSError, subprocess.SubprocessError):
        return None


def try_text(repo, *args, timeout=GIT_TIMEOUT_S) -> str:
    """stdout of a git call that exited 0, else "" (also on a timeout or when git cannot run)."""
    r = try_run(repo, *args, timeout=timeout)
    return r.stdout if r and r.returncode == 0 else ""


def _status_paths(text) -> set[str]:
    """The paths of a `git status --porcelain` text."""
    return {ln[3:] for ln in text.splitlines() if ln.strip()}


def mode_only(repo) -> set[str]:
    """-> the paths of REPO whose only change is the file mode: listed by `git status` but not by `git status` with core.fileMode off. set() when git cannot run."""
    full = try_run(repo, "status", "--porcelain")
    by_content = try_run(repo, "-c", "core.fileMode=false", "status", "--porcelain")
    if not full or not by_content or full.returncode or by_content.returncode:
        return set()
    return _status_paths(full.stdout) - _status_paths(by_content.stdout)


def ignored(repo, paths) -> list[str]:
    """-> the PATHS git ignores in REPO (`git check-ignore`, one call per path). Tracked files and paths outside REPO are not reported: a path git rejects hides no other path."""
    hits = []
    for p in paths:
        r = try_run(repo, "check-ignore", "-q", "--", p)
        # exit 0: ignored; exit 1: not ignored; anything else (outside REPO, no work tree, no git): not reported
        if r and r.returncode == 0:
            hits.append(p)
    return hits


_C_ESCAPES = {"t": "\t", "n": "\n"}
_ESCAPE_RE = re.compile(r"\\([0-7]{3}|.)", re.S)
_OCTAL_BASE = 8
_OCTAL_DIGITS = 3


def unquote_path(quoted) -> str:
    """git's C-quoted path (with the double quotes) -> the real path; octal escapes are UTF-8 bytes."""
    body = quoted[1:-1] if quoted.startswith('"') and quoted.endswith('"') else quoted
    raw = bytearray()
    pos = 0
    for m in _ESCAPE_RE.finditer(body):
        raw += body[pos : m.start()].encode()
        esc = m[1]
        raw += int(esc, _OCTAL_BASE).to_bytes(1, "big") if len(esc) == _OCTAL_DIGITS else _C_ESCAPES.get(esc, esc).encode()
        pos = m.end()
    raw += body[pos:].encode()
    return raw.decode(errors="replace")


def _diff_path(raw):
    """-> repo path of the `+++ ` side of a diff header ("" for /dev/null); handles git's quoted form and the trailing tab of names with spaces."""
    raw = raw.rstrip("\t")
    if raw.startswith('"') and raw.endswith('"'):
        raw = unquote_path(raw)
    return raw[2:] if raw.startswith("b/") else ""


def added_lines(diff_text) -> dict[str, list[tuple[int, str]]]:
    """-> {file: [(line number, text without the "+")]} for the added lines of a `git diff -U0` text. Every file with a `+++ b/` header is a key (deletions only -> []); deleted files are left out."""
    out: dict = {}
    cur, line = "", 0
    for ln in diff_text.splitlines():
        if ln.startswith("+++ "):
            cur = _diff_path(ln[4:])
            if cur:
                out.setdefault(cur, [])
        elif m := re.match(r"@@ -\S+ \+(\d+)", ln):
            line = int(m[1]) - 1
        elif ln.startswith("+") and cur:
            line += 1
            out[cur].append((line, ln[1:]))
    return out
