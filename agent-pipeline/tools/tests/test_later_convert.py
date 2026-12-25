"""Conversion of old later-file lines through a map file: in-place entries with new ids, detail files, all-or-nothing faults, idempotent reruns, the store lock, and the cs-later convert command."""

import fcntl
import json
import os
import sys
import tempfile
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the tool lives one folder up
import later
from pipeline.configuration import LATER_DETAIL_DIR
from pipeline.later_convert import MapItem, convert, load_map
from pipeline.later_file import LaterError, LaterLockError, LaterStore

TODAY = date(2026, 12, 25)
OLD_PARSER = "- old parser note from 2026-03-02 about the parser"
SEED = f"<!-- next-id: L1 -->\n{OLD_PARSER}\n- L9 2026-12-25 [nit] Other | done: x | from: proj\n"
PARSER_ITEM = MapItem(match="- old parser note", kind="nit", problem="Old parser note", done="parser fixed")


@pytest.fixture
def folder() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp).resolve()


def _seed(folder: Path, text: str = SEED) -> Path:
    path = folder / ".notes" / "later.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _store(folder: Path, lock_wait_s: float = 10.0) -> LaterStore:
    return LaterStore(folder / ".notes" / "later.md", "proj", lock_wait_s=lock_wait_s)


def _detail(folder: Path, entry_id: str) -> Path:
    return folder / ".notes" / LATER_DETAIL_DIR / f"{entry_id}.md"


def test_matched_line_becomes_entry_at_same_place_with_new_id(folder: Path) -> None:
    path = _seed(folder)
    entries = convert(_store(folder), [PARSER_ITEM], TODAY)
    assert [e.id for e in entries] == ["L10"]
    lines = path.read_text(encoding="utf-8").split("\n")
    assert lines[1] == "- L10 2026-03-02 [nit] Old parser note | done: parser fixed | src: .notes/later-detail/L10.md | from: proj"
    assert lines[2] == SEED.split("\n")[2]


def test_detail_file_holds_full_old_text_and_src_names_it(folder: Path) -> None:
    _seed(folder)
    entries = convert(_store(folder), [PARSER_ITEM], TODAY)
    assert _detail(folder, "L10").read_text(encoding="utf-8") == OLD_PARSER + "\n"
    assert entries[0].src == (".notes/later-detail/L10.md",)


@pytest.mark.parametrize(
    ("old", "expected"),
    [
        ("- old parser note from 2026-03-02 and 2026-04-01", "2026-03-02"),
        ("- old parser note dated 2026-02-30 then 2026-05-05", "2026-05-05"),
        ("- old parser note with no date", "2026-12-25"),
    ],
    ids=["first-iso-date", "skips-invalid-date", "no-date-is-today"],
)
def test_entry_date_is_first_iso_date_else_today(folder: Path, old: str, expected: str) -> None:
    _seed(folder, f"{old}\n")
    entries = convert(_store(folder), [PARSER_ITEM], TODAY)
    assert entries[0].date == expected


def test_faults_are_all_listed_and_nothing_is_written(folder: Path) -> None:
    path = _seed(folder, f"{OLD_PARSER}\n- dup line\n- dup line\n- bad kind line\n")
    before = path.read_bytes()
    items = [
        MapItem("- nothing here", "nit", "A", "a"),
        MapItem("- dup line", "nit", "B", "b"),
        MapItem("- bad kind line", "nope", "C", "c"),
        PARSER_ITEM,
    ]
    with pytest.raises(LaterError) as caught:
        convert(_store(folder), items, TODAY)
    message = str(caught.value)
    assert "3 fault(s)" in message
    assert "map item 1" in message and "hits no unparsed line" in message
    assert "map item 2" in message and "hits 2 lines" in message
    assert "map item 3" in message and "nope" in message
    assert path.read_bytes() == before
    assert not (folder / ".notes" / LATER_DETAIL_DIR).exists()


def test_unmapped_line_stays_byte_for_byte_and_is_reported(folder: Path) -> None:
    odd = "- keep  this\tline  "
    path = _seed(folder, f"{OLD_PARSER}\n{odd}\n")
    store = _store(folder)
    convert(store, [PARSER_ITEM], TODAY)
    assert odd in path.read_text(encoding="utf-8").split("\n")
    assert store.unparsed() == [odd]


def test_rerun_with_same_map_changes_nothing(folder: Path) -> None:
    path = _seed(folder)
    store = _store(folder)
    convert(store, [PARSER_ITEM], TODAY)
    after_first = path.read_bytes()
    assert convert(store, [PARSER_ITEM], TODAY) == []
    assert path.read_bytes() == after_first


def test_locked_folder_refuses_and_writes_nothing(folder: Path) -> None:
    path = _seed(folder)
    before = path.read_bytes()
    fd = os.open(folder / ".notes", os.O_RDONLY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        with pytest.raises(LaterLockError):
            convert(_store(folder, lock_wait_s=0.0), [PARSER_ITEM], TODAY)
    finally:
        os.close(fd)
    assert path.read_bytes() == before


def test_existing_detail_file_refuses_and_writes_nothing(folder: Path) -> None:
    path = _seed(folder)
    before = path.read_bytes()
    _detail(folder, "L10").parent.mkdir(parents=True)
    _detail(folder, "L10").write_text("kept from a closed entry\n", encoding="utf-8")
    with pytest.raises(LaterError, match="already exists"):
        convert(_store(folder), [PARSER_ITEM], TODAY)
    assert path.read_bytes() == before
    assert _detail(folder, "L10").read_text(encoding="utf-8") == "kept from a closed entry\n"


def test_problem_of_open_entry_refuses_and_writes_nothing(folder: Path) -> None:
    path = _seed(folder)
    before = path.read_bytes()
    same_problem = MapItem(match="- old parser note", kind="nit", problem="  OTHER ", done="fixed")
    with pytest.raises(LaterError, match="duplicate of later entry L9"):
        convert(_store(folder), [same_problem], TODAY)
    assert path.read_bytes() == before
    assert not _detail(folder, "L10").exists()


def test_leftover_identical_detail_file_lets_conversion_proceed(folder: Path) -> None:
    path = _seed(folder)
    _detail(folder, "L10").parent.mkdir(parents=True)
    _detail(folder, "L10").write_text(OLD_PARSER + "\n", encoding="utf-8")
    entries = convert(_store(folder), [PARSER_ITEM], TODAY)
    assert [e.id for e in entries] == ["L10"]
    assert _detail(folder, "L10").read_text(encoding="utf-8") == OLD_PARSER + "\n"
    assert "- L10 2026-03-02 [nit] Old parser note" in path.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "payload",
    [
        {"match": "- x", "kind": "nit", "problem": "p"},
        {"match": "- x", "kind": "nit", "problem": "p", "done": "d", "extra": "e"},
        {"match": "- x", "kind": "nit", "problem": "p", "done": 3},
        "not a list",
    ],
    ids=["missing-field", "extra-field", "non-string", "not-a-list"],
)
def test_load_map_refuses_bad_shape(folder: Path, payload: object) -> None:
    path = folder / "map.json"
    path.write_text(json.dumps([payload] if isinstance(payload, dict) else payload), encoding="utf-8")
    with pytest.raises(LaterError):
        load_map(path)


def test_cli_convert_prints_entry_and_detail_and_unparsed(folder: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = _seed(folder, f"{OLD_PARSER}\n- keep me\n")
    map_path = folder / "map.json"
    map_path.write_text(json.dumps([{"match": "- old parser note", "kind": "nit", "problem": "Old parser note", "done": "parser fixed"}]), encoding="utf-8")
    assert later.main(["convert", "--map", str(map_path), "--repo", str(folder)], {}, folder) == 0
    out = capsys.readouterr().out
    assert "detail: .notes/later-detail/L1.md" in out
    assert "unparsed: - keep me" in out
    assert "- L1 2026-03-02" in path.read_text(encoding="utf-8")
