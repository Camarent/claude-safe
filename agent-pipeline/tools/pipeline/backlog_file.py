"""The backlog file (.notes/backlog.md): one line per entry, parse and render, and a locked store that adds, extends, counts, closes and blocks entries. Contract: docs/modules/backlog.md (C1)."""

import contextlib
import fcntl
import os
import re
import tempfile
import time
from collections.abc import Callable, Generator, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import TypeVar

from .configuration import (
    BACKLOG_DETAIL_MAX,
    BACKLOG_DONE_MAX,
    BACKLOG_FEATURE_KIND,
    BACKLOG_FIELD_BLOCKED,
    BACKLOG_FIELD_COST,
    BACKLOG_FIELD_DETAIL,
    BACKLOG_FIELD_DONE,
    BACKLOG_FIELD_FROM,
    BACKLOG_FIELD_SEP,
    BACKLOG_FIELD_SRC,
    BACKLOG_KINDS,
    BACKLOG_LOCK_WAIT_S,
    BACKLOG_NEXT_ID_MARK,
    BACKLOG_NOTES_PATH,
    BACKLOG_OTHER_LOOP,
    BACKLOG_OTHER_ORIGIN,
    BACKLOG_PROBLEM_MAX,
    BACKLOG_SEEN_MAX_MIN,
    BACKLOG_SEEN_MAX_USD,
    ENV_BACKLOG_BATCH,
    ENV_PIPELINE_PROJECT,
    FIX_TASK_RE,
    HOME,
    LOCK_RETRY_S,
    PIPELINE_PROJECT_FILE,
)
from .configuration.exam_fixes import UNMET_BRACKETS, UNMET_NOTE, UNMET_NOTE_RE, UNMET_REASON
from .configuration.gitbranch import git_dirs
from .gitx import try_text
from .verdicts import reports_finished_work

_ENTRY_RE = re.compile(r"- (L[0-9]+) (\d{4}-\d{2}-\d{2}) \[([^\]\s]+)\] (.*)")  # the fixed head of an entry line; the rest is split on the separator
_MARK_RE = re.compile(rf"<!-- {BACKLOG_NEXT_ID_MARK}: L([0-9]+) -->")  # the next-id comment line, one per file in a good state
_COST_RE = re.compile(r"(\d+\.\d\d) USD, (\d+) min")  # the value of the cost field, as render_line writes it
_LABELS = (BACKLOG_FIELD_DONE, BACKLOG_FIELD_SRC, BACKLOG_FIELD_DETAIL, BACKLOG_FIELD_FROM, BACKLOG_FIELD_COST, BACKLOG_FIELD_BLOCKED)
_SRC_SEP = ","  # joins several src values of one entry
_FILE_MODE = 0o644  # mode of the backlog file when the store writes it
_BREAK_RE = re.compile(r"\s*[\r\n]+\s*")  # a line break with its spaces: fit_text turns it into one space
_SEP_RE = re.compile(r"\s*\|\s*")  # a bar with its spaces: fit_text turns it into a slash, so no field separator survives
_UNMET_RE = re.compile(UNMET_NOTE_RE)  # the note of note_unmet at the end of a detail; group 1: its batch
_CUT_MARK = "..."  # the end of a text cut by fit_text
T = TypeVar("T")


class BacklogError(ValueError):
    """A backlog-file operation refused: a bad value, a missing entry id, a duplicate or finished work."""


class BacklogLockError(BacklogError):
    """The backlog file's folder lock stayed held past the wait limit; nothing was written."""


@dataclass(frozen=True, slots=True)
class Entry:
    """One parsed backlog-file entry. `origin` is the `from` field; `usd`, `minutes`: its cost so far; `detail`: evidence in words, "" when none;
    `blocked`: the reason, None when open."""

    id: str
    date: str
    kind: str
    problem: str
    done: str
    src: tuple[str, ...]
    origin: str
    blocked: str | None = None
    usd: float = 0.0
    minutes: int = 0
    detail: str = ""


def _number(entry_id: str) -> int:
    return int(entry_id[1:])


def render_line(entry: Entry) -> str:
    """-> the backlog-file line of `entry`: fields in the fixed order done, src and detail (left out when empty), from, cost (when set), blocked (when set)."""
    parts = [f"- {entry.id} {entry.date} [{entry.kind}] {entry.problem}", f"{BACKLOG_FIELD_DONE}: {entry.done}"]
    if entry.src:
        parts.append(f"{BACKLOG_FIELD_SRC}: {_SRC_SEP.join(entry.src)}")
    if entry.detail:
        parts.append(f"{BACKLOG_FIELD_DETAIL}: {entry.detail}")
    parts.append(f"{BACKLOG_FIELD_FROM}: {entry.origin}")
    if entry.usd or entry.minutes:
        parts.append(f"{BACKLOG_FIELD_COST}: {entry.usd:.2f} USD, {entry.minutes} min")
    if entry.blocked is not None:
        parts.append(f"{BACKLOG_FIELD_BLOCKED}: {entry.blocked}")
    return BACKLOG_FIELD_SEP.join(parts)


def parse_line(line: str) -> Entry | None:
    """-> the Entry of `line`, or None when the line is no entry in the canonical form. A line that parses but would not render back byte for byte is None too, so it stays unparsed."""
    head = _ENTRY_RE.fullmatch(line)
    if head is None:
        return None
    problem, *parts = head.group(4).split(BACKLOG_FIELD_SEP)
    fields: dict[str, str] = {}
    for part in parts:
        label, sep, value = part.partition(": ")
        if not sep or label in fields or label not in _LABELS:
            return None
        fields[label] = value
    if BACKLOG_FIELD_DONE not in fields or BACKLOG_FIELD_FROM not in fields:
        return None
    src = tuple(fields[BACKLOG_FIELD_SRC].split(_SRC_SEP)) if BACKLOG_FIELD_SRC in fields else ()
    if any(not value.strip() for value in [problem, *fields.values(), *src]):  # an empty value never renders back from a parsed line
        return None
    cost = _COST_RE.fullmatch(fields.get(BACKLOG_FIELD_COST, "0.00 USD, 0 min"))
    if cost is None:
        return None
    entry = Entry(
        id=head.group(1),
        date=head.group(2),
        kind=head.group(3),
        problem=problem,
        done=fields[BACKLOG_FIELD_DONE],
        src=src,
        origin=fields[BACKLOG_FIELD_FROM],
        blocked=fields.get(BACKLOG_FIELD_BLOCKED),
        usd=float(cost[1]),
        minutes=int(cost[2]),
        detail=fields.get(BACKLOG_FIELD_DETAIL, ""),
    )
    return entry if render_line(entry) == line else None


def is_mark(line: str) -> bool:
    return _MARK_RE.fullmatch(line) is not None


def next_number(lines: Sequence[str]) -> int:
    """-> the next free entry number: the highest next-id mark and one past the highest entry id; 1 when neither exists."""
    marks = [int(m.group(1)) for m in map(_MARK_RE.fullmatch, lines) if m is not None]
    ids = [_number(e.id) + 1 for e in map(parse_line, lines) if e is not None]
    return max([*marks, *ids], default=1)


def main_checkout(cwd: str | os.PathLike[str]) -> Path:
    """-> the main checkout of the repo that holds `cwd`, also when `cwd` is a worktree; `cwd` itself outside a repo."""
    _, common = git_dirs(os.fspath(cwd))
    return Path(common).parent if common else Path(cwd).resolve()


def outer_checkout(repo: str | os.PathLike[str]) -> Path | None:
    """-> the root of the git checkout that holds the plain folder `repo`; None when `repo` is itself a checkout root, or lies in no checkout."""
    top = try_text(os.fspath(repo), "rev-parse", "--show-toplevel").rstrip("\n")
    return Path(top) if top and Path(top).resolve() != Path(repo).resolve() else None


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _check_value(name: str, value: str, limit: int | None = None) -> None:
    if not value.strip():
        raise BacklogError(f"{name} is empty")
    if limit is not None and len(value) > limit:
        raise BacklogError(f"{name} is longer than {limit} characters")
    if BACKLOG_FIELD_SEP in value or "\n" in value or "\r" in value:
        raise BacklogError(f"{name} holds the field separator or a line break")


def norm_problem(problem: str) -> str:
    """-> the problem text in the form a duplicate check compares: lower case, whitespace runs as one space."""
    return " ".join(problem.lower().split())


def fit_text(text: str, limit: int) -> str:
    """-> `text` as one line that holds no field separator: whitespace runs become one space, every `|` becomes `/`, and a text longer than `limit` is cut to `limit` characters ending in `...`."""
    plain = _SEP_RE.sub(" / ", _BREAK_RE.sub(" ", text)).strip()
    return plain if len(plain) <= limit else plain[: limit - len(_CUT_MARK)] + _CUT_MARK


@contextlib.contextmanager
def folder_lock(folder: Path, wait_s: float) -> Generator[None]:
    """Hold an exclusive flock on `folder` (dropped when the fd closes). Waits up to `wait_s` seconds, then raises BacklogLockError."""
    folder.mkdir(parents=True, exist_ok=True)
    fd = os.open(folder, os.O_RDONLY)
    try:
        deadline = time.monotonic() + wait_s
        while True:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError as err:
                if time.monotonic() >= deadline:
                    raise BacklogLockError(f"the backlog file lock in {folder} stayed held for {wait_s} seconds") from err
                time.sleep(LOCK_RETRY_S)
        yield
    finally:
        os.close(fd)


def read_lines(path: Path) -> list[str]:
    """-> the lines of the file without their line ends; [] when the file is absent."""
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def write_body(path: Path, body: Sequence[str], floor: int) -> None:
    """Atomic replace of the file: the next-id mark on top (never below `floor`), then `body`."""
    text_lines = [line for line in body if not is_mark(line)]
    mark = f"<!-- {BACKLOG_NEXT_ID_MARK}: L{max(floor, next_number(text_lines))} -->"
    text = "\n".join([mark, *text_lines]) + "\n"
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(tmp, _FILE_MODE)
        os.replace(tmp, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


class BacklogStore:
    """The backlog file at `path`, written under the folder lock. `origin` is `project`, or `project@batch` when a batch is given."""

    def __init__(
        self,
        path: str | os.PathLike[str],
        project: str,
        batch: str | None = None,
        *,
        lock_wait_s: float = BACKLOG_LOCK_WAIT_S,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        self.path = Path(path)
        self.origin = f"{project}@{batch}" if batch else project
        self._wait_s = lock_wait_s
        self._clock = clock

    def _lines(self) -> list[str]:
        return read_lines(self.path)

    def entries(self, *, include_blocked: bool = False) -> list[Entry]:
        """-> the parsed entries in file order; blocked ones only when `include_blocked`."""
        found = [e for e in map(parse_line, self._lines()) if e is not None]
        return found if include_blocked else [e for e in found if e.blocked is None]

    def unparsed(self) -> list[str]:
        """-> the lines that are no entry and no next-id mark, byte for byte."""
        return [line for line in self._lines() if parse_line(line) is None and not is_mark(line)]

    def mutate(self, change: Callable[[list[str]], tuple[list[str], T]]) -> T:
        """Run `change(lines)` under the lock, write the body it returns and give back its result. The next-id mark never goes back."""
        with folder_lock(self.path.parent, self._wait_s):
            lines = self._lines()
            body, result = change(lines)
            write_body(self.path, body, next_number(lines))
        return result

    def _find(self, lines: Sequence[str], entry_id: str) -> int:
        for i, line in enumerate(lines):
            entry = parse_line(line)
            if entry is not None and entry.id == entry_id:
                return i
        raise BacklogError(f"no backlog entry {entry_id} in {self.path}")

    def check_new(self, kind: str, problem: str, done: str, src: Sequence[str]) -> None:
        if kind not in BACKLOG_KINDS:
            raise BacklogError(f"kind {kind!r} is not one of {', '.join(BACKLOG_KINDS)}")
        _check_text(problem, done, src)

    def _append(self, lines: list[str], kind: str, problem: str, done: str, src: Sequence[str], detail: str = "") -> tuple[list[str], Entry]:
        number = next_number(lines)
        new = Entry(f"L{number}", self._clock().date().isoformat(), kind, problem, done, tuple(src), self.origin, detail=detail)
        return [*lines, render_line(new)], new

    def _add_unique(self, kind: str, problem: str, done: str, src: Sequence[str], detail: str = "") -> Entry:
        """-> the new open entry under the lock; BacklogError naming the id when another entry has the same problem."""

        def change(lines: list[str]) -> tuple[list[str], Entry]:
            for entry in filter(None, map(parse_line, lines)):
                if norm_problem(entry.problem) == norm_problem(problem):
                    raise BacklogError(f"duplicate of backlog entry {entry.id}: {entry.problem}")
            return self._append(lines, kind, problem, done, src, detail)

        return self.mutate(change)

    def add(self, kind: str, problem: str, done: str, src: Sequence[str] = (), detail: str = "") -> Entry:
        """-> the new open entry with the next id. Refuses bad values, a duplicate problem (names the existing id) and finished work."""
        self.check_new(kind, problem, done, src)
        if detail:
            _check_value("detail", detail, BACKLOG_DETAIL_MAX)
        return self._add_unique(kind, problem, done, src, detail)

    def add_feature(self, problem: str, done: str, brief: str | os.PathLike[str], repo: Path) -> Entry:
        """-> the new open feature entry whose one src is the repo-relative path of `brief` (relative to `repo`, or absolute inside it). Refuses a brief brief_file refuses, and what add refuses."""
        src = (brief_file(repo, brief).relative_to(repo.resolve()).as_posix(),)
        _check_text(problem, done, src)
        return self._add_unique(BACKLOG_FEATURE_KIND, problem, done, src)

    def add_or_extend(self, kind: str, problem: str, done: str, src: Sequence[str] = (), detail: str = "") -> Entry:
        """-> the entry with the same problem, its src values extended by the new ones and its detail replaced by a new DETAIL; a new entry when none has
        the problem."""
        return self.add_or_extend_flagged(kind, problem, done, src, detail)[0]

    def add_or_extend_flagged(self, kind: str, problem: str, done: str, src: Sequence[str] = (), detail: str = "") -> tuple[Entry, bool]:
        """-> the same entry as add_or_extend, and True when it appended a new entry, False when it extended or kept one. Decided under the lock."""
        self.check_new(kind, problem, done, src)
        if detail:
            _check_value("detail", detail, BACKLOG_DETAIL_MAX)

        def change(lines: list[str]) -> tuple[list[str], tuple[Entry, bool]]:
            for i, line in enumerate(lines):
                entry = parse_line(line)
                if entry is not None and norm_problem(entry.problem) == norm_problem(problem):
                    updated = replace(entry, src=tuple(dict.fromkeys([*entry.src, *src])), detail=detail or entry.detail)
                    return [*lines[:i], render_line(updated), *lines[i + 1 :]], (updated, False)
            body, new = self._append(lines, kind, problem, done, src, detail)
            return body, (new, True)

        return self.mutate(change)

    def seen(self, entry_id: str, usd: float, minutes: int, src: Sequence[str] = ()) -> Entry:
        """-> the entry `entry_id` after its problem was met again: cost added, src values extended.
        Raises BacklogError naming the id when it is absent or a feature."""
        if not (0 <= usd <= BACKLOG_SEEN_MAX_USD and 0 <= minutes <= BACKLOG_SEEN_MAX_MIN):
            raise BacklogError(f"one call adds 0 to {BACKLOG_SEEN_MAX_USD:.0f} USD and 0 to {BACKLOG_SEEN_MAX_MIN} minutes, not {usd} USD and {minutes} min")
        _check_src(src)

        def again(entry: Entry) -> Entry:
            if entry.kind == BACKLOG_FEATURE_KIND:  # its one src is its brief, and its place in the queue is its date
                raise BacklogError(f"{entry_id} is a feature, not a problem that can be met again")
            return replace(entry, usd=round(entry.usd + usd, 2), minutes=entry.minutes + minutes, src=tuple(dict.fromkeys([*entry.src, *src])))

        return self._change(entry_id, again)

    def close(self, entry_id: str) -> None:
        """Remove the entry `entry_id`; its number is not reused. Raises BacklogError naming the id when absent."""

        def change(lines: list[str]) -> tuple[list[str], None]:
            index = self._find(lines, entry_id)
            return [line for i, line in enumerate(lines) if i != index], None

        self.mutate(change)

    def block(self, entry_id: str, reason: str) -> None:
        """Hold the entry back from a batch with `reason`. Raises BacklogError naming the id when absent."""
        _check_value("blocked reason", reason)
        self._change(entry_id, lambda entry: replace(entry, blocked=reason))

    def note_unmet(self, entry_id: str, batch: str, text: str) -> None:
        """The batch BATCH landed without meeting the entry: it stays, and a note with the open findings TEXT stands behind its own detail, in place of the
        note of an earlier batch. One that has such a note is blocked too, for a person: a third try would cost the same again. The same BATCH twice
        changes nothing more."""

        def update(entry: Entry) -> Entry:
            earlier = _UNMET_RE.search(entry.detail)
            if earlier and earlier[1] == batch:
                return entry
            own = entry.detail[: earlier.start()] if earlier else entry.detail
            room = max(BACKLOG_PROBLEM_MAX, BACKLOG_DETAIL_MAX - len(own) - 1) - len(
                UNMET_NOTE.format(batch=batch, text="")
            )  # the own words are never cut for it
            note = UNMET_NOTE.format(batch=batch, text=fit_text(text.translate(UNMET_BRACKETS), room))
            reason = fit_text(UNMET_REASON.format(batch=batch, text=text), BACKLOG_PROBLEM_MAX)
            return replace(entry, detail=f"{own} {note}".strip(), blocked=reason if earlier else entry.blocked)

        self._change(entry_id, update)

    def unblock(self, entry_id: str) -> None:
        """Clear the blocked reason of `entry_id`. Raises BacklogError naming the id when absent."""
        self._change(entry_id, lambda entry: replace(entry, blocked=None))

    def _change(self, entry_id: str, update: Callable[[Entry], Entry]) -> Entry:
        """Replace the line of `entry_id` by its `update`; -> the new entry."""

        def change(lines: list[str]) -> tuple[list[str], Entry]:
            index = self._find(lines, entry_id)
            entry = parse_line(lines[index])
            if entry is None:  # _find returns only parsed entries
                raise BacklogError(f"backlog entry {entry_id} does not parse")
            new = update(entry)
            return [*lines[:index], render_line(new), *lines[index + 1 :]], new

        return self.mutate(change)


def _check_src(src: Sequence[str]) -> None:
    for item in src:
        _check_value("src", item)
        if _SRC_SEP in item:
            raise BacklogError(f"src {item!r} holds the src separator {_SRC_SEP!r}")


def _check_text(problem: str, done: str, src: Sequence[str]) -> None:
    _check_value("problem", problem, BACKLOG_PROBLEM_MAX)
    _check_value("done", done, BACKLOG_DONE_MAX)
    _check_src(src)
    if reports_finished_work(problem) or reports_finished_work(done):
        raise BacklogError("the entry reports finished work; file open work only")


def brief_file(repo: Path, brief: str | os.PathLike[str]) -> Path:
    """-> the brief at `brief` (relative to `repo`, or absolute) as a resolved path inside `repo`. BacklogError naming the path when it is outside `repo`, a folder, missing or empty."""
    root = repo.resolve()
    path = (root / brief).resolve()
    if not path.is_relative_to(root):
        raise BacklogError(f"brief {path} is outside the repo {root}")
    if path.is_dir():
        raise BacklogError(f"brief {path} is a folder, not a file")
    if not path.is_file():
        raise BacklogError(f"brief {path} is missing")
    try:
        data = path.read_bytes()
    except OSError as err:
        raise BacklogError(f"brief {path} cannot be read: {err.strerror or err}") from err
    try:
        data.decode("utf-8")
    except UnicodeDecodeError as err:
        raise BacklogError(f"brief {path} is not UTF-8 text") from err
    if not data.strip():
        raise BacklogError(f"brief {path} is empty")
    return path


def brief_path(repo: Path, entry: Entry) -> Path:
    """-> the brief of the feature `entry`: its one src value, checked as brief_file checks it. BacklogError when `entry` is no feature or its src does not hold exactly one path."""
    if entry.kind != BACKLOG_FEATURE_KIND:
        raise BacklogError(f"entry {entry.id} is a {entry.kind} entry, not a {BACKLOG_FEATURE_KIND}: it has no brief")
    if len(entry.src) != 1:
        raise BacklogError(f"feature {entry.id} needs exactly one src, its brief path; it has {len(entry.src)}")
    return brief_file(repo, entry.src[0])


def backlog_store(folder: str | os.PathLike[str], environ: Mapping[str, str]) -> BacklogStore:
    """The backlog of the main checkout that holds `folder`. The origin is the checkout name, plus the batch of ENV_BACKLOG_BATCH in `environ`."""
    main = main_checkout(folder)
    return BacklogStore(main / BACKLOG_NOTES_PATH, main.name, environ.get(ENV_BACKLOG_BATCH) or None)


def pipeline_store(filed_from: str | os.PathLike[str], environ: Mapping[str, str], texts: Sequence[str] = ()) -> BacklogStore:
    """The backlog of the pipeline project, for an entry the project of `filed_from` files. It may be public: the origin of another project names neither
    that project nor its batch, and BacklogError is raised when one of `texts` names that project or the home folder."""
    target, source = pipeline_project(environ), main_checkout(filed_from)
    if source == target:
        return backlog_store(target, environ)
    private = re.compile(rf"(?<!\w){re.escape(source.name)}(?!\w)|{re.escape(str(Path.home()))}(?!\w)", re.IGNORECASE)
    if any(private.search(text) for text in texts):
        raise BacklogError("the backlog of the pipeline project may be public: name no project, path or data of this project in an entry there")
    return BacklogStore(target / BACKLOG_NOTES_PATH, BACKLOG_OTHER_ORIGIN, BACKLOG_OTHER_LOOP if environ.get(ENV_BACKLOG_BATCH) else None)


def unknown_task(text: str, folders: Sequence[str | os.PathLike[str]], environ: Mapping[str, str]) -> str:
    """-> why the task `text` names (FIX_TASK_FORMS) is no task: no entry of that id in the backlog of one
    of `folders`, or of the pipeline project. "" when it is one, or none is named."""
    m = re.search(FIX_TASK_RE, text)
    if m is None or m["task"] is None:
        return ""
    try:
        stores = [pipeline_store(folders[0], environ)] if m["pipeline"] else [backlog_store(folder, environ) for folder in folders]
    except BacklogError as err:
        return str(err)
    known = any(entry.id == m["task"] for store in stores for entry in store.entries(include_blocked=True))
    return "" if known else f"no backlog entry {m['task']} there: file it first, or say `no task: <reason>`"


def pipeline_project(environ: Mapping[str, str], home: str = HOME) -> Path:
    """-> the main checkout of the project the pipeline is built in: ENV_PIPELINE_PROJECT of `environ`,
    else the path the config sync left in the pipeline home `home`.
    BacklogError when neither names a git checkout on this machine."""
    named = environ.get(ENV_PIPELINE_PROJECT) or "".join(read_lines(Path(home, PIPELINE_PROJECT_FILE))).strip()
    if not os.path.isdir(named) or not git_dirs(named)[1]:
        raise BacklogError(f"the pipeline project is not known here ({named or 'no path'} is no git checkout): set {ENV_PIPELINE_PROJECT} to its folder")
    return main_checkout(named)
