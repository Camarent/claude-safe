"""Per-file test pass guard: the frozen test-file manifest and the batch fragment format."""

import re
import shutil
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
MANIFEST = REPO_ROOT / "docs" / "inventory" / "test-pass" / "batches.md"
FRAGMENT_DIR = REPO_ROOT / "docs" / "inventory" / "test-pass"
VERDICTS = ("keep", "change", "merge", "delete")
BATCH_COUNT = 17
_HEADING = re.compile(r"^## batch (\d{2})$")


def _manifest_batches(manifest_text: str) -> dict[str, list[str]]:
    """Map batch number (two digits) to the manifest paths listed under its heading."""
    batches: dict[str, list[str]] = {}
    current = None
    for line in manifest_text.splitlines():
        heading = _HEADING.match(line)
        if heading:
            current = heading.group(1)
            batches[current] = []
        elif line.startswith("- ") and current is not None:
            batches[current].append(line[2:].strip())
    return batches


def _fragment_rows(text: str) -> tuple[list[list[str]], list[str]]:
    """Return table rows (cells, stripped) and problems for lines that are not valid rows."""
    rows: list[list[str]] = []
    problems: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [cell.strip() for cell in stripped.strip("|").split("|")]
        if cells[0] == "path" or set(cells[0]) <= set("-: "):
            continue
        if len(cells) != 4:
            problems.append(f"row does not have 4 cells: {stripped}")
            continue
        rows.append(cells)
    return rows, problems


def check_fragment(batch_no: str, text: str, manifest_text: str) -> list[str]:
    """Return the problems of one batch fragment against the manifest; empty list when it is valid."""
    expected = _manifest_batches(manifest_text).get(batch_no)
    if expected is None:
        return [f"batch {batch_no} has no heading in the manifest"]
    rows, problems = _fragment_rows(text)
    seen: set[str] = set()
    for path, verdict, reason in (row[:3] for row in rows):
        if path in seen:
            problems.append(f"{path}: row appears twice")
        seen.add(path)
        if path not in expected:
            problems.append(f"{path}: not a file of batch {batch_no}")
        if verdict not in VERDICTS:
            problems.append(f"{path}: verdict {verdict!r} is not one of {', '.join(VERDICTS)}")
        if not reason:
            problems.append(f"{path}: reason is empty")
    for path in expected:
        if path not in seen:
            problems.append(f"{path}: no row in batch {batch_no}")
    return problems


def fragment_problems(fragment_dir: Path, manifest_text: str) -> list[str]:
    """Return the problems of the fragment set: a missing batch file, or a batch file failing check_fragment."""
    problems: list[str] = []
    for number in range(1, BATCH_COUNT + 1):
        batch_no = f"{number:02d}"
        fragment = fragment_dir / f"batch-{batch_no}.md"
        if not fragment.is_file():
            problems.append(f"batch {batch_no}: fragment missing")
            continue
        for problem in check_fragment(batch_no, fragment.read_text(encoding="utf-8"), manifest_text):
            problems.append(f"batch {batch_no}: {problem}")
    return problems


class ManifestTest(unittest.TestCase):
    def test_manifest_has_17_batches_undecided_free(self):
        batches = _manifest_batches(MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(len(batches), BATCH_COUNT)
        listed = [path for paths in batches.values() for path in paths]
        self.assertEqual(len(listed), len(set(listed)), "a path is listed twice")

    def test_existing_fragments_pass_the_check(self):
        manifest_text = MANIFEST.read_text(encoding="utf-8")
        for fragment in sorted(FRAGMENT_DIR.glob("batch-*.md")):
            batch_no = fragment.stem.split("-")[1]
            with self.subTest(fragment=fragment.name):
                self.assertEqual(check_fragment(batch_no, fragment.read_text(encoding="utf-8"), manifest_text), [])


class FragmentSetTest(unittest.TestCase):
    def test_all_fragments_present(self):
        manifest_text = MANIFEST.read_text(encoding="utf-8")
        self.assertEqual(fragment_problems(FRAGMENT_DIR, manifest_text), [])

    def test_decoy_missing_fragment_is_flagged(self):
        manifest_text = MANIFEST.read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as scratch:
            copy_dir = Path(scratch)
            for fragment in FRAGMENT_DIR.glob("batch-*.md"):
                if fragment.name != "batch-05.md":
                    shutil.copy(fragment, copy_dir / fragment.name)
            problems = fragment_problems(copy_dir, manifest_text)
        self.assertEqual(problems, ["batch 05: fragment missing"])


class FragmentGuardTest(unittest.TestCase):
    MANIFEST_TEXT = "\n".join(
        [
            "# Manifest",
            "## batch 01",
            "- a/test_a.py",
            "- a/test_b.py",
            "## batch 02",
            "- c/test_c.py",
        ]
    )

    def _table(self, *rows: str) -> str:
        return "\n".join(["| path | verdict | reason | tests-checked |", "| --- | --- | --- | --- |", *rows])

    def test_undecided_row_flagged_missing_row(self):
        text = self._table("| a/test_a.py | keep | pins the parser | 3 |")
        problems = check_fragment("01", text, self.MANIFEST_TEXT)
        self.assertTrue(any("a/test_b.py: no row" in p for p in problems), problems)

    def test_undecided_row_flagged_unknown_verdict(self):
        text = self._table(
            "| a/test_a.py | keep | pins the parser | 3 |",
            "| a/test_b.py | maybe | unclear | 1 |",
        )
        problems = check_fragment("01", text, self.MANIFEST_TEXT)
        self.assertTrue(any("'maybe'" in p for p in problems), problems)

    def test_undecided_row_flagged_empty_reason(self):
        text = self._table(
            "| a/test_a.py | keep | pins the parser | 3 |",
            "| a/test_b.py | delete |  | 1 |",
        )
        problems = check_fragment("01", text, self.MANIFEST_TEXT)
        self.assertTrue(any("reason is empty" in p for p in problems), problems)

    def test_undecided_row_flagged_duplicate_row(self):
        text = self._table(
            "| a/test_a.py | keep | pins the parser | 3 |",
            "| a/test_a.py | keep | pins the parser | 3 |",
            "| a/test_b.py | keep | pins the lexer | 2 |",
        )
        problems = check_fragment("01", text, self.MANIFEST_TEXT)
        self.assertTrue(any("appears twice" in p for p in problems), problems)

    def test_undecided_row_flagged_file_outside_batch(self):
        text = self._table(
            "| a/test_a.py | keep | pins the parser | 3 |",
            "| a/test_b.py | keep | pins the lexer | 2 |",
            "| c/test_c.py | keep | wrong batch | 1 |",
        )
        problems = check_fragment("01", text, self.MANIFEST_TEXT)
        self.assertTrue(any("c/test_c.py: not a file of batch 01" in p for p in problems), problems)

    def test_undecided_correct_fragment_has_no_problems(self):
        text = self._table(
            "| a/test_a.py | keep | pins the parser | 3 |",
            "| a/test_b.py | delete | duplicates test_a | 0 |",
        )
        self.assertEqual(check_fragment("01", text, self.MANIFEST_TEXT), [])

    def test_check_fragment_is_module_level_and_callable(self):
        self.assertTrue(callable(check_fragment))
        self.assertEqual(check_fragment.__module__, __name__)
