"""The later-loop batch folder: batch names, the feedback file of open entries, the batch prompt and the plan gaps."""

import tempfile
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pipeline.later_batch import LaterBatchError, add_gaps, batch_name, write_batch
from pipeline.later_file import Entry, LaterStore, parse_line

FULL = "- L42 2026-12-25 [change] Fix the thing | done: tests pass | src: a.md,b.md | from: claude-safe | blocked: waits for L7"
PLAIN = "- L3 2026-12-25 [nit] Small wording | done: wording fixed | from: claude-safe"
OPEN = "- L5 2026-12-25 [bug] Crash on start | done: no crash | from: claude-safe"
UNPARSED = "- a hand written line the parser does not know"
NOW = datetime(2026, 12, 25, 10, 0, 5, tzinfo=UTC)
BASE_NAME = "later-auto-20261225-100005"


@pytest.fixture
def tmp_path() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


def _entry(line: str) -> Entry:
    """Parse a line that must be an entry: the tests only pass lines the parser knows."""
    entry = parse_line(line)
    assert entry is not None, line
    return entry


def _entries(tmp_path: Path, lines: list[str]) -> LaterStore:
    notes = tmp_path / ".notes" / "later.md"
    notes.parent.mkdir(parents=True)
    notes.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return LaterStore(notes, "claude-safe")


def _feedback(folder: Path) -> list[str]:
    return (folder / "feedback" / "entries.md").read_text(encoding="utf-8").splitlines()


def test_batch_name_gives_prefix_date_and_time() -> None:
    assert batch_name(NOW) == BASE_NAME


def test_batch_name_suffixes_a_taken_name() -> None:
    assert batch_name(NOW, taken={BASE_NAME}) == f"{BASE_NAME}-2"


def test_batch_name_skips_every_taken_suffix() -> None:
    assert batch_name(NOW, taken={BASE_NAME, f"{BASE_NAME}-2"}) == f"{BASE_NAME}-3"


def test_write_batch_keeps_each_open_entry_line_unchanged(tmp_path: Path) -> None:
    folder = tmp_path / "batch"
    entries = [_entry(PLAIN), _entry(OPEN)]

    write_batch(folder, entries)

    assert _feedback(folder) == [PLAIN, OPEN]


def test_write_batch_prompt_cites_entries_file_and_rules(tmp_path: Path) -> None:
    folder = tmp_path / "batch"

    write_batch(folder, [_entry(PLAIN)])

    prompt = (folder / "prompt.md").read_text(encoding="utf-8")
    assert "feedback/entries.md" in prompt
    assert "Read each src file" in prompt
    assert "done sentence" in prompt
    assert "cs-later add" in prompt


def test_write_batch_leaves_out_blocked_entries_and_unparsed_lines(tmp_path: Path) -> None:
    folder = tmp_path / "batch"
    store = _entries(tmp_path, [FULL, PLAIN, UNPARSED])

    write_batch(folder, store.entries(include_blocked=True))

    assert _feedback(folder) == [PLAIN]


def test_add_gaps_appends_the_gaps_under_one_heading(tmp_path: Path) -> None:
    folder = tmp_path / "batch"
    write_batch(folder, [_entry(PLAIN)])
    (folder / "GAPS.md").write_text("- the plan misses the lock test\n", encoding="utf-8")

    add_gaps(folder)

    prompt = (folder / "prompt.md").read_text(encoding="utf-8")
    assert prompt.count("## Gaps from the plan run") == 1
    assert prompt.endswith("## Gaps from the plan run\n\n- the plan misses the lock test\n")


def test_add_gaps_twice_with_the_same_gaps_changes_nothing(tmp_path: Path) -> None:
    folder = tmp_path / "batch"
    write_batch(folder, [_entry(PLAIN)])
    (folder / "GAPS.md").write_text("- the plan misses the lock test\n", encoding="utf-8")
    add_gaps(folder)
    once = (folder / "prompt.md").read_text(encoding="utf-8")

    add_gaps(folder)

    assert (folder / "prompt.md").read_text(encoding="utf-8") == once


def test_add_gaps_without_a_gaps_file_names_the_file(tmp_path: Path) -> None:
    folder = tmp_path / "batch"
    write_batch(folder, [_entry(PLAIN)])

    with pytest.raises(LaterBatchError, match="GAPS.md"):
        add_gaps(folder)
