"""Conversion of old backlog-file lines through a map file: in-place entries with new ids, detail files, all-or-nothing faults, idempotent reruns, the store lock, and the cs-backlog convert command."""

import fcntl
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the tool lives one folder up
import cs_backlog
from pipeline.backlog_convert import MapItem, convert, load_map
from pipeline.backlog_file import BacklogError, BacklogLockError, BacklogStore
from pipeline.configuration import BACKLOG_DETAIL_DIR
from tests.support.tmpdirs import tracked_mkdtemp

TODAY = date(2026, 12, 25)
OLD_PARSER = "- old parser note from 2026-03-02 about the parser"
SEED = f"<!-- next-id: L1 -->\n{OLD_PARSER}\n- L9 2026-12-25 [nit] Other | done: x | from: proj\n"
PARSER_ITEM = MapItem(match="- old parser note", kind="nit", problem="Old parser note", done="parser fixed")


def _seed(folder: Path, text: str = SEED) -> Path:
    path = folder / ".notes" / "backlog.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _store(folder: Path, lock_wait_s: float = 10.0) -> BacklogStore:
    return BacklogStore(folder / ".notes" / "backlog.md", "proj", lock_wait_s=lock_wait_s)


def _detail(folder: Path, entry_id: str) -> Path:
    return folder / ".notes" / BACKLOG_DETAIL_DIR / f"{entry_id}.md"


class TestBacklogConvert(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(tracked_mkdtemp()).resolve()
        self.out = io.StringIO()
        self.err = io.StringIO()
        self.enterContext(redirect_stdout(self.out))
        self.enterContext(redirect_stderr(self.err))

    def readouterr(self) -> SimpleNamespace:
        """What was printed since the last call; the buffers are cleared."""
        captured = SimpleNamespace(out=self.out.getvalue(), err=self.err.getvalue())
        self.out.seek(0)
        self.out.truncate()
        self.err.seek(0)
        self.err.truncate()
        return captured

    def test_matched_line_becomes_entry_at_same_place_with_new_id(self) -> None:
        path = _seed(self.folder)
        entries = convert(_store(self.folder), [PARSER_ITEM], TODAY)
        assert [e.id for e in entries] == ["L10"]
        lines = path.read_text(encoding="utf-8").split("\n")
        assert lines[1] == "- L10 2026-03-02 [nit] Old parser note | done: parser fixed | src: .notes/backlog-detail/L10.md | from: proj"
        assert lines[2] == SEED.split("\n")[2]

    def test_detail_file_holds_full_old_text_and_src_names_it(self) -> None:
        _seed(self.folder)
        entries = convert(_store(self.folder), [PARSER_ITEM], TODAY)
        assert _detail(self.folder, "L10").read_text(encoding="utf-8") == OLD_PARSER + "\n"
        assert entries[0].src == (".notes/backlog-detail/L10.md",)

    def test_entry_date_is_first_iso_date(self) -> None:
        _seed(self.folder, "- old parser note from 2026-03-02 and 2026-04-01\n")
        entries = convert(_store(self.folder), [PARSER_ITEM], TODAY)
        assert entries[0].date == "2026-03-02"

    def test_entry_date_is_first_iso_date_skips_invalid_date(self) -> None:
        _seed(self.folder, "- old parser note dated 2026-02-30 then 2026-05-05\n")
        entries = convert(_store(self.folder), [PARSER_ITEM], TODAY)
        assert entries[0].date == "2026-05-05"

    def test_entry_date_is_first_iso_date_no_date_is_today(self) -> None:
        _seed(self.folder, "- old parser note with no date\n")
        entries = convert(_store(self.folder), [PARSER_ITEM], TODAY)
        assert entries[0].date == "2026-12-25"

    def test_faults_are_all_listed_and_nothing_is_written(self) -> None:
        path = _seed(self.folder, f"{OLD_PARSER}\n- dup line\n- dup line\n- bad kind line\n")
        before = path.read_bytes()
        items = [
            MapItem("- nothing here", "nit", "A", "a"),
            MapItem("- dup line", "nit", "B", "b"),
            MapItem("- bad kind line", "nope", "C", "c"),
            PARSER_ITEM,
        ]
        with self.assertRaises(BacklogError) as caught:
            convert(_store(self.folder), items, TODAY)
        message = str(caught.exception)
        assert "3 fault(s)" in message
        assert "map item 1" in message and "hits no unparsed line" in message
        assert "map item 2" in message and "hits 2 lines" in message
        assert "map item 3" in message and "nope" in message
        assert path.read_bytes() == before
        assert not (self.folder / ".notes" / BACKLOG_DETAIL_DIR).exists()

    def test_unmapped_line_stays_byte_for_byte_and_is_reported(self) -> None:
        odd = "- keep  this\tline  "
        path = _seed(self.folder, f"{OLD_PARSER}\n{odd}\n")
        store = _store(self.folder)
        convert(store, [PARSER_ITEM], TODAY)
        assert odd in path.read_text(encoding="utf-8").split("\n")
        assert store.unparsed() == [odd]

    def test_rerun_with_same_map_changes_nothing(self) -> None:
        path = _seed(self.folder)
        store = _store(self.folder)
        convert(store, [PARSER_ITEM], TODAY)
        after_first = path.read_bytes()
        assert convert(store, [PARSER_ITEM], TODAY) == []
        assert path.read_bytes() == after_first

    def test_locked_folder_refuses_and_writes_nothing(self) -> None:
        path = _seed(self.folder)
        before = path.read_bytes()
        fd = os.open(self.folder / ".notes", os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with self.assertRaises(BacklogLockError):
                convert(_store(self.folder, lock_wait_s=0.0), [PARSER_ITEM], TODAY)
        finally:
            os.close(fd)
        assert path.read_bytes() == before

    def test_existing_detail_file_refuses_and_writes_nothing(self) -> None:
        path = _seed(self.folder)
        before = path.read_bytes()
        _detail(self.folder, "L10").parent.mkdir(parents=True)
        _detail(self.folder, "L10").write_text("kept from a closed entry\n", encoding="utf-8")
        with self.assertRaisesRegex(BacklogError, "already exists"):
            convert(_store(self.folder), [PARSER_ITEM], TODAY)
        assert path.read_bytes() == before
        assert _detail(self.folder, "L10").read_text(encoding="utf-8") == "kept from a closed entry\n"

    def test_problem_of_open_entry_refuses_and_writes_nothing(self) -> None:
        path = _seed(self.folder)
        before = path.read_bytes()
        same_problem = MapItem(match="- old parser note", kind="nit", problem="  OTHER ", done="fixed")
        with self.assertRaisesRegex(BacklogError, "duplicate of backlog entry L9"):
            convert(_store(self.folder), [same_problem], TODAY)
        assert path.read_bytes() == before
        assert not _detail(self.folder, "L10").exists()

    def test_leftover_identical_detail_file_lets_conversion_proceed(self) -> None:
        path = _seed(self.folder)
        _detail(self.folder, "L10").parent.mkdir(parents=True)
        _detail(self.folder, "L10").write_text(OLD_PARSER + "\n", encoding="utf-8")
        entries = convert(_store(self.folder), [PARSER_ITEM], TODAY)
        assert [e.id for e in entries] == ["L10"]
        assert _detail(self.folder, "L10").read_text(encoding="utf-8") == OLD_PARSER + "\n"
        assert "- L10 2026-03-02 [nit] Old parser note" in path.read_text(encoding="utf-8")

    def _assert_refused(self, payload: object) -> None:
        path = self.folder / "map.json"
        path.write_text(json.dumps([payload] if isinstance(payload, dict) else payload), encoding="utf-8")
        with self.assertRaises(BacklogError):
            load_map(path)

    def test_load_map_refuses_bad_shape_missing_field(self) -> None:
        self._assert_refused({"match": "- x", "kind": "nit", "problem": "p"})

    def test_load_map_refuses_bad_shape_extra_field(self) -> None:
        self._assert_refused({"match": "- x", "kind": "nit", "problem": "p", "done": "d", "extra": "e"})

    def test_load_map_refuses_bad_shape_non_string(self) -> None:
        self._assert_refused({"match": "- x", "kind": "nit", "problem": "p", "done": 3})

    def test_load_map_refuses_bad_shape_not_a_list(self) -> None:
        self._assert_refused("not a list")

    def test_cli_convert_prints_entry_and_detail_and_unparsed(self) -> None:
        path = _seed(self.folder, f"{OLD_PARSER}\n- keep me\n")
        map_path = self.folder / "map.json"
        map_path.write_text(json.dumps([{"match": "- old parser note", "kind": "nit", "problem": "Old parser note", "done": "parser fixed"}]), encoding="utf-8")
        assert cs_backlog.main(["convert", "--map", str(map_path), "--repo", str(self.folder)], {}, self.folder) == 0
        out = self.readouterr().out
        assert "detail: .notes/backlog-detail/L1.md" in out
        assert "unparsed: - keep me" in out
        assert "- L1 2026-03-02" in path.read_text(encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
