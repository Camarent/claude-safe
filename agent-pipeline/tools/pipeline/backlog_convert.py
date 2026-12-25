"""Convert old backlog-file lines through a map file (C2 of docs/modules/backlog.md). Each map item turns the one unparsed line it matches into a valid entry at the same place, with a new id; the full old text goes to a detail file that the entry's src names. A run checks every item before it writes anything, and a rerun with the same map changes nothing."""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .backlog_file import BacklogError, BacklogStore, Entry, is_mark, next_number, norm_problem, parse_line, render_line
from .configuration import BACKLOG_DETAIL_DIR, BACKLOG_DETAIL_SUFFIX, BACKLOG_ID_PREFIX, BACKLOG_NOTES_PATH

_MAP_FIELDS = ("match", "kind", "problem", "done")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
_DETAIL_SRC_DIR = Path(BACKLOG_NOTES_PATH).parent / BACKLOG_DETAIL_DIR  # the detail folder as a src value names it, relative to the repo root


@dataclass(frozen=True, slots=True)
class MapItem:
    """One map item: `match` is the start of the one unparsed line to convert; the other fields are the new entry's."""

    match: str
    kind: str
    problem: str
    done: str


def load_map(path: Path) -> list[MapItem]:
    """-> the items of the JSON map file at `path`: a list of objects, each with exactly the string fields match, kind, problem and done. Raises BacklogError naming the fault."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as err:
        raise BacklogError(f"cannot read map file {path}: {err}") from err
    except json.JSONDecodeError as err:
        raise BacklogError(f"map file {path} is not JSON: {err}") from err
    if not isinstance(raw, list):
        raise BacklogError(f"map file {path} must hold a JSON list of items")
    items = []
    for index, item in enumerate(raw, start=1):
        if not isinstance(item, dict) or set(item) != set(_MAP_FIELDS) or not all(isinstance(item[f], str) for f in _MAP_FIELDS):
            raise BacklogError(f"map item {index} must be an object with exactly the string fields {', '.join(_MAP_FIELDS)}")
        items.append(MapItem(item["match"], item["kind"], item["problem"], item["done"]))
    return items


def _first_date(text: str, today: date) -> str:
    """-> the first ISO date in `text` that is a real date, else `today`."""
    for found in _DATE_RE.findall(text):
        try:
            return date.fromisoformat(found).isoformat()
        except ValueError:
            continue
    return today.isoformat()


def _converted_texts(detail_dir: Path) -> list[str]:
    """-> the first line of every detail file in `detail_dir`: the old text of each converted line. [] when the folder is absent."""
    if not detail_dir.is_dir():
        return []
    return [path.read_text(encoding="utf-8").split("\n", 1)[0] for path in sorted(detail_dir.glob(f"{BACKLOG_ID_PREFIX}*{BACKLOG_DETAIL_SUFFIX}"))]


def _detail_name(entry_id: str) -> str:
    return f"{entry_id}{BACKLOG_DETAIL_SUFFIX}"


def _src_of(entry_id: str) -> str:
    return str(_DETAIL_SRC_DIR / _detail_name(entry_id))


def _select(no: int, item: MapItem, lines: list[str], unparsed: list[int], converted: list[str], taken: set[int]) -> tuple[int | None, str | None]:
    """-> (index of the one line ITEM converts, fault). (None, None) when the item's old line is already converted: a rerun skips it."""
    if not item.match.strip():
        return None, f"map item {no}: match is empty"
    found = [i for i in unparsed if lines[i].startswith(item.match)]
    if not found:
        if any(text.startswith(item.match) for text in converted):
            return None, None
        return None, f"map item {no}: match {item.match!r} hits no unparsed line"
    if len(found) > 1:
        return None, f"map item {no}: match {item.match!r} hits {len(found)} lines"
    if found[0] in taken:
        return None, f"map item {no}: its line is also matched by an earlier item"
    return found[0], None


def _entry_fault(store: BacklogStore, no: int, item: MapItem, entry_id: str, detail_dir: Path, old: str, problems: dict[str, str]) -> str | None:
    """-> the fault of the new entry ENTRY_ID that ITEM would make, or None when it can be written. PROBLEMS maps the normalized problem of every entry that exists or is planned to its id. A detail file that already holds OLD is left over from an interrupted run of the same line and is no fault."""
    try:
        store.check_new(item.kind, item.problem, item.done, [_src_of(entry_id)])
    except BacklogError as err:
        return f"map item {no}: {err}"
    holder = problems.get(norm_problem(item.problem))
    if holder is not None:
        return f"map item {no}: duplicate of backlog entry {holder}: {item.problem}"
    detail = detail_dir / _detail_name(entry_id)
    if detail.exists() and detail.read_text(encoding="utf-8") != old + "\n":
        return f"map item {no}: detail file for {entry_id} already exists in {detail_dir}"
    return None


def _write_plan(lines: list[str], plan: list[tuple[int, MapItem, str]], detail_dir: Path, store: BacklogStore, today: date) -> tuple[list[str], list[Entry]]:
    """-> the file lines with each planned line replaced by its new entry, and the entries. Each detail file is written before its line is replaced."""
    body = list(lines)
    entries = []
    if plan:
        detail_dir.mkdir(parents=True, exist_ok=True)
    for index, item, entry_id in plan:
        old = lines[index]
        (detail_dir / _detail_name(entry_id)).write_text(old + "\n", encoding="utf-8")
        entry = Entry(entry_id, _first_date(old, today), item.kind, item.problem, item.done, (_src_of(entry_id),), store.origin)
        body[index] = render_line(entry)
        entries.append(entry)
    return body, entries


def convert(store: BacklogStore, items: Sequence[MapItem], today: date) -> list[Entry]:
    """-> the new entries, in map order. Every fault of `items` is listed in one BacklogError and nothing is written. Under the store lock each detail file is written before its line is replaced. An item whose old line is already converted is skipped, so a rerun changes nothing."""

    def change(lines: list[str]) -> tuple[list[str], list[Entry]]:
        detail_dir = store.path.parent / BACKLOG_DETAIL_DIR
        converted = _converted_texts(detail_dir)
        unparsed = [i for i, line in enumerate(lines) if parse_line(line) is None and not is_mark(line)]
        number = next_number(lines)
        problems = {norm_problem(e.problem): e.id for e in filter(None, map(parse_line, lines))}  # the problems a new entry must not repeat
        faults: list[str] = []
        plan: list[tuple[int, MapItem, str]] = []  # (line index, item, new entry id)
        for no, item in enumerate(items, start=1):
            index, fault = _select(no, item, lines, unparsed, converted, {i for i, _, _ in plan})
            if index is None:
                if fault is not None:
                    faults.append(fault)
                continue
            entry_id = f"{BACKLOG_ID_PREFIX}{number}"
            fault = _entry_fault(store, no, item, entry_id, detail_dir, lines[index], problems)
            if fault is not None:
                faults.append(fault)
                continue
            plan.append((index, item, entry_id))
            problems[norm_problem(item.problem)] = entry_id
            number += 1
        if faults:
            raise BacklogError("\n".join([f"convert stopped with {len(faults)} fault(s); nothing written:", *faults]))
        return _write_plan(lines, plan, detail_dir, store, today)

    return store.mutate(change)
