"""The later file library: parse and render of entry lines, the locked LaterStore (add, extend, close, block) and main_checkout."""

import fcntl
import os
import subprocess
import tempfile
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from pipeline.later_file import LaterError, LaterLockError, LaterStore, main_checkout, parse_line, render_line

FULL = "- L42 2026-12-25 [change] Fix the thing | done: tests pass | src: a.md,b.md | from: claude-safe | blocked: waits for L7"
PLAIN = "- L3 2026-12-25 [nit] Small wording | done: wording fixed | from: claude-safe"
NOW = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)


@pytest.fixture
def folder() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


def _store(folder: Path, batch: str | None = None, **kwargs) -> LaterStore:
    kwargs.setdefault("clock", lambda: NOW)
    return LaterStore(folder / ".notes" / "later.md", "claude-safe", batch, **kwargs)


def _file(folder: Path) -> Path:
    return folder / ".notes" / "later.md"


@pytest.mark.parametrize("line", [FULL, PLAIN], ids=["with-src-and-blocked", "without-src-or-blocked"])
def test_render_of_parsed_entry_gives_same_line(line: str) -> None:
    entry = parse_line(line)
    assert entry is not None
    assert render_line(entry) == line


@pytest.mark.parametrize(
    "line",
    [
        "- L1 2026-12-25 [nit] No from field | done: x",
        "- L1 2026-12-25 [nit] Fields out of order | from: a | done: x",
        "- L1 2026-12-25 [nit] Empty src | done: x | src:  | from: a",
        "Free text line",
    ],
    ids=["no-from", "wrong-order", "empty-src", "free-text"],
)
def test_non_canonical_line_is_unparsed(line: str) -> None:
    assert parse_line(line) is None


def test_add_gives_next_id_and_id_is_not_reused_after_close(folder: Path) -> None:
    store = _store(folder)
    first = store.add("nit", "First item", "first done")
    second = store.add("nit", "Second item", "second done")
    assert (first.id, second.id) == ("L1", "L2")
    store.close("L2")
    assert store.add("nit", "Third item", "third done").id == "L3"


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ("", "L8"),
        ("<!-- next-id: L9 -->\n<!-- next-id: L12 -->\n", "L12"),
    ],
    ids=["missing-mark", "doubled-mark"],
)
def test_next_id_from_entries_or_marks(folder: Path, header: str, expected: str) -> None:
    _file(folder).parent.mkdir(parents=True)
    _file(folder).write_text(header + PLAIN.replace("L3", "L7") + "\n", encoding="utf-8")
    assert _store(folder).add("nit", "New item", "new done").id == expected


def test_mark_keeps_closed_number_when_file_is_missing_it(folder: Path) -> None:
    _file(folder).parent.mkdir(parents=True)
    _file(folder).write_text(PLAIN + "\n", encoding="utf-8")
    store = _store(folder)
    store.close("L3")
    assert store.add("nit", "After close", "done").id == "L4"


@pytest.mark.parametrize(
    ("kind", "problem", "done", "message"),
    [
        ("bogus", "A problem", "a done", "kind"),
        ("nit", "", "a done", "problem is empty"),
        ("nit", "x" * 201, "a done", "problem is longer"),
        ("nit", "A problem", "", "done is empty"),
        ("nit", "A problem", "y" * 201, "done is longer"),
        ("nit", "Two\nlines", "a done", "line break"),
        ("nit", "A | problem", "a done", "separator"),
        ("nit", "A problem", "done | more", "separator"),
        ("nit", "C1: DONE", "a done", "finished work"),
    ],
    ids=["kind", "empty-problem", "long-problem", "empty-done", "long-done", "line-break", "separator-problem", "separator-done", "finished-work"],
)
def test_add_refuses_bad_values(folder: Path, kind: str, problem: str, done: str, message: str) -> None:
    with pytest.raises(LaterError, match=message):
        _store(folder).add(kind, problem, done)
    assert not _file(folder).exists()


def test_add_refuses_duplicate_and_names_existing_id(folder: Path) -> None:
    store = _store(folder)
    store.add("nit", "Fix the  Thing", "done")
    with pytest.raises(LaterError, match="L1"):
        store.add("nit", "  fix THE thing", "other done")
    assert len(store.entries()) == 1


def test_add_or_extend_appends_src_and_adds_no_second_entry(folder: Path) -> None:
    store = _store(folder)
    store.add("nit", "Same problem", "done", src=["a.md"])
    extended = store.add_or_extend("nit", "same  PROBLEM", "done", src=["b.md"])
    assert extended.src == ("a.md", "b.md")
    entries = store.entries()
    assert [e.id for e in entries] == ["L1"]
    assert entries[0].src == ("a.md", "b.md")


def test_add_or_extend_flagged_says_new_then_extended(folder: Path) -> None:
    store = _store(folder)
    first, is_new = store.add_or_extend_flagged("nit", "Same problem", "done", src=["a.md"])
    again, is_new_again = store.add_or_extend_flagged("nit", "same  PROBLEM", "done", src=["b.md"])
    assert (is_new, is_new_again) == (True, False)
    assert (again.id, again.src) == (first.id, ("a.md", "b.md"))
    assert [e.id for e in store.entries()] == ["L1"]


def test_origin_is_project_or_project_at_batch(folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CS_LATER_BATCH", "from-env")
    assert _store(folder).add("nit", "Plain origin", "done").origin == "claude-safe"
    assert _store(folder / "b", batch="later-auto-3").add("nit", "Batch origin", "done").origin == "claude-safe@later-auto-3"


def test_unparsed_line_stays_byte_for_byte(folder: Path) -> None:
    odd = "* an old line   with  spaces | and a pipe"
    _file(folder).parent.mkdir(parents=True)
    _file(folder).write_text(f"{odd}\n{PLAIN}\n", encoding="utf-8")
    store = _store(folder)
    assert store.unparsed() == [odd]
    store.add("nit", "New item", "done")
    store.close("L3")
    store.block("L4", "held")
    assert odd + "\n" in _file(folder).read_text(encoding="utf-8")
    assert store.unparsed() == [odd]


def test_block_and_unblock(folder: Path) -> None:
    store = _store(folder)
    store.add("nit", "Held item", "done")
    store.add("nit", "Open item", "done")
    store.block("L1", "waits for review")
    assert [e.id for e in store.entries()] == ["L2"]
    assert [e.blocked for e in store.entries(include_blocked=True)] == ["waits for review", None]
    store.unblock("L1")
    assert [e.id for e in store.entries()] == ["L1", "L2"]
    assert store.entries()[0].blocked is None


@pytest.mark.parametrize("action", ["close", "block"])
def test_absent_id_raises_naming_the_id(folder: Path, action: str) -> None:
    store = _store(folder)
    store.add("nit", "Only item", "done")
    with pytest.raises(LaterError, match="L99"):
        if action == "close":
            store.close("L99")
        else:
            store.block("L99", "reason")


def test_two_threads_add_forty_entries_with_forty_ids(folder: Path) -> None:
    store = _store(folder)

    def worker(tag: str) -> None:
        for i in range(20):
            store.add("nit", f"Item {tag} {i}", "done")

    threads = [threading.Thread(target=worker, args=(t,)) for t in ("a", "b")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    entries = store.entries()
    assert len(entries) == 40
    assert len({e.id for e in entries}) == 40


def test_lock_held_past_wait_limit_raises_and_changes_nothing(folder: Path) -> None:
    store = _store(folder, lock_wait_s=0.1)
    _file(folder).parent.mkdir(parents=True)
    _file(folder).write_text(PLAIN + "\n", encoding="utf-8")
    holder = os.open(_file(folder).parent, os.O_RDONLY)
    try:
        fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
        before = _file(folder).read_text(encoding="utf-8")
        with pytest.raises(LaterLockError):
            store.add("nit", "Blocked add", "done")
        assert _file(folder).read_text(encoding="utf-8") == before
    finally:
        os.close(holder)


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def test_main_checkout_of_worktree_is_main_repo(folder: Path) -> None:
    main = folder / "main"
    main.mkdir()
    _git(main, "init", "-q")
    _git(main, "commit", "-q", "--allow-empty", "-m", "init")
    worktree = folder / "wt"
    _git(main, "worktree", "add", "-q", str(worktree))
    assert main_checkout(worktree) == main.resolve()
    assert main_checkout(main) == main.resolve()
