"""One git runner for the pipeline: `run` -> CompletedProcess, `out` raises on failure, `try_out` -> None on failure.
Every call carries the safe.directory setting (repos may be owned by another uid) and a timeout."""

import os
import re
import subprocess
import time

from .configuration import (
    ENV_IN_PTEST,
    GIT_HEAD_MOVE_CMDS,
    GIT_LOCK_MARKERS,
    GIT_LOCK_RETRY_CMDS,
    GIT_LOCK_RETRY_MAX,
    GIT_LOCK_RETRY_S,
    GIT_LONG_TIMEOUT_S,
    GIT_QUICK_TIMEOUT_S,
    GIT_REFLOG_ENV,
    GIT_REFLOG_PIPELINE,
    GIT_SAFE_DIR_ARGS,
    GIT_TIMEOUT_S,
)
from .configuration.vibe_sandbox import SANDBOX_MAIN_READ_ONLY, SESSION_GIT_ARGS, SESSION_MARK


def _marked(git_folder) -> list[str] | None:
    """-> the folders the sandboxed sessions of the checkout with GIT_FOLDER could write, None when none worked there. The mark is in the real git
    folder, which no session can write."""
    try:
        with open(os.path.join(git_folder, SESSION_MARK), encoding="utf-8") as f:
            return f.read().splitlines()
    except OSError:
        return None


def _session_args(repo) -> tuple[str, ...]:
    """-> the git options for the checkout that holds the folder REPO when a sandboxed session worked there or in its main checkout, else none."""
    folder = os.path.abspath(repo)
    while not os.path.lexists(dot := os.path.join(folder, ".git")):
        if folder == (folder := os.path.dirname(folder)):
            return ()
    own = common = dot
    if not os.path.isdir(dot):
        try:
            with open(dot, encoding="utf-8", errors="replace") as f:
                own = os.path.join(folder, f.read().removeprefix("gitdir:").strip())
        except OSError:
            return ()
        common = os.path.dirname(os.path.dirname(own))
    here, main = _marked(own), _marked(common)
    if here is None and main is None:
        return ()
    shut = [os.path.join(top, name) for top in main or () for name in SANDBOX_MAIN_READ_ONLY]
    return (*SESSION_GIT_ARGS, *_hooks_args(folder, common, (here or [] if own != common else [], main or [], [*shut, common])))


def _under(path, folders) -> bool:
    return any(os.path.commonpath((path, real)) == real for real in map(os.path.realpath, folders))


def _hooks_args(folder, common, reach) -> tuple[str, ...]:
    """-> the options that keep the project's hooks on, but not from a folder a session could write: when core.hooksPath leads into one, git uses the
    default hooks folder in COMMON. Any other hooksPath stays: the settings and that folder were read-only for the session.
    REACH: the folders sessions of this worktree could write, those of sessions in the main checkout, and what was read-only in the latter."""
    here, main, shut = reach
    r = subprocess.run(
        ["git", *GIT_SAFE_DIR_ARGS, "-C", folder, "config", "--type=path", "--get", "core.hooksPath"],
        capture_output=True,
        text=True,
        errors="replace",
        timeout=GIT_QUICK_TIMEOUT_S,
        check=False,
    )
    if r.returncode:
        return ()
    path = os.path.realpath(os.path.join(folder, r.stdout.rstrip("\n")))
    planted = _under(path, here) or (_under(path, main) and not _under(path, shut))
    return ("-c", f"core.hooksPath={os.path.join(common, 'hooks')}") if planted else ()


def _safe_args(repo) -> tuple[str, ...]:
    """-> the options in front of every git call on REPO: any owner is fine, and after a sandboxed session no program the session could plant runs."""
    return (*GIT_SAFE_DIR_ARGS, *_session_args(repo))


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
        ["git", *_safe_args(repo), "-C", repo, *args],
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
    return subprocess.run(
        ["git", *_safe_args(repo), "-C", repo, *args],
        stderr=subprocess.PIPE,
        text=True,
        errors="replace",
        timeout=timeout,
        check=False,
        env=_reflog_env(args, None),
    )


def run_files(repo, *args, given=None, stdin=None, stdout=None, env=None) -> subprocess.CompletedProcess:
    """`run` in bytes for a large input or output: from the bytes GIVEN or the open file STDIN to the open file STDOUT."""
    source = {"input": given} if given is not None else {"stdin": stdin}
    return subprocess.run(
        ["git", *_safe_args(repo), "-C", repo, *args], stdout=stdout, stderr=subprocess.PIPE, timeout=GIT_LONG_TIMEOUT_S, check=False, env=env, **source
    )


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
    return subprocess.run(["git", *_safe_args(repo), "-C", repo, *args], capture_output=True, timeout=timeout, check=True).stdout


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
