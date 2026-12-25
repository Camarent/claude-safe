"""The backlog-loop batch folder: batch names, the feedback file of open entries, the batch prompt and the plan gaps."""

import sys
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline.backlog_batch import BacklogBatchError, add_gaps, batch_name, write_batch, write_feature_batch
from pipeline.backlog_file import BacklogStore, Entry, parse_line

FULL = "- L42 2026-12-25 [change] Fix the thing | done: tests pass | src: a.md,b.md | from: claude-safe | blocked: waits for L7"
PLAIN = "- L3 2026-12-25 [nit] Small wording | done: wording fixed | from: claude-safe"
OPEN = "- L5 2026-12-25 [bug] Crash on start | done: no crash | from: claude-safe"
UNPARSED = "- a hand written line the parser does not know"
FEATURE = "- L9 2026-12-25 [feature] Queue the loop feature | done: the feature runs from its brief | src: briefs/feature.md | from: claude-safe"
BRIEF_TEXT = "# Feature brief\r\n\nBuild the loop queue.\n"
NOW = datetime(2026, 12, 25, 10, 0, 5, tzinfo=UTC)
BASE_NAME = "backlog-auto-20261225-100005"


def _entry(line: str) -> Entry:
    """Parse a line that must be an entry: the tests only pass lines the parser knows."""
    entry = parse_line(line)
    assert entry is not None, line
    return entry


def _entries(tmp_path: Path, lines: list[str]) -> BacklogStore:
    notes = tmp_path / ".notes" / "backlog.md"
    notes.parent.mkdir(parents=True)
    notes.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return BacklogStore(notes, "claude-safe")


def _feedback(folder: Path) -> list[str]:
    return (folder / "feedback" / "entries.md").read_text(encoding="utf-8").splitlines()


class BacklogBatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.folder = self.tmp_path / "batch"

    def test_batch_name_gives_prefix_date_and_time(self):
        self.assertEqual(batch_name(NOW), BASE_NAME)

    def test_batch_name_suffixes_a_taken_name(self):
        self.assertEqual(batch_name(NOW, taken={BASE_NAME}), f"{BASE_NAME}-2")

    def test_batch_name_skips_every_taken_suffix(self):
        self.assertEqual(batch_name(NOW, taken={BASE_NAME, f"{BASE_NAME}-2"}), f"{BASE_NAME}-3")

    def test_write_batch_keeps_each_open_entry_line_unchanged(self):
        write_batch(self.folder, [_entry(PLAIN), _entry(OPEN)])

        self.assertEqual(_feedback(self.folder), [PLAIN, OPEN])

    def test_write_batch_prompt_cites_entries_file_and_rules(self):
        write_batch(self.folder, [_entry(PLAIN)])

        prompt = (self.folder / "prompt.md").read_text(encoding="utf-8")
        for part in ("feedback/entries.md", "Read each src file", "done sentence", "cs-backlog add"):
            self.assertIn(part, prompt)

    def test_write_batch_leaves_out_blocked_entries_and_unparsed_lines(self):
        store = _entries(self.tmp_path, [FULL, PLAIN, UNPARSED])

        write_batch(self.folder, store.entries(include_blocked=True))

        self.assertEqual(_feedback(self.folder), [PLAIN])

    def test_add_gaps_appends_the_gaps_under_one_heading(self):
        write_batch(self.folder, [_entry(PLAIN)])
        (self.folder / "GAPS.md").write_text("- the plan misses the lock test\n", encoding="utf-8")

        add_gaps(self.folder)

        prompt = (self.folder / "prompt.md").read_text(encoding="utf-8")
        self.assertEqual(prompt.count("## Gaps from the plan run"), 1)
        self.assertTrue(prompt.endswith("## Gaps from the plan run\n\n- the plan misses the lock test\n"))

    def test_add_gaps_twice_with_the_same_gaps_changes_nothing(self):
        write_batch(self.folder, [_entry(PLAIN)])
        (self.folder / "GAPS.md").write_text("- the plan misses the lock test\n", encoding="utf-8")
        add_gaps(self.folder)
        once = (self.folder / "prompt.md").read_text(encoding="utf-8")

        add_gaps(self.folder)

        self.assertEqual((self.folder / "prompt.md").read_text(encoding="utf-8"), once)

    def test_add_gaps_without_a_gaps_file_names_the_file(self):
        write_batch(self.folder, [_entry(PLAIN)])

        with self.assertRaisesRegex(BacklogBatchError, "GAPS.md"):
            add_gaps(self.folder)

    def _feature_batch(self) -> Path:
        brief = self.tmp_path / "briefs" / "feature.md"
        brief.parent.mkdir(parents=True)
        brief.write_bytes(BRIEF_TEXT.encode("utf-8"))
        write_feature_batch(self.folder, _entry(FEATURE), brief)
        return brief

    def test_c1_feature_prompt_is_the_brief_bytes_and_brief_is_unchanged(self):
        brief = self._feature_batch()

        self.assertEqual((self.folder / "prompt.md").read_bytes(), BRIEF_TEXT.encode("utf-8"))
        self.assertEqual(brief.read_bytes(), BRIEF_TEXT.encode("utf-8"))

    def test_c2_feature_feedback_holds_the_rendered_line_of_the_entry(self):
        self._feature_batch()

        self.assertEqual(_feedback(self.folder), [FEATURE])

    def test_c3_add_gaps_on_feature_batch_changes_the_copy_only_and_twice_changes_nothing(self):
        brief = self._feature_batch()
        (self.folder / "GAPS.md").write_text("- the brief misses the lock test\n", encoding="utf-8")

        add_gaps(self.folder)
        once = (self.folder / "prompt.md").read_bytes()
        add_gaps(self.folder)

        self.assertIn(b"Build the loop queue.", once)
        self.assertIn(b"- the brief misses the lock test", once)
        self.assertEqual((self.folder / "prompt.md").read_bytes(), once)
        self.assertEqual(brief.read_bytes(), BRIEF_TEXT.encode("utf-8"))

    def test_c4_unreadable_brief_raises_naming_the_path(self):
        missing = self.tmp_path / "briefs" / "missing.md"

        with self.assertRaisesRegex(BacklogBatchError, "missing.md"):
            write_feature_batch(self.folder, _entry(FEATURE), missing)


if __name__ == "__main__":
    unittest.main()
