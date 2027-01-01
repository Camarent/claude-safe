"""The backlog file library: parse and render of entry lines, the locked BacklogStore (add, extend, close, block) and main_checkout."""

import ast
import fcntl
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline.backlog_file import BacklogError, BacklogLockError, BacklogStore, backlog_store, main_checkout, parse_line, render_line
from pipeline.configuration import ENV_BACKLOG_BATCH

FULL = "- L42 2026-12-25 [change] Fix the thing | done: tests pass | src: a.md,b.md | from: claude-safe | blocked: waits for L7"
PLAIN = "- L3 2026-12-25 [nit] Small wording | done: wording fixed | from: claude-safe"
NOW = datetime(2026, 12, 25, 10, 0, tzinfo=UTC)


def _store(folder: Path, batch: str | None = None, **kwargs) -> BacklogStore:
    kwargs.setdefault("clock", lambda: NOW)
    return BacklogStore(folder / ".notes" / "backlog.md", "claude-safe", batch, **kwargs)


def _file(folder: Path) -> Path:
    return folder / ".notes" / "backlog.md"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


class BacklogFileTest(unittest.TestCase):
    def setUp(self):
        self.folder = self._new_folder()

    def _new_folder(self) -> Path:
        return Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_render_of_parsed_entry_gives_same_line(self):
        for name, line in (("with-src-and-blocked", FULL), ("without-src-or-blocked", PLAIN)):
            with self.subTest(name):
                entry = parse_line(line)
                assert entry is not None
                self.assertEqual(render_line(entry), line)

    def test_non_canonical_line_is_unparsed(self):
        cases = [
            ("no-from", "- L1 2026-12-25 [nit] No from field | done: x"),
            ("wrong-order", "- L1 2026-12-25 [nit] Fields out of order | from: a | done: x"),
            ("empty-src", "- L1 2026-12-25 [nit] Empty src | done: x | src:  | from: a"),
            ("free-text", "Free text line"),
        ]
        for name, line in cases:
            with self.subTest(name):
                self.assertIsNone(parse_line(line))

    def test_add_gives_next_id_and_id_is_not_reused_after_close(self):
        store = _store(self.folder)
        first = store.add("nit", "First item", "first done")
        second = store.add("nit", "Second item", "second done")
        self.assertEqual((first.id, second.id), ("L1", "L2"))
        store.close("L2")
        self.assertEqual(store.add("nit", "Third item", "third done").id, "L3")

    def test_next_id_from_entries_or_marks(self):
        cases = [("missing-mark", "", "L8"), ("doubled-mark", "<!-- next-id: L9 -->\n<!-- next-id: L12 -->\n", "L12")]
        for name, header, expected in cases:
            with self.subTest(name):
                folder = self._new_folder()
                _file(folder).parent.mkdir(parents=True)
                _file(folder).write_text(header + PLAIN.replace("L3", "L7") + "\n", encoding="utf-8")
                self.assertEqual(_store(folder).add("nit", "New item", "new done").id, expected)

    def test_mark_keeps_closed_number_when_file_is_missing_it(self):
        _file(self.folder).parent.mkdir(parents=True)
        _file(self.folder).write_text(PLAIN + "\n", encoding="utf-8")
        store = _store(self.folder)
        store.close("L3")
        self.assertEqual(store.add("nit", "After close", "done").id, "L4")

    def test_add_refuses_bad_values(self):
        cases = [
            ("kind", "bogus", "A problem", "a done", "kind"),
            ("empty-problem", "nit", "", "a done", "problem is empty"),
            ("long-problem", "nit", "x" * 201, "a done", "problem is longer"),
            ("empty-done", "nit", "A problem", "", "done is empty"),
            ("long-done", "nit", "A problem", "y" * 201, "done is longer"),
            ("line-break", "nit", "Two\nlines", "a done", "line break"),
            ("separator-problem", "nit", "A | problem", "a done", "separator"),
            ("separator-done", "nit", "A problem", "done | more", "separator"),
            ("finished-work", "nit", "C1: DONE", "a done", "finished work"),
        ]
        for name, kind, problem, done, message in cases:
            with self.subTest(name):
                folder = self._new_folder()
                with self.assertRaisesRegex(BacklogError, message):
                    _store(folder).add(kind, problem, done)
                self.assertFalse(_file(folder).exists())

    def test_add_refuses_duplicate_and_names_existing_id(self):
        store = _store(self.folder)
        store.add("nit", "Fix the  Thing", "done")
        with self.assertRaisesRegex(BacklogError, "L1"):
            store.add("nit", "  fix THE thing", "other done")
        self.assertEqual(len(store.entries()), 1)

    def test_add_or_extend_appends_src_and_adds_no_second_entry(self):
        store = _store(self.folder)
        store.add("nit", "Same problem", "done", src=["a.md"])
        extended = store.add_or_extend("nit", "same  PROBLEM", "done", src=["b.md"])
        self.assertEqual(extended.src, ("a.md", "b.md"))
        entries = store.entries()
        self.assertEqual([e.id for e in entries], ["L1"])
        self.assertEqual(entries[0].src, ("a.md", "b.md"))

    def test_add_or_extend_flagged_says_new_then_extended(self):
        store = _store(self.folder)
        first, is_new = store.add_or_extend_flagged("nit", "Same problem", "done", src=["a.md"])
        again, is_new_again = store.add_or_extend_flagged("nit", "same  PROBLEM", "done", src=["b.md"])
        self.assertEqual((is_new, is_new_again), (True, False))
        self.assertEqual((again.id, again.src), (first.id, ("a.md", "b.md")))
        self.assertEqual([e.id for e in store.entries()], ["L1"])

    def test_origin_is_project_or_project_at_batch(self):
        with mock.patch.dict(os.environ, {"CS_BACKLOG_BATCH": "from-env"}):
            self.assertEqual(_store(self.folder).add("nit", "Plain origin", "done").origin, "claude-safe")
            batched = _store(self.folder / "b", batch="backlog-auto-3").add("nit", "Batch origin", "done")
        self.assertEqual(batched.origin, "claude-safe@backlog-auto-3")

    def test_backlog_store_files_under_the_batch_of_the_given_environment(self):
        folder = self._new_folder()
        repo = folder / "claude-safe"
        repo.mkdir()
        _git(repo, "init", "-q")  # own checkout: a plain folder would resolve to an enclosing repo of TMPDIR
        self.assertEqual(backlog_store(repo, {ENV_BACKLOG_BATCH: "backlog-auto-3"}).add("nit", "Batch nit", "done").origin, "claude-safe@backlog-auto-3")
        self.assertEqual(backlog_store(repo, {}).add("nit", "Plain nit", "done").origin, "claude-safe")

    def test_unparsed_line_stays_byte_for_byte(self):
        odd = "* an old line   with  spaces | and a pipe"
        _file(self.folder).parent.mkdir(parents=True)
        _file(self.folder).write_text(f"{odd}\n{PLAIN}\n", encoding="utf-8")
        store = _store(self.folder)
        self.assertEqual(store.unparsed(), [odd])
        store.add("nit", "New item", "done")
        store.close("L3")
        store.block("L4", "held")
        self.assertIn(odd + "\n", _file(self.folder).read_text(encoding="utf-8"))
        self.assertEqual(store.unparsed(), [odd])

    def test_block_and_unblock(self):
        store = _store(self.folder)
        store.add("nit", "Held item", "done")
        store.add("nit", "Open item", "done")
        store.block("L1", "waits for review")
        self.assertEqual([e.id for e in store.entries()], ["L2"])
        self.assertEqual([e.blocked for e in store.entries(include_blocked=True)], ["waits for review", None])
        store.unblock("L1")
        self.assertEqual([e.id for e in store.entries()], ["L1", "L2"])
        self.assertIsNone(store.entries()[0].blocked)

    def test_absent_id_raises_naming_the_id(self):
        for action in ("close", "block"):
            with self.subTest(action):
                store = _store(self._new_folder())
                store.add("nit", "Only item", "done")
                with self.assertRaisesRegex(BacklogError, "L99"):
                    if action == "close":
                        store.close("L99")
                    else:
                        store.block("L99", "reason")

    def test_two_threads_add_forty_entries_with_forty_ids(self):
        store = _store(self.folder)

        def worker(tag: str) -> None:
            for i in range(20):
                store.add("nit", f"Item {tag} {i}", "done")

        threads = [threading.Thread(target=worker, args=(t,)) for t in ("a", "b")]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        entries = store.entries()
        self.assertEqual(len(entries), 40)
        self.assertEqual(len({e.id for e in entries}), 40)

    def test_lock_held_past_wait_limit_raises_and_changes_nothing(self):
        store = _store(self.folder, lock_wait_s=0.1)
        _file(self.folder).parent.mkdir(parents=True)
        _file(self.folder).write_text(PLAIN + "\n", encoding="utf-8")
        holder = os.open(_file(self.folder).parent, os.O_RDONLY)
        try:
            fcntl.flock(holder, fcntl.LOCK_EX | fcntl.LOCK_NB)
            before = _file(self.folder).read_text(encoding="utf-8")
            with self.assertRaises(BacklogLockError):
                store.add("nit", "Blocked add", "done")
            self.assertEqual(_file(self.folder).read_text(encoding="utf-8"), before)
        finally:
            os.close(holder)

    def test_main_checkout_of_worktree_is_main_repo(self):
        main = self.folder / "main"
        main.mkdir()
        _git(main, "init", "-q")
        _git(main, "commit", "-q", "--allow-empty", "-m", "init")
        worktree = self.folder / "wt"
        _git(main, "worktree", "add", "-q", str(worktree))
        self.assertEqual(main_checkout(worktree), main.resolve())
        self.assertEqual(main_checkout(main), main.resolve())

    def test_backlog_store_of_worktree_files_in_main_checkout(self):
        main = self.folder / "main"
        main.mkdir()
        _git(main, "init", "-q")
        _git(main, "commit", "-q", "--allow-empty", "-m", "init")
        worktree = self.folder / "wt"
        _git(main, "worktree", "add", "-q", str(worktree))
        entry = backlog_store(worktree, {}).add("nit", "Worktree nit", "done")
        self.assertEqual(entry.origin, "main")
        self.assertTrue((main.resolve() / ".notes" / "backlog.md").is_file())
        self.assertFalse((worktree / ".notes" / "backlog.md").exists())


class SeenTest(unittest.TestCase):
    def test_a_feature_is_refused_and_keeps_its_one_brief(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (folder / "brief.md").write_text("build it", encoding="utf-8")
        store = _store(folder)
        entry = store.add_feature("Big job", "it runs", "brief.md", folder)
        with self.assertRaisesRegex(BacklogError, "is a feature"):
            store.seen(entry.id, 1.0, 0, ("a.md",))
        self.assertEqual(store.entries(), [entry])


class OneOwnerTest(unittest.TestCase):
    PATH_ONLY = {"cmd_guard_queue.py", "cmd_guard_queue_code.py", "branches.py", "layout.py", "ptest.py"}  # they compare or print the path, they open nothing

    def test_no_other_module_takes_the_path_of_the_backlog_file(self):
        tools = Path(__file__).resolve().parents[1]
        users = {p.name for p in tools.rglob("*.py") if "tests" not in p.relative_to(tools).parts and "BACKLOG_NOTES_PATH" in _names(p)}
        self.assertEqual(users - self.PATH_ONLY, {"backlog_file.py"})


def _names(path: Path) -> set[str]:
    """-> every name that the code of PATH reads or assigns, comments and texts left out."""
    return {n.id for n in ast.walk(ast.parse(path.read_text(encoding="utf-8"))) if isinstance(n, ast.Name)}


if __name__ == "__main__":
    unittest.main()
