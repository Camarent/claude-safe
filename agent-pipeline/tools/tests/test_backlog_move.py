"""cs-backlog move: a queue file folds into the backlog file, its detail folder and its tracked attributes line follow, and the queue file goes last. Runs through main(argv, environ, cwd) in a temp folder; the source is a file named old-queue, never a real queue."""

import contextlib
import fcntl
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the tool lives one folder up
import cs_backlog
from cmd_guard_rules import backlog_why
from pipeline.backlog_state import BatchState, LoopState
from pipeline.configuration import (
    BACKLOG_AGENT_SUBCOMMANDS,
    BACKLOG_DETAIL_DIR,
    BACKLOG_LOOP_LOCK_FILE,
    BACKLOG_NOTES_PATH,
    BACKLOG_SCRIPT,
)

TOOLS = "/root/.claude/tools"  # a path only: the rule matches the script name, nothing is run
NOTES = Path(BACKLOG_NOTES_PATH)
DETAIL = NOTES.parent / BACKLOG_DETAIL_DIR
SOURCE = "old-queue"
DEST_HEAD = "<!-- next-id: L6 -->\n"
KEPT = "- L5 2026-01-02 [bug] kept one | done: a | from: proj"
SHARED = "- L3 2026-01-02 [nit] shared | done: b | from: proj"
BLOCKED = "- L2 2026-01-02 [docs] held back | done: c | from: proj | blocked: wait"
STRAY = "a line that is no entry"


def _run(argv: list[str], cwd: Path) -> tuple[int, str, str]:
    """Run the command line once. -> (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cs_backlog.main(argv, {}, cwd)
    return code, out.getvalue(), err.getvalue()


def _move(repo: Path, source: str = SOURCE) -> tuple[int, str, str]:
    return _run(["move", "--from", source, "--repo", "."], repo)


def _lines(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").split("\n")[:-1]


class MoveTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.repo = Path(self._tmp.name) / "repo"
        (self.repo / NOTES.parent).mkdir(parents=True)

    def _write(self, rel: str, text: str) -> Path:
        path = self.repo / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def _dest(self, *lines: str) -> Path:
        return self._write(str(NOTES), DEST_HEAD + "".join(line + "\n" for line in lines))

    def _source(self, *lines: str) -> Path:
        return self._write(SOURCE, "\n".join(lines) + "\n")

    def test_c1_entries_blocked_unparsed_and_next_id_arrive_unchanged(self) -> None:
        dest = self._dest(KEPT)
        src_lines = ["<!-- next-id: L9 -->", "- L7 2026-01-03 [change] open one | done: d | from: old", BLOCKED, STRAY]
        self._source(*src_lines)
        code, out, err = _move(self.repo)
        self.assertEqual((code, err), (0, ""), out)
        result = _lines(dest)
        for line in [KEPT, BLOCKED, STRAY, src_lines[1]]:
            self.assertIn(line, result)
        self.assertEqual(result[0], "<!-- next-id: L9 -->")
        self.assertFalse((self.repo / SOURCE).exists())

    def test_c2_missing_source_prints_nothing_to_move_and_rerun_changes_nothing(self) -> None:
        dest = self._dest(KEPT)
        before = dest.read_text(encoding="utf-8")
        code, out, _ = _move(self.repo)
        self.assertEqual((code, out.strip()), (0, "nothing to move"))
        code, out, _ = _move(self.repo)
        self.assertEqual((code, out.strip()), (0, "nothing to move"))
        self.assertEqual(dest.read_text(encoding="utf-8"), before)

    def test_c3_source_that_is_the_backlog_file_is_refused(self) -> None:
        dest = self._dest(KEPT)
        before = dest.read_text(encoding="utf-8")
        code, _, err = _run(["move", "--from", str(NOTES), "--repo", "."], self.repo)
        self.assertEqual(code, 1)
        self.assertIn("backlog file itself", err)
        self.assertEqual(dest.read_text(encoding="utf-8"), before)

    def test_loop_lock_held_refuses_the_move_and_the_queue_file_is_unchanged(self) -> None:
        dest = self._dest(KEPT)
        before = dest.read_text(encoding="utf-8")
        src = self._source(SHARED)
        lock = LoopState(self.repo).folder / BACKLOG_LOOP_LOCK_FILE
        lock.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock, os.O_CREAT | os.O_RDWR)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        code, _, err = _move(self.repo)
        self.assertEqual(code, 1)
        self.assertIn(str(lock), err)
        self.assertEqual(dest.read_text(encoding="utf-8"), before)
        self.assertTrue(src.exists())

    def test_open_batch_refuses_the_move_and_the_queue_file_is_unchanged(self) -> None:
        dest = self._dest(KEPT)
        before = dest.read_text(encoding="utf-8")
        src = self._source(SHARED)
        LoopState(self.repo).save_batch(
            BatchState(
                batch="batch-open",
                ids=("L5",),
                origins=("proj",),
                titles=("kept one",),
                phase="build",
                replans=0,
                retries=0,
                resumes=0,
                started="2026-01-02",
                note="",
            )
        )
        code, _, err = _move(self.repo)
        self.assertEqual(code, 1)
        self.assertIn("batch-open", err)
        self.assertEqual(dest.read_text(encoding="utf-8"), before)
        self.assertTrue(src.exists())
        LoopState(self.repo).drop_batch()
        code, _, err = _move(self.repo)
        self.assertEqual((code, err), (0, ""))

    def test_c4_collision_renumbers_destination_entry_shared_line_not_added_twice_and_rerun_is_safe(self) -> None:
        dest = self._dest(KEPT, SHARED)
        source_text = [
            "<!-- next-id: L4 -->",
            "- L5 2026-01-03 [change] moved one | done: c | from: old",
            SHARED,
        ]
        self._source(*source_text)
        code, out, err = _move(self.repo)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("renumbered L5 to L6", out)
        result = _lines(dest)
        self.assertIn("- L5 2026-01-03 [change] moved one | done: c | from: old", result)
        self.assertIn("- L6 2026-01-02 [bug] kept one | done: a | from: proj", result)
        self.assertEqual(result.count(SHARED), 1)
        self.assertEqual(result[0], "<!-- next-id: L7 -->")
        after_first = dest.read_text(encoding="utf-8")
        self._source(*source_text)  # a write that left the source in place
        code, out, _ = _move(self.repo)
        self.assertEqual((code, out), (0, "merged 3 lines of old-queue into .notes/backlog.md\nremoved old-queue\n"))
        self.assertEqual(dest.read_text(encoding="utf-8"), after_first)

    def test_c4_collision_with_detail_files_on_both_sides_follows_the_renumbered_entry(self) -> None:
        kept = f"- L5 2026-01-02 [bug] kept one | done: a | src: {DETAIL.as_posix()}/L5.md | from: proj"
        dest = self._dest(kept)
        self._write(str(DETAIL / "L5.md"), "kept detail\n")
        self._write(f"{SOURCE}-detail/L5.md", "moved detail\n")
        self._source("- L5 2026-01-03 [change] moved one | done: c | src: old-queue-detail/L5.md | from: old")
        code, out, err = _move(self.repo)
        self.assertEqual((code, err), (0, ""), out)
        result = _lines(dest)
        self.assertIn(f"- L5 2026-01-03 [change] moved one | done: c | src: {DETAIL.as_posix()}/L5.md | from: old", result)
        self.assertIn(f"- L6 2026-01-02 [bug] kept one | done: a | src: {DETAIL.as_posix()}/L6.md | from: proj", result)
        self.assertEqual((self.repo / DETAIL / "L6.md").read_text(encoding="utf-8"), "kept detail\n")
        self.assertEqual((self.repo / DETAIL / "L5.md").read_text(encoding="utf-8"), "moved detail\n")
        self.assertFalse((self.repo / f"{SOURCE}-detail").exists())

    def test_c5_detail_folder_moves_and_src_paths_follow(self) -> None:
        dest = self._dest()
        detail = self._write(f"{SOURCE}-detail/L5.md", "long text\n")
        self._source("- L5 2026-01-03 [bug] moved one | done: d | src: old-queue-detail/L5.md | from: old")
        code, _, err = _move(self.repo)
        self.assertEqual((code, err), (0, ""))
        self.assertTrue((self.repo / DETAIL / "L5.md").is_file())
        self.assertFalse(detail.exists())
        self.assertFalse((self.repo / f"{SOURCE}-detail").exists())
        self.assertIn(f"src: {DETAIL.as_posix()}/L5.md", dest.read_text(encoding="utf-8"))

    def test_c5_detail_name_clash_is_refused_before_anything_is_written(self) -> None:
        dest = self._dest(KEPT)
        before = dest.read_text(encoding="utf-8")
        self._write(f"{SOURCE}-detail/L5.md", "old\n")
        self._write(str(DETAIL / "L5.md"), "already there\n")
        src = self._source(BLOCKED)
        code, _, err = _move(self.repo)
        self.assertEqual(code, 1)
        self.assertIn("already exists", err)
        self.assertEqual(dest.read_text(encoding="utf-8"), before)
        self.assertTrue(src.exists())
        self.assertTrue((self.repo / f"{SOURCE}-detail" / "L5.md").is_file())

    def test_c1_detail_folder_with_a_subfolder_is_refused_and_nothing_changes(self) -> None:
        dest = self._dest(KEPT)
        before = dest.read_text(encoding="utf-8")
        src = self._source("- L5 2026-01-03 [bug] moved one | done: d | src: old-queue-detail/L5.md | from: old")
        src_before = src.read_text(encoding="utf-8")
        detail = self._write(f"{SOURCE}-detail/L5.md", "long text\n")
        nested = self._write(f"{SOURCE}-detail/nested/L9.md", "deep text\n")
        code, _, err = _move(self.repo)
        self.assertEqual(code, 1)
        self.assertIn(f"{SOURCE}-detail/nested", err)
        self.assertIn("nothing moved", err)
        self.assertEqual(dest.read_text(encoding="utf-8"), before)
        self.assertEqual(src.read_text(encoding="utf-8"), src_before)
        self.assertEqual(detail.read_text(encoding="utf-8"), "long text\n")
        self.assertEqual(nested.read_text(encoding="utf-8"), "deep text\n")
        self.assertFalse((self.repo / DETAIL).exists())

    def test_c2_detail_folder_of_plain_files_moves_as_before(self) -> None:
        self._dest(KEPT)
        self._write(f"{SOURCE}-detail/L5.md", "long text\n")
        self._source("- L5 2026-01-03 [bug] moved one | done: d | src: old-queue-detail/L5.md | from: old")
        code, _, err = _move(self.repo)
        self.assertEqual(code, 0, err)
        self.assertEqual((self.repo / DETAIL / "L5.md").read_text(encoding="utf-8"), "long text\n")
        self.assertFalse((self.repo / f"{SOURCE}-detail").exists())

    def test_c5_renumber_rename_onto_an_orphan_detail_file_is_refused(self) -> None:
        kept = f"- L5 2026-01-02 [bug] kept one | done: a | src: {DETAIL.as_posix()}/L5.md | from: proj"
        dest = self._dest(kept)
        before = dest.read_text(encoding="utf-8")
        own = self._write(str(DETAIL / "L5.md"), "kept detail\n")
        orphan = self._write(str(DETAIL / "L6.md"), "orphan detail\n")
        src = self._source("- L5 2026-01-03 [change] moved one | done: c | from: old")
        source_before = src.read_text(encoding="utf-8")
        code, _, err = _move(self.repo)
        self.assertEqual(code, 1)
        self.assertIn("already exists", err)
        self.assertEqual(dest.read_text(encoding="utf-8"), before)
        self.assertEqual(src.read_text(encoding="utf-8"), source_before)
        self.assertEqual(own.read_text(encoding="utf-8"), "kept detail\n")
        self.assertEqual(orphan.read_text(encoding="utf-8"), "orphan detail\n")

    def test_absolute_source_path_is_refused(self) -> None:
        self._dest(KEPT)
        src = self._source(BLOCKED)
        code, _, err = _move(self.repo, str(src))
        self.assertEqual(code, 1)
        self.assertIn("relative to the repo", err)
        self.assertTrue(src.is_file())

    def test_c6_only_the_whole_source_attribute_line_is_replaced_once(self) -> None:
        self._dest()
        self._source(BLOCKED)
        attrs = self._write(
            ".gitattributes",
            "\n".join(
                [
                    "old-queue merge=union",
                    "old-queue.bak merge=union",
                    "# old-queue merge=union names the queue",
                    "old-queue merge=union",
                    "",
                ]
            ),
        )
        code, out, err = _move(self.repo)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("tracked file changed: .gitattributes", out)
        result = _lines(attrs)
        self.assertEqual(result[0], f"{BACKLOG_NOTES_PATH} merge=union")
        self.assertIn("old-queue.bak merge=union", result)
        self.assertIn("# old-queue merge=union names the queue", result)
        self.assertEqual(result.count("old-queue merge=union"), 1)

    def test_repeated_unparsed_lines_and_equal_text_entries_are_all_kept(self) -> None:
        dest = self._write(str(NOTES), DEST_HEAD + "\n")
        self._source(
            "## a",
            "",
            "- note",
            "## b",
            "",
            "- note",
            "- L1 2026-01-03 [bug] same | done: d | from: x",
            "- L2 2026-01-03 [bug] same | done: d | from: x",
        )
        code, _, err = _move(self.repo)
        self.assertEqual((code, err), (0, ""))
        result = _lines(dest)
        self.assertEqual(result.count(""), 2)
        self.assertEqual(result.count("- note"), 2)
        self.assertEqual((result.count("## a"), result.count("## b")), (1, 1))
        self.assertIn("- L1 2026-01-03 [bug] same | done: d | from: x", result)
        self.assertIn("- L2 2026-01-03 [bug] same | done: d | from: x", result)
        self.assertFalse((self.repo / SOURCE).exists())

    def test_source_outside_the_repo_is_refused_before_anything_is_written(self) -> None:
        outside = Path(self._tmp.name) / "outside-queue"
        outside.write_text(BLOCKED + "\n", encoding="utf-8")
        dest = self._dest(KEPT)
        before = dest.read_text(encoding="utf-8")
        code, _, err = _move(self.repo, "../outside-queue")
        self.assertEqual(code, 1)
        self.assertIn("inside the repo", err)
        self.assertTrue(outside.is_file())
        self.assertEqual(dest.read_text(encoding="utf-8"), before)

    def test_c7_agent_move_is_denied_by_the_guard_and_no_permission_is_added(self) -> None:
        self.assertNotIn("move", BACKLOG_AGENT_SUBCOMMANDS)
        reason = backlog_why([f"python3 -I {TOOLS}/{BACKLOG_SCRIPT} move --from old-queue"])
        self.assertNotEqual(reason, "")


if __name__ == "__main__":
    unittest.main()
