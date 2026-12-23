"""Tests for inventory_candidates: the ast decision-candidate list, one kind per case."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from inventory_candidates import find_candidates, main

REGEX_SOURCE = """import re

def scan(text):
    re.compile("a")
    re.match("a", text)
    re.search("a", text)
    re.fullmatch("a", text)
    re.findall("a", text)
    re.finditer("a", text)
    re.sub("a", "b", text)
"""


class InventoryCandidatesTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def _file(self, name: str, text: str) -> Path:
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path

    def _kinds(self, text: str) -> list[tuple[int, str, str]]:
        return [(c.line, c.symbol, c.kind) for c in find_candidates(text, "sample.py")]

    def test_regex_calls_are_regex_candidates(self) -> None:
        found = self._kinds(REGEX_SOURCE)
        self.assertEqual([line for line, _, _ in found], [4, 5, 6, 7, 8, 9, 10])
        self.assertEqual({(symbol, kind) for _, symbol, kind in found}, {("scan", "regex")})

    def test_string_comparisons_and_affix_calls_are_string_candidates(self) -> None:
        text = 'def check(x):\n    a = x == "a"\n    b = x != "b"\n    c = "c" in x\n    d = x.startswith("p")\n    e = x.endswith("s")\n'
        found = self._kinds(text)
        self.assertEqual([(line, kind) for line, _, kind in found], [(2, "string"), (3, "string"), (4, "string"), (5, "string"), (6, "string")])

    def test_reversed_loop_and_last_item_index_are_order_candidates(self) -> None:
        text = "def pick(items):\n    for item in reversed(items):\n        pass\n    for item in items[::-1]:\n        pass\n    return items[-1]\n"
        found = self._kinds(text)
        self.assertEqual(found, [(2, "pick", "order"), (4, "pick", "order"), (6, "pick", "order")])

    def test_int_comparisons_and_plain_indexing_give_nothing(self) -> None:
        text = (
            "def decoy(n, items):\n    if n == 3:\n        pass\n    if n in (1, 2):\n        pass\n    for item in items:\n        pass\n    return items[0]\n"
        )
        self.assertEqual(self._kinds(text), [])

    def test_symbol_is_enclosing_class_and_method_or_module(self) -> None:
        text = 'import re\nre.compile("top")\n\nclass Router:\n    def route(self, text):\n        return re.match("a", text)\n'
        self.assertEqual(self._kinds(text), [(2, "<module>", "regex"), (6, "Router.route", "regex")])

    def test_main_prints_one_line_per_candidate(self) -> None:
        path = self._file("sample.py", REGEX_SOURCE)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            status = main([str(path)])
        self.assertEqual(status, 0)
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 7)
        self.assertEqual(lines[0], f"{path}:4 scan regex")

    def test_parse_error_exits_1_and_names_the_file(self) -> None:
        broken = self._file("broken.py", "def oops(:\n    pass\n")
        err = io.StringIO()
        out = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            status = main([str(broken)])
        self.assertEqual(status, 1)
        self.assertIn(f"{broken}: does not parse", err.getvalue())
        self.assertEqual(out.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
