"""What decides the audits of a stage (audit_shape): the tasks and the changed lines of its first round, and the record every later round reads."""

import argparse
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.audit_shape import shape_of
from pipeline.configuration import EV_AUDIT_SHAPE, SMALL_AUDIT_LINES_KEY, WEB_CHECK_SKIP_KEY, project
from pipeline.util import read_jsonl
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp


class ShapeStage(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        git(self.d, "init", "-q", "-b", "master")
        self.put(".gitignore", ".work/\n")
        self.put("old.txt", "check_permission(user)\nplain\n")
        self.save()
        git(self.d, "checkout", "-q", "-b", "stage/s")
        Path(self.d, ".work/s").mkdir(parents=True)
        self.a = argparse.Namespace(dir=self.d, stage="s")
        self.cfg = {**project(self.d), "branch_work": "stage/s", "branch_release": "master"}
        self.evs: list[dict] = []
        self.tasks: list[dict] = []
        self.task("code.txt")

    def task(self, *files, head="", patch=True):
        """One more task of the stage that changed FILES, with the patch its merge stored or, without PATCH, only its predicted paths."""
        tid = f"task-{len(self.tasks) + 1}"
        self.tasks.append({"id": tid})
        self.put(f".work/s/{tid}.md", f"# {tid}\n{head}Predicted paths: {', '.join(files)}\n")
        if patch:
            self.put(f".work/s/patches/{tid}.patch", "".join(f"diff --git a/{f} b/{f}\n--- a/{f}\n+++ b/{f}\n@@ -1 +1 @@\n-a\n+b\n" for f in files))

    def change(self, **lines):
        """Commits new files: {name of a .txt file, or `docs` for a document: its lines}."""
        for name, count in lines.items():
            self.put("docs/new.md" if name == "docs" else f"{name}.txt", "a\n" * count)
        self.save()

    def put(self, name, text):
        path = Path(self.d, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def save(self):
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "--allow-empty", "-m", "x")

    def shape(self, **cfg):
        return shape_of(self.a, {**self.cfg, **cfg}, self.tasks, self.evs, self.d)


class SizeTest(ShapeStage):
    def test_the_limit_counts_changed_lines_and_includes_itself(self):
        self.put("new.txt", "a\n" * 9)
        self.put("old.txt", "check_permission(user)\n")  # one line removed: 10 in all
        self.save()
        for limit, small in ((10, True), (9, False)):
            with self.subTest(limit):
                self.evs = []
                got = self.shape(**{SMALL_AUDIT_LINES_KEY: limit})
                self.assertEqual((got.lines, got.small), (10, small))

    def test_both_limits_must_hold(self):
        for tasks, lines, small, why in (
            (5, 600, True, "within both limits"),
            (6, 600, False, "too many tasks"),
            (5, 601, False, "too many lines"),
            (6, 601, False, "too many tasks and lines"),
        ):
            with self.subTest(tasks=tasks, lines=lines):
                self.evs = []
                while len(self.tasks) < tasks:
                    self.task("code.txt")
                del self.tasks[tasks:]
                self.change(new=lines)
                got = self.shape()
                self.assertEqual((got.tasks, got.lines, got.small, got.why), (tasks, lines, small, why))

    def test_a_task_limit_of_zero_turns_the_combined_audit_off(self):
        self.change(new=1)
        self.assertFalse(self.shape(small_batch_audit_max_tasks=0).small)

    def test_fix_tasks_do_not_count(self):
        for _ in range(5):
            self.task("code.txt", head="Origin: fix-plan\n")
        self.change(new=1)
        self.assertEqual((self.shape().small, self.shape().tasks), (True, 1))

    def test_lines_git_cannot_read_leave_it_to_the_tasks(self):
        gone = {**self.cfg, "branch_work": "gone"}
        got = shape_of(self.a, gone, self.tasks, [], self.d)
        self.assertEqual((got.small, got.tasks, got.lines), (True, 1, None))
        for _ in range(5):
            self.task("code.txt")
        got = shape_of(self.a, gone, self.tasks, [], self.d)
        self.assertEqual((got.small, got.sec), (False, True))


class DocumentTest(ShapeStage):
    def test_documents_do_not_make_a_stage_big(self):
        for _ in range(3):
            self.task("code.txt")
            self.task("docs/new.md")
        self.change(new=600, docs=2000)
        got = self.shape()
        self.assertEqual((got.small, got.tasks, got.doc_tasks, got.lines, got.doc_lines), (True, 4, 3, 600, 2000))
        self.assertEqual([self.evs[0][key] for key in ("tasks", "doc_tasks", "lines", "doc_lines")], [4, 3, 600, 2000])

    def test_a_task_counts_when_one_of_its_files_is_no_document(self):
        self.task("docs/new.md", "code.txt")
        self.task("docs/new.md", patch=False)
        self.task("docs/new.md", "code.txt", patch=False)
        self.put(".work/s/task-5.md", "# task-5\n")  # nothing says what it changed
        self.tasks.append({"id": "task-5"})
        self.change(new=1)
        self.assertEqual((self.shape().tasks, self.shape().doc_tasks), (4, 1))

    def test_the_project_says_what_a_document_is(self):
        self.change(new=3, docs=4)
        got = self.shape(**{WEB_CHECK_SKIP_KEY: ["*.txt"]})
        self.assertEqual((got.tasks, got.doc_tasks, got.lines, got.doc_lines), (0, 1, 4, 3))

    def test_a_stage_of_documents_alone_goes_by_all_its_tasks(self):
        self.tasks = []
        for _ in range(5):
            self.task("docs/new.md")
        self.change(docs=2000)
        self.assertTrue(self.shape().small)
        self.evs = []
        self.task("docs/new.md")
        got = self.shape()
        self.assertEqual((got.small, got.sec, got.tasks, got.doc_tasks), (False, False, 0, 6))


class RecordTest(ShapeStage):
    def test_it_is_decided_once_and_survives_the_branch_and_the_task_files(self):
        self.put("new.txt", "a\n")
        self.save()
        first = self.shape()
        self.assertEqual((first.small, first.sec), (True, False))
        git(self.d, "checkout", "-q", "master")
        git(self.d, "branch", "-D", "stage/s")
        for _ in range(6):  # a later round has more tasks
            self.task("code.txt")
        self.assertEqual(self.shape(), first)
        self.evs = read_jsonl(f"{self.d}/.work/s/orch.jsonl")
        self.assertEqual(self.shape(), first)
        self.assertEqual([e["ev"] for e in self.evs], [EV_AUDIT_SHAPE])
        self.assertNotIn("task", self.evs[0])

    def test_a_log_of_an_older_version_says_it_by_its_audits(self):
        for roles, small, sec in ((["arch-auditor"], True, False), (["arch-auditor", "sec-auditor"], False, True)):
            with self.subTest(roles):
                self.evs = [{"ev": "dispatch", "task": f"audit-{r}", "role": r} for r in roles]
                self.assertEqual((self.shape().small, self.shape().sec), (small, sec))


if __name__ == "__main__":
    unittest.main()
