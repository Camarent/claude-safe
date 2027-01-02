"""Gate-run record: which command passed on which files (gate_tree.py names them). `record` appends one JSON line per command run to
<git common dir>/gate-runs.jsonl, `record_finished` one when a whole gate run ended green. `find_passed` looks up a green run of one command on the same
tree, `passed_run` a finished gate run: only that one stands for a gate.
What decides whether a green run still counts: docs/modules/gates.md.
Nothing here raises on a git or file error: a failure means "no record" (None)."""

import contextlib
import hashlib
import json
import os
import re
import shlex
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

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
from .gate_tree import git_text, head, is_clean
from .gate_tree import tree_hash as tree_hash  # the names that callers of the record use
from .gate_tree import tree_state as tree_state
from .util import append_jsonl, strip_qrun_prefix

RECORD_FILE = "gate-runs.jsonl"
QRUN_NAMES = ("cs-qrun", "qrun.py")  # launcher names stripped from the front of argv: the same gate run either way
QRUN_VALUE_OPTIONS = ("--log", "--max-lines")  # launcher options whose value is the next word
END_OF_OPTIONS = "--"
SCRIPT_OPTION = "-c"
SCRIPT_OPTION_RE = r"-[A-Za-z]*c"  # `-c`, alone or in a cluster (`-lc`, `-ec`)
SHELL_ONLY_ESCAPE_RE = r"\\[$`\n]"  # an escape shlex and a shell read differently inside double quotes
ENV_PREFIX_RE = r"""\s*(?:env\s+)?(?:\w+=(?:"[^"]*"|'[^']*'|[^\s"'])*\s+)+"""  # `X=1 cmd`, `env X=1 cmd`
PASSED_RC = 0
UNITS = "units"  # the field that only the record of a finished gate run has: its commands, one list per step of it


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
    """What a finished gate run must share with the run it stands for, beside the commands, the tree and the test_env setting."""

    path: str | None = None  # the PATH; None: any
    place: str | None = None  # a folder of the checkout it ran in; None: any checkout of the repo
    parts: tuple[str, ...] = ()  # the gate commands that its commands contain: a later red of one takes the run back


ANY = Terms()


def _digest(text) -> str | None:
    """A digest of a folder name or a PATH: the log names no folder of the host. None for none."""
    return hashlib.sha256(os.fsencode(text)).hexdigest() if text else None


def _place(cwd) -> str | None:
    """The digest of the checkout that cwd is in."""
    top = git_text(cwd, "rev-parse", "--show-toplevel")
    return _digest(top and os.path.realpath(top))


def _prefix(cwd) -> str | None:
    """The folder of cwd below the top folder of its checkout: "" at the top, None outside a repo."""
    return git_text(cwd, "rev-parse", "--show-prefix")


def _log_path(cwd):
    """<git common dir>/gate-runs.jsonl (shared by every worktree of the repo) -> path, or None outside a repo."""
    common = git_text(cwd, "rev-parse", "--git-common-dir")
    return os.path.join(cwd, common, RECORD_FILE) if common else None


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
    Its PATH and `step`, the id of a gate run of the driver (gate_keep.begin), are those of this process."""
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
        "base": head(cwd),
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
    """-> the record in LINE of the log, None when it is no such record: too long, no UTF-8, no JSON object, a command or tree that is no text, or no time."""
    if len(line) > GATE_RECORD_LINE_MAX:
        return None
    try:
        row = json.loads(line.decode("utf-8"))
        words = [*row["cmd"], row["tree"]]
        "".join(words).encode("utf-8")
    except (ValueError, TypeError, KeyError, RecursionError):
        return None
    return row if isinstance(row["cmd"], list) and isinstance(row.get("ts"), int | float) else None


def _entries(path) -> list[dict | None]:
    """The records in the log, None for a line that is no record: it may have been a red of any command. [] when the log does not exist."""
    try:
        with open(path, "rb") as f:
            return [_row(line) for line in f if line.strip()]
    except OSError:
        return []


def log_length(cwd) -> int:
    """-> how many lines the gate-run log of the repo at cwd has now: the position of the next one."""
    path = _log_path(cwd)
    return len(_entries(path)) if path else 0


def records(cwd) -> list[dict]:
    """Every command record of the gate-run log of the repo at cwd, oldest first; [] when there is no log or no repo."""
    path = _log_path(cwd)
    return [row for row in _entries(path) if row is not None and UNITS not in row] if path else []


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


def _by_gate_step(rec) -> bool:
    """True for a record that a gate step of the driver wrote from the top folder of the checkout."""
    return rec.get("kind") in GATE_STEP_KINDS and bool(rec.get("step")) and rec.get("prefix") == ""


@dataclass(frozen=True, slots=True)
class Started:
    """A gate run of the driver at its start: what its finished record needs to know."""

    cwd: str
    units: list[list[str]]  # the gate commands in their order; those of one list run together
    step: str  # its id
    kind: str
    tree: str | None  # the name of the files (tree_hash)
    at: int  # the position in the log (log_length)
    test_env: dict  # the project setting
    path: str | None  # the PATH of its commands


def _plain_units(units) -> list[list[str]]:
    """UNITS as the log holds them and as they are compared: no launcher, no order inside a unit."""
    return [sorted(strip_qrun_prefix(c) for c in unit) for unit in units]


def _seconds_in_order(run: Started) -> dict[str, float | None] | None:
    """-> {command: seconds of its last run} when by the log of RUN the last run of every command was green on its files and came after the last runs of all
    units before it; else None. A killed or cut-off rerun leaves a run out of order, whatever its caller says."""
    env_now = env_key(run.test_env)
    last = {tuple(same_command_key(r["cmd"])): (i, r) for i, r in enumerate(records(run.cwd)) if r.get("step") == run.step}
    secs: dict[str, float | None] = {}
    before = -1
    for unit in _plain_units(run.units):
        seen = [last.get(tuple(same_command_key(shell_argv(c)))) for c in unit]
        for c, found in zip(unit, seen, strict=True):
            if found is None or found[0] <= before:
                return None
            rec = found[1]
            if rec.get("rc") != PASSED_RC or rec.get("moved") or rec["tree"] != run.tree or rec.get("env") != env_now or not _by_gate_step(rec):
                return None
            secs[c] = rec.get("secs")
        before = max(found[0] for found in seen if found)
    return secs


def record_finished(run: Started, now=None) -> bool:
    """Write the one record that stands for a gate: RUN ended green, each of its commands on the files of its start and in order (_seconds_in_order). The
    caller knows that every exit code was 0. -> False when nothing was written: the log does not bear it out, or the files are others now."""
    log = _log_path(run.cwd)
    if log is None or run.tree is None or not run.units:
        return False
    secs = _seconds_in_order(run)
    if secs is None or tree_hash(run.cwd) != run.tree:
        return False
    entry = {
        "run": uuid.uuid4().hex,
        "cmd": [],  # an older reader takes it for the run of no command
        "tree": run.tree,
        "base": head(run.cwd),
        "rc": PASSED_RC,
        "after": run.at,
        "ts": time.time() if now is None else now,
        "kind": run.kind,
        "step": run.step,
        "env": env_key(run.test_env),
        "path": _digest(run.path),
        "place": _place(run.cwd),
        "prefix": _prefix(run.cwd),
        UNITS: _plain_units(run.units),
        "each": secs,
        "once": sum(r.get("step") == run.step for r in records(run.cwd)) == len(secs),  # no check ran again after a flake
    }
    append_jsonl(log, entry)
    return True


def passed_run(cwd, units, env=None, terms=ANY, now=None) -> dict | None:
    """-> the newest record of a finished gate run (record_finished) that stands for a run of UNITS, the gate commands (shell strings) in their order, on the
    current tree of CWD under test_env ENV and the TERMS. None in a checkout with uncommitted changes and below its top folder."""
    tree, log = tree_hash(cwd), _log_path(cwd)
    if tree is None or log is None or not units or _prefix(cwd) != "" or not is_clean(cwd):
        return None
    try:
        return _last_finished(_rows_of(log, tree, env), _plain_units(units), terms, time.time() if now is None else now)
    except (OSError, ValueError, TypeError, KeyError):
        return None


def _is_red(rec, related) -> bool:
    """True for a red of a command of RELATED (related_command_key) and for a line that is no record: it may have been one."""
    return rec is None or (rec.get("rc") != PASSED_RC and related_command_key(rec["cmd"]) in related)


def _red_beside(rows, at, related) -> bool:
    """True when ROWS hold a red (_is_red) that another run wrote while the finished gate run at the position AT ran. Its start is a position in the log, not
    a time: a clock can be set back. A start behind AT means that the log was begun anew meanwhile: then every line before AT counts."""
    rec = rows[at]
    first = rec["after"] if rec["after"] <= at else 0
    return any(_is_red(r, related) and not (r and r.get("step") == rec["step"]) for i, r in rows.items() if first <= i < at)


def _covers(rec, units) -> bool:
    """True when the finished gate run REC ran UNITS in that order: these alone, or first and with no rerun. Then they passed before anything else of that
    run could write; after a flake they may have passed on what a later check had written."""
    done = rec.get(UNITS)
    return done == units or bool(done and rec.get("once") and done[: len(units)] == units)


def _last_finished(rows, units, terms, now) -> dict | None:
    """passed_run among ROWS (_rows_of): the newest one that _covers UNITS. A red of one of them, or of a part of it, takes the run back (_is_red)."""
    want = _wanted(terms)
    related = [related_command_key(shell_argv(c)) for c in (*(c for unit in units for c in unit), *terms.parts)]
    for at, rec in reversed(rows.items()):
        if _is_red(rec, related):
            return None
        stands = _covers(rec, units) and _by_gate_step(rec) and _holds(rec, now, want)
        if stands and not _red_beside(rows, at, related):
            return rec
    return None


def task_gate_rcs(cwd, cmds, env=None) -> dict[str, int]:
    """-> {cmd: exit code} of the newest task gate run (GATE_KIND_TASK) on the current tree of CWD under test_env ENV, for the gate commands of CMDS that
    have one."""
    tree, log = tree_hash(cwd), _log_path(cwd)
    if tree is None or log is None:
        return {}
    newest: dict[tuple[str, ...], int] = {}
    for rec in _rows_of(log, tree, env).values():  # oldest first: the last one stays
        if rec is None:
            newest.clear()
        elif UNITS not in rec and rec.get("kind") == GATE_KIND_TASK and _by_gate_step(rec) and isinstance(rec.get("rc"), int):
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


def _rows_of(log, tree, env) -> dict[int, dict | None]:
    """-> {position in the log: record} of TREE under test_env ENV, oldest first, and None for each line that is no record."""
    env_now = env_key(env)
    return {i: r for i, r in enumerate(_entries(log)) if r is None or (r.get("tree") == tree and r.get("env") == env_now)}


def _last_green(rows, argv, now) -> dict | None:
    """-> the newest record of ROWS (oldest first) that is a pass of ARGV and still counts (_holds); None when a red of it is newer, or a line that is no
    record (None): that line may have been such a red."""
    same, related = same_command_key(argv), related_command_key(argv)
    for rec in reversed(rows):
        if rec is None:
            return None
        if rec.get("rc") != PASSED_RC:
            if related_command_key(rec["cmd"]) == related:
                return None
        elif same_command_key(rec["cmd"]) == same and UNITS not in rec and _holds(rec, now, {}):
            return rec
    return None


def find_passed(cwd, argv, tree=None, base=None, env=None, now=None) -> dict | None:
    """The newest green record that still counts (_last_green) of the same command (same_command_key) on the same tree (and base, when given) under the same
    test_env (env, see env_key) -> dict, or None. Any run of the command counts, one of a session too: a gate asks passed_run."""
    try:
        tree = tree_hash(cwd) if tree is None else tree
        log = _log_path(cwd)
        if tree is None or log is None:
            return None
        rows = [r for r in _rows_of(log, tree, env).values() if r is None or base is None or r.get("base") == base]
        return _last_green(rows, argv, time.time() if now is None else now)
    except (OSError, ValueError, TypeError, KeyError):
        return None
