"""Batch prompt notes of earlier runs move from the notes folder into their feature's work folder (temp dirs; the run's preflight, checks and plan are faked)."""

import argparse
import contextlib
import io
import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_run_guard, prompt_move
from pipeline.backlog_file import BacklogStore
from pipeline.configuration import BACKLOG_BATCH_PROMPT_FILE, BACKLOG_NOTES_PATH, SCOPE_NOTES_DIR, WORK_DIR
from tests.support.tmpdirs import tracked_mkdtemp


class PromptMoveTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.notes = os.path.join(self.d, SCOPE_NOTES_DIR)
        os.makedirs(self.notes)
        self.work = os.path.join(self.d, WORK_DIR, "f")
        self.note = os.path.join(self.notes, "f-prompt.md")
        self.write(self.note, "batch goal\n")

    def write(self, path, text):
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def read(self, path):
        with open(path, encoding="utf-8") as f:
            return f.read()

    def read_bytes(self, path):
        with open(path, "rb") as f:
            return f.read()

    def move(self, keep=None):
        return prompt_move.move_prompt_notes(self.d, keep)

    def test_note_moves_with_bytes_unchanged_and_work_folder_is_created(self):
        self.write(self.note, "batch goal\r\nbytes \xe9\n")
        before = self.read_bytes(self.note)
        self.move()
        self.assertFalse(os.path.exists(self.note))
        moved = os.path.join(self.work, BACKLOG_BATCH_PROMPT_FILE)
        self.assertEqual(self.read_bytes(moved), before)

    def test_existing_destination_is_not_overwritten_and_takes_notes_suffix(self):
        os.makedirs(self.work)
        dest = os.path.join(self.work, BACKLOG_BATCH_PROMPT_FILE)
        self.write(dest, "kept\n")
        self.move()
        self.assertEqual(self.read(dest), "kept\n")
        second = os.path.join(self.work, "prompt-notes.md")
        self.assertEqual(self.read(second), "batch goal\n")
        self.assertFalse(os.path.exists(self.note))

    def test_both_names_taken_keeps_note_in_place_and_says_so(self):
        os.makedirs(self.work)
        self.write(os.path.join(self.work, BACKLOG_BATCH_PROMPT_FILE), "one\n")
        self.write(os.path.join(self.work, "prompt-notes.md"), "two\n")
        lines = self.move()
        self.assertEqual(self.read(self.note), "batch goal\n")
        self.assertEqual(len(lines), 1)
        self.assertIn("kept", lines[0])
        self.assertIn(self.note, lines[0])

    def test_current_run_prompt_is_not_moved(self):
        self.move(keep=self.note)
        self.assertEqual(self.read(self.note), "batch goal\n")
        self.assertFalse(os.path.exists(self.work))

    def test_current_run_prompt_given_as_relative_path_is_not_moved(self):
        old_cwd = os.getcwd()
        self.addCleanup(os.chdir, old_cwd)
        os.chdir(self.notes)
        self.move(keep="f-prompt.md")
        self.assertEqual(self.read(self.note), "batch goal\n")

    def test_symlinked_project_dir_does_not_defeat_the_keep_guard(self):
        link = os.path.join(os.path.dirname(self.d), "link-" + os.path.basename(self.d))
        os.symlink(self.d, link)
        self.addCleanup(os.unlink, link)
        lines = prompt_move.move_prompt_notes(link, self.note)
        self.assertEqual(lines, [])
        self.assertEqual(self.read(self.note), "batch goal\n")
        self.assertFalse(os.path.exists(self.work))

    def test_second_run_changes_nothing_and_other_notes_stay(self):
        backlog = os.path.join(self.notes, "backlog.md")
        handoff = os.path.join(self.notes, "handoff.md")
        self.write(backlog, "backlog\n")
        self.write(handoff, "handoff\n")
        self.move()
        self.assertEqual(self.move(), [])
        self.assertEqual(self.read(backlog), "backlog\n")
        self.assertEqual(self.read(handoff), "handoff\n")

    def test_missing_notes_folder_moves_nothing(self):
        shutil.rmtree(self.notes)
        self.assertEqual(self.move(), [])

    def test_prompt_name_predicate_accepts_only_top_level_feature_prompts(self):
        self.assertTrue(prompt_move.is_prompt_note("f-prompt.md"))
        self.assertFalse(prompt_move.is_prompt_note("-prompt.md"))
        self.assertFalse(prompt_move.is_prompt_note("f-prompt.txt"))
        self.assertFalse(prompt_move.is_prompt_note("sub/f-prompt.md"))
        self.assertFalse(prompt_move.is_prompt_note("f.md"))

    def test_dot_features_are_not_prompt_notes_and_stay_in_the_notes_folder(self):
        for rel in ("..-prompt.md", ".-prompt.md"):
            self.assertFalse(prompt_move.is_prompt_note(rel))
        for rel in ("..-prompt.md", ".-prompt.md"):
            self.write(os.path.join(self.notes, rel), "stay\n")
        self.assertEqual(self.move(), ["moved " + self.note + " -> " + self.work + os.sep + BACKLOG_BATCH_PROMPT_FILE])
        self.assertEqual(self.read(os.path.join(self.notes, "..-prompt.md")), "stay\n")
        self.assertEqual(self.read(os.path.join(self.notes, ".-prompt.md")), "stay\n")


class PromptMoveRunEntryTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.notes = os.path.join(self.d, SCOPE_NOTES_DIR)
        os.makedirs(self.notes)
        self.note = os.path.join(self.notes, "f-prompt.md")
        with open(self.note, "w", encoding="utf-8") as f:
            f.write("goal\n")
        self.pf = os.path.join(self.d, "p.md")
        with open(self.pf, "w", encoding="utf-8") as f:
            f.write("goal\n")

    def test_real_run_args_move_the_note(self):
        args = cli_plan.build().parse_args(["run", "--feature", "g", "--prompt-file", self.pf, "--dir", self.d])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            plan_run_guard.move_earlier_run_files(args)
        self.assertFalse(os.path.exists(self.note))
        self.assertTrue(os.path.exists(os.path.join(self.d, WORK_DIR, "f", BACKLOG_BATCH_PROMPT_FILE)))
        self.assertIn(self.note, out.getvalue())

    def test_queued_feature_brief_note_stays_for_another_feature_run(self):
        BacklogStore(os.path.join(self.d, BACKLOG_NOTES_PATH), "p").add_feature("problem", "done", self.note, Path(self.d))
        args = cli_plan.build().parse_args(["run", "--feature", "g", "--prompt-file", self.pf, "--dir", self.d])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            plan_run_guard.move_earlier_run_files(args)
        self.assertIn(f"kept {self.note}: named by an open feature entry", out.getvalue().splitlines())
        self.assertTrue(os.path.exists(self.note))
        self.assertFalse(os.path.exists(os.path.join(self.d, WORK_DIR, "f", BACKLOG_BATCH_PROMPT_FILE)))

    def test_note_no_open_feature_entry_names_still_moves(self):
        queued = os.path.join(self.notes, "other-prompt.md")
        with open(queued, "w", encoding="utf-8") as f:
            f.write("other brief\n")
        BacklogStore(os.path.join(self.d, BACKLOG_NOTES_PATH), "p").add_feature("problem", "done", queued, Path(self.d))
        args = cli_plan.build().parse_args(["run", "--feature", "g", "--prompt-file", self.pf, "--dir", self.d])
        with contextlib.redirect_stdout(io.StringIO()):
            plan_run_guard.move_earlier_run_files(args)
        self.assertFalse(os.path.exists(self.note))
        self.assertTrue(os.path.exists(os.path.join(self.d, WORK_DIR, "f", BACKLOG_BATCH_PROMPT_FILE)))
        self.assertTrue(os.path.exists(queued))

    def test_dry_run_never_reaches_move_earlier_run_files(self):
        a = argparse.Namespace(dir=self.d, feature="g", prompt_file=self.pf, dry_run=True, model="sonnet", reuse=False, known_red=[])
        with (
            mock.patch.object(cli_plan, "_preflight_model"),
            mock.patch.object(cli_plan, "dirty_block", return_value=None),
            mock.patch.object(cli_plan, "red_base_block", return_value=None),
            mock.patch.object(cli_plan, "run", return_value=2),
            mock.patch.object(plan_run_guard, "move_earlier_run_files", autospec=True) as move,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            cli_plan.cmd_run(a)
        move.assert_not_called()
        self.assertTrue(os.path.exists(self.note))


if __name__ == "__main__":
    unittest.main()
