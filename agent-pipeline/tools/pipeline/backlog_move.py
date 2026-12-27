"""cs-backlog move: fold an existing queue file into the backlog file. The queue's entries, blocked entries, unparsed lines and next-id line join the backlog file under its folder lock; its detail folder, its src paths and its tracked attributes line follow; the queue file goes last.

The source path is typed by the caller: no old file name lives in this module. Paths and names come from configuration."""

import os
from collections import Counter
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace
from pathlib import Path, PurePosixPath

from .backlog_file import (
    BacklogError,
    Entry,
    folder_lock,
    is_mark,
    next_number,
    parse_line,
    read_lines,
    render_line,
    write_body,
)
from .backlog_state import BacklogStateError, LoopState
from .configuration import (
    BACKLOG_DETAIL_DIR,
    BACKLOG_ID_PREFIX,
    BACKLOG_LOCK_WAIT_S,
    BACKLOG_LOOP_LOCK_FILE,
    BACKLOG_MERGE_ATTR,
    BACKLOG_MOVE_DETAIL_SUFFIX,
    BACKLOG_NOTES_PATH,
    GITATTRIBUTES_FILE,
)
from .util import write_text

_DETAIL_REL = Path(BACKLOG_NOTES_PATH).parent / BACKLOG_DETAIL_DIR  # the detail folder, relative to the repo root


@dataclass(frozen=True, slots=True)
class _Merge:
    """What the merge leaves to write: the backlog lines, the next-id floor, the printed lines, and the detail files of the backlog folder that take a new name (old name -> new name)."""

    lines: list[str]
    floor: int
    report: list[str]
    renames: dict[str, str]


def _detail_name(stem: str) -> str:
    return stem + BACKLOG_MOVE_DETAIL_SUFFIX


def _retarget(src: str, old_dir: str, new_dir: str) -> str:
    """-> the src value with its old detail folder prefix swapped for the new one; any other value unchanged."""
    prefix = old_dir + "/"
    return new_dir + "/" + src[len(prefix) :] if src.startswith(prefix) else src


def _follow(src: str, old_id: str, new_id: str, new_dir: str) -> str:
    """-> the src value an entry takes when it moves from `old_id` to `new_id`: a detail file named after the id follows the id; any other value unchanged."""
    path = PurePosixPath(src)
    if path.parent.as_posix() == new_dir and path.stem == old_id:
        return (PurePosixPath(new_dir) / (new_id + path.suffix)).as_posix()
    return src


def _retarget_entry(entry: Entry, old_dir: str, new_dir: str) -> Entry:
    return replace(entry, src=tuple(_retarget(s, old_dir, new_dir) for s in entry.src))


def _canon(line: str) -> str:
    """-> the form two lines compare in: an entry rendered back to its line, any other line as it is."""
    entry = parse_line(line)
    return line if entry is None else render_line(entry)


def _detail_files(folder: Path) -> list[str]:
    """-> the names of the plain files directly in `folder`; [] when it is absent."""
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if p.is_file())


def _detail_subfolders(folder: Path) -> list[str]:
    """-> the names of the subfolders directly in `folder`; [] when it is absent."""
    if not folder.is_dir():
        return []
    return sorted(p.name for p in folder.iterdir() if p.is_dir())


def _collect_added(body: Sequence[str], src: Sequence[str], old_dir: str, new_dir: str) -> list[str]:
    """-> the source lines to add: each destination line equal to a source line matches at most one source line, and a matched source line is not added again; the other lines go in with their ids kept and their detail folder retargeted."""
    seen = Counter(_canon(line) for line in body)
    added: list[str] = []
    for line in src:
        if is_mark(line):
            continue
        entry = parse_line(line)
        text = line if entry is None else render_line(_retarget_entry(entry, old_dir, new_dir))
        if seen[text] > 0:
            seen[text] -= 1
            continue
        added.append(text)
    return added


def _renumber_collisions(
    body: Sequence[str], incoming: Collection[str], floor: int, present: Collection[str], new_dir: str
) -> tuple[list[str], int, list[str], dict[str, str]]:
    """-> the backlog lines with every entry whose id an added source entry holds renumbered to the next free id (its detail file follows), the raised floor, the printed lines, and the detail renames (old name -> new name). `present` holds the detail file names already in the new folder."""
    report: list[str] = []
    renames: dict[str, str] = {}
    lines: list[str] = []
    for line in body:
        entry = parse_line(line)
        if entry is None or entry.id not in incoming:
            lines.append(line)
            continue
        new_id = f"{BACKLOG_ID_PREFIX}{floor}"
        floor += 1
        report.append(f"renumbered {entry.id} to {new_id}: {entry.problem}")
        follows = tuple(_follow(s, entry.id, new_id, new_dir) for s in entry.src)
        for old, new in zip(entry.src, follows, strict=True):
            if old != new and PurePosixPath(old).name in present:
                renames[PurePosixPath(old).name] = PurePosixPath(new).name
        lines.append(render_line(replace(entry, id=new_id, src=follows)))
    return lines, floor, report, renames


def _merge_lines(dest: Sequence[str], src: Sequence[str], old_dir: str, new_dir: str, present: Collection[str]) -> _Merge:
    """Fold the source lines into the backlog lines: the source lines that no destination line matches are added, and a destination entry whose id an added source entry holds is renumbered. `present` holds the detail file names already in the new folder."""
    body = [line for line in dest if not is_mark(line)]
    added = _collect_added(body, src, old_dir, new_dir)
    incoming = {e.id for e in map(parse_line, added) if e is not None}
    floor = max(next_number(dest), next_number(src))
    lines, floor, report, renames = _renumber_collisions(body, incoming, floor, present, new_dir)
    return _Merge([*lines, *added], floor, report, renames)


def _refuse_clash(new_dir: str, present: Collection[str], merge: _Merge, details: Sequence[str]) -> None:
    """Raise BacklogError when a detail file would land on a name a file keeps or a renamed file takes. Nothing is written before this check."""
    stays = set(present) - set(merge.renames)
    renamed = set(merge.renames.values())
    clash = sorted((renamed & stays) | (set(details) & (stays | renamed)))
    if clash:
        raise BacklogError(f"detail file {new_dir}/{clash[0]} already exists; nothing moved")


def _refuse_subfolder(old_dir: str, subfolders: Sequence[str]) -> None:
    """Raise BacklogError when the source detail folder holds a subfolder: only its plain files move. Nothing is written before this check."""
    if subfolders:
        raise BacklogError(f"detail folder {old_dir}/{subfolders[0]} is a subfolder; nothing moved")


def _retarget_attrs(repo: Path, source: str) -> str | None:
    """Replace the first whole line `<source> merge=union` of the tracked attributes file with the backlog line. -> the message, or None when no line matched."""
    path = repo / GITATTRIBUTES_FILE
    if not path.is_file():
        return None
    old_line = f"{source} {BACKLOG_MERGE_ATTR}"
    lines = path.read_text(encoding="utf-8").split("\n")
    if old_line not in lines:
        return None
    lines[lines.index(old_line)] = f"{BACKLOG_NOTES_PATH} {BACKLOG_MERGE_ATTR}"
    write_text(path, "\n".join(lines))
    return f"tracked file changed: {GITATTRIBUTES_FILE}"


def _refuse_open_batch(state: LoopState) -> None:
    """Raise BacklogError when a batch is open or its state cannot be read: the loop owns the queue then."""
    try:
        batch = state.load_batch()
    except BacklogStateError as err:
        raise BacklogError(f"blocked: {err}") from err
    if batch is not None:
        raise BacklogError(f"blocked: batch {batch.batch} is open; move again after the batch has finished")


def move(repo: Path, source: str) -> list[str]:
    """Move the queue file at `source` (relative to `repo`) into the backlog file. -> the lines to print. Raises BacklogError before any write when the move is refused: the loop lock is held or a batch is open."""
    if Path(source).is_absolute():
        raise BacklogError(f"--from takes a path relative to the repo: {source}")
    src = repo / source
    if not src.resolve().is_relative_to(repo.resolve()):
        raise BacklogError(f"--from takes a path inside the repo: {source}")
    backlog = repo / BACKLOG_NOTES_PATH
    if src.resolve() == backlog.resolve():
        raise BacklogError(f"{source} is the backlog file itself; nothing moved")
    rel_path = Path(os.path.normpath(source))
    rel = rel_path.as_posix()
    old_dir = (rel_path.parent / _detail_name(rel_path.stem)).as_posix()
    new_dir = _DETAIL_REL.as_posix()
    state = LoopState(repo)
    if not state.take_lock():
        raise BacklogError(f"blocked: the loop lock {state.folder / BACKLOG_LOOP_LOCK_FILE} is held; move again when the backlog loop has finished")
    try:
        _refuse_open_batch(state)
        with folder_lock(backlog.parent, BACKLOG_LOCK_WAIT_S):
            if not src.is_file():
                return ["nothing to move"]
            details = _detail_files(repo / old_dir)
            _refuse_subfolder(old_dir, _detail_subfolders(repo / old_dir))
            present = _detail_files(repo / new_dir)
            src_lines = read_lines(src)
            merge = _merge_lines(read_lines(backlog), src_lines, old_dir, new_dir, present)
            _refuse_clash(new_dir, present, merge, details)
            for old, new in merge.renames.items():
                os.replace(repo / new_dir / old, repo / new_dir / new)
            write_body(backlog, merge.lines, merge.floor)
            report = [*merge.report, f"merged {len(src_lines)} lines of {source} into {BACKLOG_NOTES_PATH}"]
            if details:
                (repo / new_dir).mkdir(parents=True, exist_ok=True)
                for name in details:
                    os.replace(repo / old_dir / name, repo / new_dir / name)
                if not any((repo / old_dir).iterdir()):
                    (repo / old_dir).rmdir()
                report.append(f"moved {len(details)} detail files to {new_dir}")
            attrs = _retarget_attrs(repo, rel)
            if attrs is not None:
                report.append(attrs)
            os.remove(src)
            report.append(f"removed {source}")
        return report
    finally:
        state.give_lock()
