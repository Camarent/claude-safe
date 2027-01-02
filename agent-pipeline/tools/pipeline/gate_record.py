"""Gate-run record: which command passed on which working tree. `tree_hash` names the tracked tree, nested repos included,
through a temp index, so the real index is never touched; a tree with untracked files has no name. `record` appends one JSON line per gate run to
<git common dir>/gate-runs.jsonl; `find_passed` looks up a green run of the same command on the same tree, `passed_gates` those of gate commands.
What decides whether a green run still counts: docs/modules/gates.md.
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
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from . import worktree_base
from .configuration import (
    ENV_GATE_RUN,
    GATE_KEPT_MAX_AGE_S,
    GATE_KIND_TASK,
    GATE_RECORD_LINE_MAX,
    GATE_STEP_KINDS,
    QRUN_PREFIX,
    SHELL_ESCAPE_RE,
    SHELL_QUOTE_RE,
    SHELL_RUNNER_WORDS,
    SHELL_SYNTAX_RE,
)
from .gitx import try_run
from .util import append_jsonl, strip_qrun_prefix

RECORD_FILE = "gate-runs.jsonl"
QRUN_NAMES = ("cs-qrun", "qrun.py")  # launcher names stripped from the front of argv: the same gate run either way
QRUN_VALUE_OPTIONS = ("--log", "--max-lines")  # launcher options whose value is the next word
END_OF_OPTIONS = "--"
SCRIPT_OPTION = "-c"
SCRIPT_OPTION_RE = r"-[A-Za-z]*c"  # `-c`, alone or in a cluster (`-lc`, `-ec`)
SHELL_ONLY_ESCAPE_RE = r"\\[$`\n]"  # an escape shlex and a shell read differently inside double quotes
ENV_PREFIX_RE = r"""\s*(?:env\s+)?(?:\w+=(?:"[^"]*"|'[^']*'|[^\s"'])*\s+)+"""  # `X=1 cmd`, `env X=1 cmd`
INDEX_NAME = "index"
PASSED_RC = 0
GITLINK_MODE = "160000"  # the mode of a submodule in the output of `git ls-files -s`


def _git(cwd, *args, env=None):
    """git -C cwd args -> stdout (str) on exit 0, else None; a timeout, a missing git or a failed call is None."""
    r = try_run(cwd, *args, env=env)
    return r.stdout.strip() if r and r.returncode == 0 else None


def tree_hash(cwd) -> str | None:
    """Name of the repo state at cwd -> str, or None (not a repo, any git error, a submodule with changes, or an untracked file that is not
    ignored: a tracked-only scan passes over it, so its green would not hold once it is committed).
    The tracked files count, ignored ones included. A repo with nested repos gives a digest over its own tree and each
    nested state (same rules), so a change the root tree cannot see changes the name."""
    top = _git(cwd, "rev-parse", "--show-toplevel")
    if not top or not _submodules_clean(top):
        return None
    nested = sorted(worktree_base.nested_repos(top))
    parts = [_own_tree(top, nested)]
    for rel in nested:
        sub = tree_hash(os.path.join(top, rel))
        parts.append(sub and f"{rel}:{sub}")
    if None in parts:
        return None
    return hashlib.sha256("\n".join(map(str, parts)).encode("utf-8")).hexdigest() if nested else parts[0]


def _submodules_clean(top) -> bool:
    """True when each submodule that the index of TOP names, at any depth and in any folder, is at the commit of the index and has no changed or untracked
    file. Git is asked, not the folder walk of nested_repos, which passes over some folders. False too when git cannot say."""
    listed = _git(top, "ls-files", "-s", "-z")
    if listed is None:
        return False
    for entry in listed.split("\0"):
        if not entry.startswith(GITLINK_MODE):
            continue
        named, path = entry.split("\t", 1)
        sub = os.path.join(top, path)
        if not os.path.lexists(os.path.join(sub, ".git")):  # not checked out
            continue
        own = _git(sub, "rev-parse", "--show-toplevel")
        if not own or os.path.realpath(own) != os.path.realpath(sub) or _head(sub) != named.split()[1]:
            return False
        if _git(sub, "status", "--porcelain", "--ignore-submodules=none") != "" or not _submodules_clean(sub):
            return False
    return True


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


@dataclass(frozen=True, slots=True)
class Terms:
    """What a green record must share with the run it stands for, beside the command, the tree and the test_env setting."""

    path: str | None = None  # the PATH; None: any
    place: str | None = None  # a folder of the checkout it ran in; None: any checkout of the repo
    parts: tuple[str, ...] = ()  # the gate commands that the command contains: a later red of one takes its green back


ANY = Terms()


def _digest(text) -> str | None:
    """A digest of a folder name or a PATH: the log names no folder of the host. None for none."""
    return hashlib.sha256(os.fsencode(text)).hexdigest() if text else None


def _place(cwd) -> str | None:
    """The digest of the checkout that cwd is in."""
    top = _git(cwd, "rev-parse", "--show-toplevel")
    return _digest(top and os.path.realpath(top))


def is_clean(cwd) -> bool:
    """True when no tracked file of the repo at cwd, or of a repo nested in it, differs from its last commit; False too when git cannot say.
    Untracked files are the matter of tree_hash, which gives such a tree no name."""
    top = _git(cwd, "rev-parse", "--show-toplevel")
    if not top:
        return False
    asked = ("status", "--porcelain", "--untracked-files=no", "--ignore-submodules=none")
    return all(_git(os.path.join(top, rel), *asked) == "" for rel in ("", *worktree_base.nested_repos(top)))


def _prefix(cwd) -> str | None:
    """The folder of cwd below the top folder of its checkout: "" at the top, None outside a repo."""
    return _git(cwd, "rev-parse", "--show-prefix")


def _log_path(cwd):
    """<git common dir>/gate-runs.jsonl (shared by every worktree of the repo) -> path, or None outside a repo."""
    common = _git(cwd, "rev-parse", "--git-common-dir")
    return os.path.join(cwd, common, RECORD_FILE) if common else None


def _head(cwd):
    return _git(cwd, "rev-parse", "HEAD")


def passed_at(rec) -> str:
    """The time of the record REC (UTC, ISO)."""
    return datetime.fromtimestamp(rec["ts"], UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def skip_note(cwd, rec) -> str:
    """Text of a skipped gate line for the green record REC: its tree, the record log path and the pass time."""
    return f"identical passed tree {rec['tree']}, record {os.path.abspath(_log_path(cwd) or RECORD_FILE)} passed at {passed_at(rec)}"


_TREE_NOW = object()  # record(tree=...) default: hash the tree at the call


def record(cwd, argv, rc, now=None, tree=_TREE_NOW, timing=(None, None), kind=None, env=None) -> None:
    """Append {run, cmd, tree, base, rc, ts, secs, level, kind, step, env, path, place, prefix, moved} for this gate run; nothing when there is no tree or
    no log path.
    tree: the tree hash taken before the run; default: taken now. `moved` says that the files of a green run are not those of TREE any more at its end
    (an edit beside the run, a file the command left): its green proves nothing for TREE.
    timing: (secs, level): measured wall seconds of the run and how it was executed (e.g. parallel, serial), each None when the caller does not say;
    kind: which gate the run belongs to (GATE_KIND_TASK, GATE_KIND_MERGE, ...; None when the caller does not say);
    env: the project's test_env setting the run had (see env_key).
    Its PATH and `step`, the id of a gate run of the driver (gate_keep.step_env; none: it never stands for a gate), are those of this process."""
    log = _log_path(cwd)
    if tree is None or log is None:
        return
    after = tree_hash(cwd) if tree is _TREE_NOW or rc == PASSED_RC else tree
    if tree is _TREE_NOW:
        tree = after
    if tree is None:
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
        "step": os.environ.get(ENV_GATE_RUN) or None,
        "env": env_key(env),
        "path": _digest(os.environ.get("PATH")),
        "place": _place(cwd),
        "prefix": _prefix(cwd),
        "moved": after != tree,
    }
    with contextlib.suppress(OSError):
        append_jsonl(log, entry)  # it ends a cut-off last line first, so this record stays readable


def _row(line: bytes) -> dict | None:
    """-> the record in LINE of the log, None when it is no such record: too long, no UTF-8, no JSON object, or a command or tree that is no text."""
    if len(line) > GATE_RECORD_LINE_MAX:
        return None
    try:
        row = json.loads(line.decode("utf-8"))
        words = [*row["cmd"], row["tree"]]
        "".join(words).encode("utf-8")
    except (ValueError, TypeError, KeyError, RecursionError):
        return None
    return row if isinstance(row["cmd"], list) else None


def _entries(path) -> list[dict | None]:
    """The records in the log, None for a line that is no record: it may have been a red of any command. [] when the log does not exist."""
    try:
        with open(path, "rb") as f:
            return [_row(line) for line in f if line.strip()]
    except OSError:
        return []


def records(cwd) -> list[dict]:
    """Every record of the gate-run log of the repo at cwd, oldest first; [] when there is no log or no repo."""
    path = _log_path(cwd)
    return [row for row in _entries(path) if row is not None] if path else []


def shell_argv(cmd) -> list[str]:
    """The argv under which a project gate command (a shell string) is recorded: `sh -c <cmd without its qrun prefix>`."""
    return ["sh", "-c", strip_qrun_prefix(cmd)]


def needs_shell(cmd) -> bool:
    """True when CMD reads differently with and without a shell (an unquoted operator, glob, expansion or assignment):
    a run without a shell must not record it, or reuse a record, as `shell_argv`."""
    if re.search(SHELL_ONLY_ESCAPE_RE, cmd):
        return True
    bare = re.sub(SHELL_ESCAPE_RE + "|'[^']*'", " ", strip_qrun_prefix(cmd))
    if "$" in bare or "`" in bare:  # expanded inside double quotes too
        return True
    return re.search(SHELL_SYNTAX_RE, re.sub(SHELL_QUOTE_RE, " ", bare)) is not None


def _plain_words(script) -> list[str] | None:
    """The argv of the shell text SCRIPT when no shell changes its reading, else None (shell syntax, an unbalanced quote)."""
    if needs_shell(script):
        return None
    try:
        return shlex.split(strip_qrun_prefix(script))
    except ValueError:
        return None


def _is_shell(args) -> bool:
    return bool(args) and os.path.basename(args[0]) in SHELL_RUNNER_WORDS


def same_command_key(argv) -> list[str]:
    """argv -> the list equal for two argvs that are surely the same command, so a green of one holds for the other: the launcher is dropped
    and `sh -c X` is X where no shell changes the reading of X. A script that needs its shell keeps the shell's name."""
    args = cmd_key(argv)
    while _is_shell(args) and args[1:] == [SCRIPT_OPTION, args[-1]]:  # exactly `sh -c X`: no other option, no script argument
        script = args[-1].strip()
        words = _plain_words(script)
        if words is None:
            return [os.path.basename(args[0]), SCRIPT_OPTION, strip_qrun_prefix(script)]
        args = cmd_key(words)
    return args


def _past_launcher(args) -> list[str]:
    """ARGS after the qrun launcher in it (behind an interpreter or a wrapper too) and the launcher's own options; ARGS when it holds none."""
    at = next((i for i, a in enumerate(args) if os.path.basename(a) in QRUN_NAMES), None)
    if at is None:
        return args
    rest = args[at + 1 :]
    while rest and rest[0].startswith("-"):
        word = rest.pop(0)
        if word == END_OF_OPTIONS:
            break
        if word in QRUN_VALUE_OPTIONS:
            rest = rest[1:]
    return rest


def _past_env(args) -> list[str]:
    """ARGS without leading assignments (`env X=1 cmd`); an `env` with options stays."""
    rest = args[1:] if args and os.path.basename(args[0]) == "env" else args
    if rest and rest[0].startswith("-"):
        return args
    at = next((i for i, a in enumerate(rest) if not re.match(r"\w+=", a)), len(rest))
    return rest[at:]


def _shell_script(args) -> str | None:
    """The script of a shell call with any options (`bash -lc X`, `bash -o pipefail -c X`), or None when ARGS is no such call."""
    if not _is_shell(args):
        return None
    return next((args[i + 1] for i in range(1, len(args) - 1) if re.fullmatch(SCRIPT_OPTION_RE, args[i])), None)


def related_command_key(argv) -> list[str]:
    """argv -> a list equal for every form that may be the same command, so a red of one takes back a green of the other: beyond
    `same_command_key`, the shell and its options, the launcher's options, leading assignments and the spacing of a script do not count.
    Too wide a match costs a rerun, too narrow a one passes failing code; never use it to accept a green."""
    args = list(argv)
    while True:
        bare = _past_env(_past_launcher(args))
        script = _shell_script(bare)
        if script is not None:
            script = re.sub("^" + ENV_PREFIX_RE, "", script).strip()
            words = _plain_words(script)
            if words is None:
                return [" ".join(script.replace(QRUN_PREFIX, "").split())]
            bare = words
        if bare == args:
            return args
        args = bare


def _is_gate_pass(rec) -> bool:
    """True for a record that a gate step of the driver wrote from the top folder of the checkout. A run of a session, a check inside another command and a
    record without these fields are none: nothing says that they ran the whole check."""
    return rec.get("kind") in GATE_STEP_KINDS and bool(rec.get("step")) and rec.get("prefix") == ""


def _of_one_run(found) -> dict[str, dict]:
    """-> {cmd: its newest record} of the newest gate run that has a record for every command of FOUND ({cmd: [record], newest first}); {} when none has."""
    for first in next(iter(found.values()), []):
        hit = {c: rec for c, recs in found.items() for rec in reversed(recs) if rec["step"] == first["step"]}
        if len(hit) == len(found):
            return hit
    return {}


def passed_gates(cwd, cmds, env=None, terms=None, now=None) -> dict[str, dict]:
    """-> {cmd: record} when one earlier gate run passed all gate commands CMDS (shell strings) on the current tree of CWD under test_env ENV and the TERMS
    ({cmd: Terms}), else {}: all or nothing, because a check may read what another one of its run wrote. {} too in a checkout with uncommitted changes and
    below its top folder."""
    tree, log = tree_hash(cwd), _log_path(cwd)
    if tree is None or log is None or _prefix(cwd) != "" or not is_clean(cwd):
        return {}
    at = time.time() if now is None else now
    try:
        rows = _rows_of(log, tree, env)
        found = {c: [r for r in _greens(rows, shell_argv(c), (terms or {}).get(c, ANY), at) if _is_gate_pass(r)] for c in cmds}
    except (OSError, ValueError, TypeError, KeyError):
        return {}
    return _of_one_run(found)


def task_gate_rcs(cwd, cmds, env=None) -> dict[str, int]:
    """-> {cmd: exit code} of the newest task gate run (GATE_KIND_TASK) on the current tree of CWD under test_env ENV, for the gate commands of CMDS that
    have one."""
    tree, log = tree_hash(cwd), _log_path(cwd)
    if tree is None or log is None:
        return {}
    newest: dict[tuple[str, ...], int] = {}
    for rec in _rows_of(log, tree, env):  # oldest first: the last one stays
        if rec is None:
            newest.clear()
        elif rec.get("kind") == GATE_KIND_TASK and _is_gate_pass(rec) and isinstance(rec.get("rc"), int):
            newest[tuple(same_command_key(rec["cmd"]))] = rec["rc"]
    return {c: newest[key] for c in cmds if (key := tuple(same_command_key(shell_argv(c)))) in newest}


def _wanted(terms) -> dict[str, str | None]:
    """-> the record fields that TERMS ask for; None for a checkout that git cannot name, which no record matches."""
    want = {"path": _digest(terms.path)} if terms.path is not None else {}
    return want | ({"place": _place(terms.place)} if terms.place is not None else {})


def _holds(rec, now, want) -> bool:
    """True when the green record REC still counts at the time NOW: it is no older than GATE_KEPT_MAX_AGE_S and not from the future, the files stayed
    the same while it ran, and it has the fields WANT (_wanted)."""
    fits = all(v is not None and rec.get(k) == v for k, v in want.items())
    return fits and 0 <= now - rec["ts"] <= GATE_KEPT_MAX_AGE_S and not rec.get("moved")


def _rows_of(log, tree, env) -> list[dict | None]:
    """-> the records of TREE under test_env ENV, oldest first, and None for each line that is no record."""
    env_now = env_key(env)
    return [r for r in _entries(log) if r is None or (r.get("tree") == tree and r.get("env") == env_now)]


def _greens(rows, argv, terms, now) -> Iterator[dict]:
    """The records of ROWS (oldest first) that are a pass of ARGV and still count (_holds), the newest first, back to a red of it or of a part of it, or to
    a line that is no record (None): that line may have been such a red."""
    same, want = same_command_key(argv), _wanted(terms)
    related = [related_command_key(a) for a in (argv, *map(shell_argv, terms.parts))]
    for rec in reversed(rows):
        if rec is None:
            return
        if rec.get("rc") != PASSED_RC:
            if related_command_key(rec["cmd"]) in related:
                return
        elif same_command_key(rec["cmd"]) == same and _holds(rec, now, want):
            yield rec


def find_passed(cwd, argv, tree=None, base=None, env=None, terms=ANY, now=None) -> dict | None:
    """The newest green record that still counts (_greens) of the same command (same_command_key) on the same tree (and base, when given) under the same
    test_env (env, see env_key) and TERMS -> dict, or None. Any run of the command counts, one of a session too: a gate asks passed_gates."""
    try:
        tree = tree_hash(cwd) if tree is None else tree
        log = _log_path(cwd)
        if tree is None or log is None:
            return None
        rows = [r for r in _rows_of(log, tree, env) if r is None or base is None or r.get("base") == base]
        return next(_greens(rows, argv, terms, time.time() if now is None else now), None)
    except (OSError, ValueError, TypeError, KeyError):
        return None
