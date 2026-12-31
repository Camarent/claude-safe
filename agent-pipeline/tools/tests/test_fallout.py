"""Fallout list: the names and quoted texts a change removed that other tracked files still use."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import fallout
from tests.support.tmpdirs import tracked_mkdtemp

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
DEFINE, CALL = "def load_rows(): pass\n", "load_rows()\n"


class DeclaresTest(unittest.TestCase):
    def test_a_line_that_introduces_the_name_declares_it_in_any_language(self):
        for line in (
            "def load_rows(x):",
            "export function load_rows(",
            "func load_rows(",
            "static int *load_rows(void)",
            "load_rows = 3",
            "  load_rows: string;",
            "load_rows() {",
        ):
            with self.subTest(line=line):
                self.assertTrue(fallout.declares(line, "load_rows"))

    def test_a_line_that_uses_the_name_does_not(self):
        for line in (
            "x = load_rows(1)",
            "from a import load_rows",
            "return load_rows",
            "load_rows(1)",
            "if load_rows == 3:",
            "    load_rows,",
            " * rows that load_rows returns",
            "def load_rows_all():",
        ):
            with self.subTest(line=line):
                self.assertFalse(fallout.declares(line, "load_rows"))


class FalloutTest(unittest.TestCase):
    def _git(self, *args):
        return subprocess.run([*GIT, *args], cwd=self.root, check=True, capture_output=True, text=True).stdout.strip()

    def _write(self, files):
        for path, text in files.items():
            full = self.root / path
            full.parent.mkdir(parents=True, exist_ok=True)
            if text is None:
                full.unlink()
            else:
                full.write_text(text, encoding="utf-8")

    def _find(self, before, after, skipped=()):
        """-> {name: places} for the change from the files BEFORE to AFTER (None deletes) in a new repo; the change is not committed."""
        self.root = Path(tracked_mkdtemp())
        self._git("init", "-q")
        self._write(before)
        self._git("add", "-A")
        self._git("commit", "-q", "-m", "base")
        self._write(after)
        left = fallout.find([fallout.Tree("", str(self.root), self._git("rev-parse", "HEAD"))], lambda _tree, _paths: set(skipped))
        return {name: [f"{use.path}:{use.line}" for use in uses] for name, uses in left.items()}

    def test_a_renamed_function_still_called_elsewhere_is_listed_with_its_place(self):
        found = self._find({"src/a.go": "func loadRows() {}\n", "src/b.go": "\nx := loadRows()\n"}, {"src/a.go": "func readRows() {}\n"})
        self.assertEqual(found, {"loadRows": ["src/b.go:2"]})

    def test_a_word_that_left_a_set_is_found_where_the_set_is_still_used_with_it(self):
        old, new = 'type Tab = "scan" | "courses" | "review"\n', 'type Tab = "scan" | "goals" | "review"\ncourses = load()\n'
        uses = 'TABS = ["scan", "courses", "review"]\nclick("courses")\ncourses = 1\n'
        self.assertEqual(
            self._find({"src/tabs.ts": old, "tests/test_ui.py": uses}, {"src/tabs.ts": new}), {"courses": ["tests/test_ui.py:1", "tests/test_ui.py:2"]}
        )
        for why, test, now in (
            ("no use names the set", 'click("courses")\nx = ["scan", "courses"]\n', new),
            ("the set went away too", uses, "courses = load()\n"),
        ):
            with self.subTest(why=why):
                self.assertEqual(self._find({"src/tabs.ts": old, "tests/test_ui.py": test}, {"src/tabs.ts": now}), {})

    def test_a_selector_is_looked_for_by_its_name(self):
        found = self._find({"a.ts": 'const S = [".quiz-pin"]\n', "tests/test_a.py": 'find(".quiz-pin")\n'}, {"a.ts": ""})
        self.assertEqual(found, {"quiz-pin": ["tests/test_a.py:1"]})

    def test_a_class_among_others_in_one_text_is_found(self):
        found = self._find({"a.tsx": '<b class="chip quiz-open">\n', "a.css": ".quiz-open {}\n"}, {"a.tsx": '<b class="chip">\n'})
        self.assertEqual(found, {"quiz-open": ["a.css:1"]})

    def test_a_deleted_file_counts(self):
        self.assertEqual(self._find({"a.py": DEFINE, "b.py": CALL}, {"a.py": None}), {"load_rows": ["b.py:1"]})

    def test_no_false_alarm(self):
        many = {f"b{n}.py": 'y = "row_kind"\n' for n in range(16)}
        for why, before, after in (
            ("the name moved to another changed file", {"a.py": DEFINE, "b.py": CALL}, {"a.py": "", "new.py": DEFINE}),
            ("only a use of it went away", {"a.py": "x = load_rows()\n", "b.py": DEFINE, "c.py": CALL}, {"a.py": ""}),
            ("another file declares it too", {"a.py": DEFINE, "b.py": DEFINE + CALL}, {"a.py": ""}),
            ("a short or plain name", {"a.py": "def run(): pass\ndef parse(): pass\n", "b.py": "run()\nparse()\n"}, {"a.py": ""}),
            ("a one-word text", {"a.py": 'x = "learning"\nz = "learning"\n', "b.py": 'y = "learning"\n'}, {"a.py": ""}),
            ("the changed file still holds the name", {"a.py": 'x = "row_kind"\n', "tests/test_a.py": 'y = "row_kind"\n'}, {"a.py": "row_kind = 1\n"}),
            (
                "a kept source file writes the text",
                {"a.py": 'x = "row-kind"\n', "b.py": 'y = "row-kind"\n', "tests/test_a.py": 'z = "row-kind"\n'},
                {"a.py": ""},
            ),
            ("prose", {"a.py": 'x = "no such row"\n', "b.py": 'y = "no such row"\n'}, {"a.py": ""}),
            ("code in a text", {"a.py": 'x = f"{p.relative_to(q)}"\n', "b.py": "p.relative_to(q)\n"}, {"a.py": ""}),
            ("a relative import", {"a.ts": 'import x from "./ui/strings"\n', "b.ts": 'import y from "./ui/strings"\n'}, {"a.ts": ""}),
            ("data of a test", {"tests/test_a.py": 'x = "row-one"\n', "b.py": 'y = "row-one"\n'}, {"tests/test_a.py": ""}),
            ("a docs line", {"docs/a.md": "`row_one` holds it\n", "b.py": "x(row_one)\n"}, {"docs/a.md": ""}),
            ("part of a longer name", {"a.css": '"tab-one"\n', "b.css": '"tab-one-wide"\n'}, {"a.css": ""}),
            ("a word of the project", {"a.py": 'x = "row_kind"\n', **many}, {"a.py": ""}),
        ):
            with self.subTest(why=why):
                self.assertEqual(self._find(before, after), {})

    def test_a_skipped_file_is_not_listed_but_still_declares(self):
        self.assertEqual(self._find({"a.py": DEFINE, "b.py": CALL, "c.py": CALL}, {"a.py": ""}, ["b.py"]), {"load_rows": ["c.py:1"]})
        self.assertEqual(self._find({"a.py": DEFINE, "gen.py": DEFINE, "c.py": CALL}, {"a.py": ""}, ["gen.py"]), {})

    def test_the_message_names_each_place_until_a_reason_is_given(self):
        left = {"load_rows": [fallout.Use("b.py", 1, ""), fallout.Use("b.py", 9, ""), fallout.Use("c.py", 2, "")], "row_kind": [fallout.Use("d.py", 3, "")]}
        (message,) = fallout.problems(left, {"row_kind": "the old import still sends it"})
        self.assertIn("still used in: `load_rows` in b.py:1, c.py:2. Fix each place", message)
        self.assertNotIn("row_kind", message)
        self.assertEqual(fallout.problems(left, {"row_kind": "x", "load_rows": "y"}), [])

    def test_one_message_lists_every_name(self):
        left = {f"name_{n}": [fallout.Use("b.py", n, "")] for n in range(1, 21)}
        (message,) = fallout.problems(left, {})
        for name in left:
            self.assertIn(f"`{name}` in b.py:", message)

    def test_a_docs_line_that_still_names_it_does_not_keep_it(self):
        found = self._find({"a.py": DEFINE, "b.py": CALL}, {"a.py": "", "docs/a.md": "load_rows is gone\n"})
        self.assertEqual(found, {"load_rows": ["b.py:1"]})

    def test_a_git_failure_is_an_error_with_the_place(self):
        self._find({"a.py": DEFINE}, {})
        with self.assertRaisesRegex(RuntimeError, "git diff in"):
            fallout.find([fallout.Tree("", str(self.root), "no-such-commit")], lambda _tree, _paths: set())


if __name__ == "__main__":
    unittest.main()
