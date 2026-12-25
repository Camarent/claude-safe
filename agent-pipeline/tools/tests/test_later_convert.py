"""Conversion of old later-file lines through a map file: in-place entries with new ids, detail files, all-or-nothing faults, idempotent reruns, the store lock, and the cs-later convert command."""

import contextlib
import fcntl
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the tool lives one folder up
import later
from pipeline.configuration import LATER_DETAIL_DIR
from pipeline.later_convert import MapItem, convert, load_map
from pipeline.later_file import LaterError, LaterLockError, LaterStore

TODAY = date(2026, 12, 25)
OLD_PARSER = "- old parser note from 2026-03-02 about the parser"
SEED = f"<!-- next-id: L1 -->\n{OLD_PARSER}\n- L9 2026-12-25 [nit] Other | done: x | from: proj\n"
PARSER_ITEM = MapItem(match="- old parser note", kind="nit", problem="Old parser note", done="parser fixed")


def _seed(folder: Path, text: str = SEED) -> Path:
    path = folder / ".notes" / "later.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _store(folder: Path, lock_wait_s: float = 10.0) -> LaterStore:
    return LaterStore(folder / ".notes" / "later.md", "proj", lock_wait_s=lock_wait_s)


def _detail(folder: Path, entry_id: str) -> Path:
    return folder / ".notes" / LATER_DETAIL_DIR / f"{entry_id}.md"


class LaterConvertTest(unittest.TestCase):
    def setUp(self):
        self.folder = self._new_folder()

    def _new_folder(self) -> Path:
        return Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_matched_line_becomes_entry_at_same_place_with_new_id(self):
        path = _seed(self.folder)

        entries = convert(_store(self.folder), [PARSER_ITEM], TODAY)

        self.assertEqual([e.id for e in entries], ["L10"])
        lines = path.read_text(encoding="utf-8").split("\n")
        self.assertEqual(lines[1], "- L10 2026-03-02 [nit] Old parser note | done: parser fixed | src: .notes/later-detail/L10.md | from: proj")
        self.assertEqual(lines[2], SEED.split("\n")[2])

    def test_detail_file_holds_full_old_text_and_src_names_it(self):
        _seed(self.folder)

        entries = convert(_store(self.folder), [PARSER_ITEM], TODAY)

        self.assertEqual(_detail(self.folder, "L10").read_text(encoding="utf-8"), OLD_PARSER + "\n")
        self.assertEqual(entries[0].src, (".notes/later-detail/L10.md",))

    def test_entry_date_is_first_iso_date_else_today(self):
        cases = [
            ("first-iso-date", "- old parser note from 2026-03-02 and 2026-04-01", "2026-03-02"),
            ("skips-invalid-date", "- old parser note dated 2026-02-30 then 2026-05-05", "2026-05-05"),
            ("no-date-is-today", "- old parser note with no date", "2026-12-25"),
        ]
        for name, old, expected in cases:
            with self.subTest(name):
                folder = self._new_folder()
                _seed(folder, f"{old}\n")
                entries = convert(_store(folder), [PARSER_ITEM], TODAY)
                self.assertEqual(entries[0].date, expected)

    def test_faults_are_all_listed_and_nothing_is_written(self):
        path = _seed(self.folder, f"{OLD_PARSER}\n- dup line\n- dup line\n- bad kind line\n")
        before = path.read_bytes()
        items = [
            MapItem("- nothing here", "nit", "A", "a"),
            MapItem("- dup line", "nit", "B", "b"),
            MapItem("- bad kind line", "nope", "C", "c"),
            PARSER_ITEM,
        ]

        with self.assertRaises(LaterError) as caught:
            convert(_store(self.folder), items, TODAY)

        message = str(caught.exception)
        for part in ("3 fault(s)", "map item 1", "hits no unparsed line", "map item 2", "hits 2 lines", "map item 3", "nope"):
            self.assertIn(part, message)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse((self.folder / ".notes" / LATER_DETAIL_DIR).exists())

    def test_unmapped_line_stays_byte_for_byte_and_is_reported(self):
        odd = "- keep  this\tline  "
        path = _seed(self.folder, f"{OLD_PARSER}\n{odd}\n")
        store = _store(self.folder)

        convert(store, [PARSER_ITEM], TODAY)

        self.assertIn(odd, path.read_text(encoding="utf-8").split("\n"))
        self.assertEqual(store.unparsed(), [odd])

    def test_rerun_with_same_map_changes_nothing(self):
        path = _seed(self.folder)
        store = _store(self.folder)
        convert(store, [PARSER_ITEM], TODAY)
        after_first = path.read_bytes()

        self.assertEqual(convert(store, [PARSER_ITEM], TODAY), [])
        self.assertEqual(path.read_bytes(), after_first)

    def test_locked_folder_refuses_and_writes_nothing(self):
        path = _seed(self.folder)
        before = path.read_bytes()
        fd = os.open(self.folder / ".notes", os.O_RDONLY)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with self.assertRaises(LaterLockError):
                convert(_store(self.folder, lock_wait_s=0.0), [PARSER_ITEM], TODAY)
        finally:
            os.close(fd)
        self.assertEqual(path.read_bytes(), before)

    def test_existing_detail_file_refuses_and_writes_nothing(self):
        path = _seed(self.folder)
        before = path.read_bytes()
        _detail(self.folder, "L10").parent.mkdir(parents=True)
        _detail(self.folder, "L10").write_text("kept from a closed entry\n", encoding="utf-8")

        with self.assertRaisesRegex(LaterError, "already exists"):
            convert(_store(self.folder), [PARSER_ITEM], TODAY)

        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(_detail(self.folder, "L10").read_text(encoding="utf-8"), "kept from a closed entry\n")

    def test_problem_of_open_entry_refuses_and_writes_nothing(self):
        path = _seed(self.folder)
        before = path.read_bytes()
        same_problem = MapItem(match="- old parser note", kind="nit", problem="  OTHER ", done="fixed")

        with self.assertRaisesRegex(LaterError, "duplicate of later entry L9"):
            convert(_store(self.folder), [same_problem], TODAY)

        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(_detail(self.folder, "L10").exists())

    def test_leftover_identical_detail_file_lets_conversion_proceed(self):
        path = _seed(self.folder)
        _detail(self.folder, "L10").parent.mkdir(parents=True)
        _detail(self.folder, "L10").write_text(OLD_PARSER + "\n", encoding="utf-8")

        entries = convert(_store(self.folder), [PARSER_ITEM], TODAY)

        self.assertEqual([e.id for e in entries], ["L10"])
        self.assertEqual(_detail(self.folder, "L10").read_text(encoding="utf-8"), OLD_PARSER + "\n")
        self.assertIn("- L10 2026-03-02 [nit] Old parser note", path.read_text(encoding="utf-8"))

    def test_load_map_refuses_bad_shape(self):
        cases = [
            ("missing-field", {"match": "- x", "kind": "nit", "problem": "p"}),
            ("extra-field", {"match": "- x", "kind": "nit", "problem": "p", "done": "d", "extra": "e"}),
            ("non-string", {"match": "- x", "kind": "nit", "problem": "p", "done": 3}),
            ("not-a-list", "not a list"),
        ]
        path = self.folder / "map.json"
        for name, payload in cases:
            with self.subTest(name):
                path.write_text(json.dumps([payload] if isinstance(payload, dict) else payload), encoding="utf-8")
                with self.assertRaises(LaterError):
                    load_map(path)

    def test_cli_convert_prints_entry_and_detail_and_unparsed(self):
        path = _seed(self.folder, f"{OLD_PARSER}\n- keep me\n")
        map_path = self.folder / "map.json"
        map_path.write_text(json.dumps([{"match": "- old parser note", "kind": "nit", "problem": "Old parser note", "done": "parser fixed"}]), encoding="utf-8")
        captured = io.StringIO()

        with contextlib.redirect_stdout(captured):
            code = later.main(["convert", "--map", str(map_path), "--repo", str(self.folder)], {}, self.folder)

        self.assertEqual(code, 0)
        self.assertIn("detail: .notes/later-detail/L1.md", captured.getvalue())
        self.assertIn("unparsed: - keep me", captured.getvalue())
        self.assertIn("- L1 2026-03-02", path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
