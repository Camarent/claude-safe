"""retro/retro_shared_files.py: the files most shared between tasks, their count and the longest chain each one forced."""

import contextlib
import io
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import RETRO_SHARED_FILES_TOP, TASKS_FILE
from retro import feature_retro, retro_numbers, retro_shared_files

SHARED = "## Files shared between tasks"
NONE_LINE = "- no file is in two tasks"


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def make_phase(phase, tasks):
    """tasks: {id: (predicted path, depends or None)} -> writes TASKS.md and each task file of the phase folder."""
    rows = []
    for tid, (path, depends) in tasks.items():
        rows.append(f"| {tid} | title | {path} | sonnet | sonnet | {depends or '-'} |")
        body = f"# {tid}: title\n\nPredicted paths: {path}\n" + (f"Depends: {depends}\n" if depends else "")
        write(os.path.join(phase, f"{tid}.md"), body)
    write(os.path.join(phase, TASKS_FILE), "| id | t | paths | a | b | deps |\n|---|---|---|---|---|---|\n" + "\n".join(rows) + "\n")


class SharedRowsTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name

    def test_count_is_task_count_and_chain_follows_depends(self):
        make_phase(
            self.dir,
            {
                "task-1": ("pipeline/a.py", None),
                "task-2": ("pipeline/a.py", "task-1"),
                "task-3": ("pipeline/a.py", "task-2"),
            },
        )
        self.assertEqual(retro_shared_files.shared_rows(self.dir), [("pipeline/a.py", 3, 3)])

    def test_tasks_with_no_depends_between_them_give_chain_one(self):
        make_phase(
            self.dir,
            {
                "task-1": ("pipeline/a.py", None),
                "task-2": ("pipeline/a.py", None),
                "task-3": ("pipeline/a.py", "task-9"),
            },
        )
        self.assertEqual(retro_shared_files.shared_rows(self.dir), [("pipeline/a.py", 3, 1)])

    def test_chain_passes_through_a_task_that_does_not_predict_the_file(self):
        make_phase(
            self.dir,
            {
                "task-1": ("pipeline/a.py", None),
                "task-2": ("pipeline/other.py", "task-1"),
                "task-3": ("pipeline/a.py", "task-2"),
            },
        )
        self.assertEqual(retro_shared_files.shared_rows(self.dir), [("pipeline/a.py", 2, 2)])

    def test_file_in_one_task_is_not_listed(self):
        make_phase(self.dir, {"task-1": ("pipeline/a.py", None), "task-2": ("pipeline/b.py", None)})
        self.assertEqual(retro_shared_files.shared_rows(self.dir), [])


class SharedLinesTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name

    def test_feature_with_phases_counts_the_tasks_of_all_phases(self):
        make_phase(os.path.join(self.dir, "phases", "01-a"), {"task-1": ("pipeline/a.py", None)})
        make_phase(os.path.join(self.dir, "phases", "02-b"), {"task-2": ("pipeline/a.py", None), "task-3": ("pipeline/a.py", "task-2")})
        self.assertEqual(retro_shared_files.shared_rows(self.dir), [("pipeline/a.py", 3, 2)])

    def test_chain_is_not_taken_across_phases(self):
        make_phase(os.path.join(self.dir, "phases", "01-a"), {"task-1": ("pipeline/a.py", None)})
        make_phase(os.path.join(self.dir, "phases", "02-b"), {"task-2": ("pipeline/a.py", "task-1")})
        self.assertEqual(retro_shared_files.shared_rows(self.dir), [("pipeline/a.py", 2, 1)])

    def test_folder_without_phases_reads_its_own_tasks_file(self):
        make_phase(self.dir, {"task-1": ("pipeline/a.py", None), "task-2": ("pipeline/a.py", None)})
        self.assertEqual(retro_shared_files.shared_lines(self.dir)[-1], "- pipeline/a.py: 2 tasks, chain 1")

    def test_no_shared_file_gives_one_line_saying_so(self):
        make_phase(self.dir, {"task-1": ("pipeline/a.py", None), "task-2": ("pipeline/b.py", None)})
        self.assertEqual(
            retro_shared_files.shared_lines(self.dir), ["", SHARED + " (script, top " + str(RETRO_SHARED_FILES_TOP) + " by task count, then chain)", NONE_LINE]
        )

    def test_lists_at_most_the_configured_top_files_most_shared_first(self):
        tasks = {}
        for n in range(RETRO_SHARED_FILES_TOP + 2):
            # file n is predicted by n + 2 tasks, so the most shared file has the highest number
            for k in range(n + 2):
                tasks[f"task-{n}{k}"] = (f"pipeline/f{n}.py", None)
        make_phase(self.dir, tasks)
        lines = retro_shared_files.shared_lines(self.dir)[2:]
        self.assertEqual(len(lines), RETRO_SHARED_FILES_TOP)
        self.assertTrue(lines[0].startswith(f"- pipeline/f{RETRO_SHARED_FILES_TOP + 1}.py: {RETRO_SHARED_FILES_TOP + 3} tasks"))

    def test_no_line_matches_the_retro_signal_prefix(self):
        make_phase(self.dir, {"task-1": ("pipeline/a.py", None), "task-2": ("pipeline/a.py", None)})
        self.assertFalse(any(line.startswith("RETRO ") for line in retro_shared_files.shared_lines(self.dir)))


class MainEntriesTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = t.name

    def test_feature_retro_main_writes_the_section(self):
        feature = os.path.join(self.dir, "feature")
        make_phase(os.path.join(feature, "phases", "01-a"), {"task-1": ("pipeline/a.py", None), "task-2": ("pipeline/a.py", None)})
        out = os.path.join(self.dir, "problems.md")
        with contextlib.redirect_stdout(io.StringIO()):
            feature_retro.main(["--feature-dir", feature, "--out", out, "--dir", self.dir, "--lead-log", self.dir])
        with open(out, encoding="utf-8") as fh:
            self.assertIn("- pipeline/a.py: 2 tasks, chain 1", fh.read())

    def test_retro_numbers_main_holds_the_section_for_the_stage_folder(self):
        stage = os.path.join(self.dir, "stage")
        make_phase(stage, {"task-1": ("pipeline/a.py", None), "task-2": ("pipeline/a.py", None)})
        out = os.path.join(self.dir, "numbers.md")
        with contextlib.redirect_stdout(io.StringIO()):
            retro_numbers.main([self.dir, "--orch", os.path.join(stage, "orch.jsonl"), "--out", out, "--read-only"])
        with open(out, encoding="utf-8") as fh:
            self.assertIn("- pipeline/a.py: 2 tasks, chain 1", fh.read())


if __name__ == "__main__":
    unittest.main()
