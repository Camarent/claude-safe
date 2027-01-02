"""What decides the audits of a stage (audit_shape): its tasks, its changed lines, and the record of them in its log."""

import argparse
import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import audit_shape, cli_plan, gitx, graph
from pipeline.audit_batch import covers_security
from pipeline.audit_sec import sec_needed_in
from pipeline.audit_shape import shape_of
from pipeline.audit_size import is_audit_document
from pipeline.configuration import (
    AUDIT_DOCUMENTS_KEY,
    EV_AUDIT_SHAPE,
    EV_PLANNED,
    INSTRUCTION_FILES_KEY,
    SMALL_AUDIT_LINES_KEY,
    SMALL_BATCH_KEY,
    WEB_CHECK_SKIP_KEY,
    project,
)
from pipeline.configuration.errors import ConfigError
from pipeline.exam_tasks import files_in
from pipeline.plan_files import times_replanned
from pipeline.tasks import parse_tasks
from pipeline.util import append_event, read_jsonl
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

    def refused(self, why, **cfg):
        """The stage has one small task, and still is not small: WHY stands in the record, and security has an audit of its own."""
        got = self.shape(**cfg)
        self.assertEqual((got.small, got.sec, got.tasks), (False, True, 1))
        self.assertEqual((self.evs[-1]["why"], got.why), (why, why))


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
            (6, 601, False, "too many tasks; too many lines"),
        ):
            with self.subTest(tasks=tasks, lines=lines):
                self.evs = []
                while len(self.tasks) < tasks:
                    self.task("code.txt")
                del self.tasks[tasks:]
                self.change(new=lines)
                got = self.shape()
                self.assertEqual((got.tasks, got.lines, got.small, got.why), (tasks, lines, small, why))

    def test_few_tasks_with_too_many_lines_always_have_a_security_audit(self):
        self.change(new=601)  # plain lines
        self.assertEqual((self.shape().small, self.shape().sec, self.shape().why), (False, True, "too many lines"))
        while len(self.tasks) < 6:
            self.task("code.txt")
        self.evs = []
        self.assertEqual((self.shape().small, self.shape().sec), (False, False))

    def test_a_task_limit_of_zero_turns_the_combined_audit_off(self):
        self.change(new=1)
        self.assertFalse(self.shape(small_batch_audit_max_tasks=0).small)
        self.evs, self.tasks = [], []  # also when no task counts
        self.assertFalse(self.shape(small_batch_audit_max_tasks=0).small)

    def test_fix_tasks_do_not_count(self):
        for _ in range(5):
            self.task("code.txt", head="Origin: fix-plan\n")
        self.change(new=1)
        self.assertEqual((self.shape().small, self.shape().tasks), (True, 1))

    def test_code_in_the_patches_and_none_in_the_range_is_not_small(self):
        for _ in range(4):
            self.task("code.txt")
        got = self.shape()
        self.assertEqual((got.small, got.sec, got.why), (False, True, "tasks changed code in the repo, its range shows none"))

    def test_the_security_audit_runs_for_a_range_with_an_open_or_an_unknown_end(self):
        for spec in ("...stage/s", "master...", "master...gone"):
            self.assertTrue(sec_needed_in(self.cfg, self.d, spec))
        self.assertFalse(sec_needed_in(self.cfg, self.d, "master...stage/s"))

    def test_what_a_diff_that_git_cannot_show_in_time_says(self):
        with mock.patch.object(gitx, "run", side_effect=subprocess.TimeoutExpired("git", 1)):
            self.assertTrue(sec_needed_in(self.cfg, self.d, "master...stage/s"))
            self.assertFalse(sec_needed_in(self.cfg, self.d, "master...stage/s", unread=False))

    def test_a_range_git_cannot_read_is_not_small(self):
        self.change(new=5000)
        self.put(".work/s/base.txt", "0123456789" * 4)
        self.refused("git cannot read the range of the repo")

    def test_a_branch_that_is_not_there_is_not_small(self):
        self.refused("git cannot read the range of the repo", branch_work="gone")

    def test_a_binary_file_is_not_small(self):
        self.put("new.bin", "a\0b")
        self.save()
        self.refused("1 files without lines to count, the first is new.bin")
        while len(self.tasks) < 6:
            self.task("new.txt")
        self.evs = []
        got = self.shape()
        self.assertEqual((got.small, got.sec, got.tasks), (False, True, 6))

    def test_generated_files_count(self):
        self.put("auth.py", "# x\n# do not edit without telling ops\n" + "a\n" * 600)
        self.put("made.py", "a\n" * 10)
        self.put(".gitattributes", "made.py linguist-generated\n")
        self.save()
        got = self.shape()
        self.assertEqual((got.lines, got.small), (613, False))

    def test_a_renamed_file_counts_its_changed_lines_only(self):
        self.put("long.txt", "".join(f"{n}\n" for n in range(700)))
        self.save()
        self.put(".work/s/base.txt", git(self.d, "rev-parse", "HEAD"))
        git(self.d, "mv", "long.txt", "moved.txt")
        self.put("moved.txt", "".join(f"{n}\n" for n in range(701)))
        self.save()
        self.assertEqual(self.shape().lines, 1)


class NestedRepoTest(ShapeStage):
    def setUp(self):
        super().setUp()
        self.put(".git/info/exclude", "sub/\n")
        self.nested("sub")

    def nested(self, name):
        repo = Path(self.d, name)
        repo.mkdir()
        git(repo, "init", "-q", "-b", "master")
        self.grow(repo, 1)
        git(repo, "checkout", "-q", "-b", "stage/s")

    def grow(self, repo, lines, name="auth.py"):
        Path(repo, name).write_text("a\n" * lines, encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "x")

    def test_the_lines_of_every_repo_count(self):
        self.change(new=1)
        self.grow(f"{self.d}/sub", 599, "auth_more.py")
        self.assertEqual((self.shape().lines, self.shape().small), (600, True))
        self.grow(f"{self.d}/sub", 1, "last.py")
        self.assertEqual((self.shape().lines, self.shape().small, self.shape().sec), (601, False, True))

    def test_the_moved_commit_of_a_counted_repo_is_no_line_of_its_own(self):
        self.grow(f"{self.d}/sub", 5, "more.py")
        git(self.d, "add", "-f", "sub")
        self.save()
        self.put(
            ".work/s/patches/task-1.patch",
            "diff --git a/sub b/sub\nindex 1234567..89abcde 160000\n--- a/sub\n+++ b/sub\n@@ -1 +1 @@\n-Subproject commit 1\n+Subproject commit 2\n",
        )
        self.assertEqual((self.shape().lines, self.shape().small), (5, True))

    def test_a_patch_in_a_repo_without_the_stage_branch_contradicts_the_count(self):
        git(f"{self.d}/sub", "checkout", "-q", "master")
        git(f"{self.d}/sub", "branch", "-D", "stage/s")
        self.change(new=1)
        Path(self.d, ".work/s/patches/task-1.patch").rename(Path(self.d, ".work/s/patches/task-1__sub.patch"))
        self.refused("tasks changed code in sub, its range shows none")

    def test_an_unknown_size_has_a_security_audit_however_many_tasks(self):
        self.change(new=1)
        git(f"{self.d}/sub", "config", "init.defaultBranch", "none")
        git(f"{self.d}/sub", "branch", "-m", "master", "one")
        git(f"{self.d}/sub", "branch", "two", "one")
        self.grow(f"{self.d}/sub", 5000, "more.py")
        for count in (1, 6):
            with self.subTest(count):
                self.evs = []
                while len(self.tasks) < count:
                    self.task("new.txt")
                got = self.shape(_release_detected=True)
                self.assertEqual((got.small, got.sec, "git cannot read the range of sub" in got.why), (False, True, True))

    def test_a_change_only_in_the_nested_repo_counts(self):
        self.grow(f"{self.d}/sub", 5000, "more.py")
        self.assertEqual((self.shape().lines, self.shape().small), (5000, False))

    def test_a_nested_repo_without_the_stage_branch_is_not_part_of_the_stage(self):
        git(f"{self.d}/sub", "checkout", "-q", "master")
        git(f"{self.d}/sub", "branch", "-D", "stage/s")
        self.change(new=1)
        self.assertEqual((self.shape().lines, self.shape().small), (1, True))

    def test_one_that_cannot_be_read_is_not_small(self):
        self.change(new=1)
        git(f"{self.d}/sub", "checkout", "-q", "--orphan", "other")
        git(f"{self.d}/sub", "commit", "-q", "-m", "unrelated")
        git(f"{self.d}/sub", "branch", "-f", "stage/s", "other")
        got = self.shape()
        self.assertEqual((got.small, got.sec, got.why), (False, True, "git cannot read the range of sub"))

    def test_a_tracked_repo_whose_commit_moved_without_the_stage_branch_is_not_small(self):
        git(f"{self.d}/sub", "checkout", "-q", "master")
        git(f"{self.d}/sub", "branch", "-D", "stage/s")
        git(self.d, "add", "-f", "sub")
        self.change(new=1)
        git(self.d, "config", "diff.ignoreSubmodules", "all")  # a setting of the repo hides no change
        got = self.shape()
        self.assertEqual((got.small, got.why), (False, "sub is a repo without the stage branch"))


class FeatureStage(ShapeStage):
    """Each phase numbers its tasks from 1; the finish phase judges the tasks of all of them."""

    def setUp(self):
        super().setUp()
        self.change(new=1)
        with contextlib.redirect_stdout(io.StringIO()):
            cli_plan.main(["plan-init", "--feature", "F", "--goal", "g", "--dir", self.d])
            cli_plan.main(["phase", "--feature", "F", "--name", "a", "--goal", "a", "--done-when", "true", "--paths", "src", "--dir", self.d])
        Path(self.d, ".work/F/phases/01-a").mkdir(parents=True, exist_ok=True)
        self.a.stage = "F/phases/02-finish"
        self.put(".work/F/phases/02-finish/TASKS.md", "# f\n\n## Tasks\n\nGraph: depends\n")

    def phase(self, *kinds):
        """The first phase with one task for each of KINDS: `code`, `docs`, or `fix` for one of a fix plan. -> the shape of the finish phase."""
        where = ".work/F/phases/01-a"
        rows = "".join(f"- task-{n} x - review: task\n" for n in range(1, len(kinds) + 1))
        self.put(f"{where}/TASKS.md", f"# a\n\n## Tasks\n{rows}\nGraph: depends\n")
        for n, kind in enumerate(kinds, 1):
            name = "x.md" if kind == "docs" else "x.txt"
            self.put(f"{where}/task-{n}.md", f"# task-{n}\n{'Origin: fix-plan' if kind == 'fix' else ''}\n")
            self.put(f"{where}/patches/task-{n}.patch", f"diff --git a/{name} b/{name}\n--- a/{name}\n+++ b/{name}\n@@ -1 +1 @@\n-a\n+b\n")
        return self.final()

    def final(self):
        tm = f"{self.d}/.work/{self.a.stage}/TASKS.md"
        self.tasks = graph._final_tasks(tm, parse_tasks(tm))
        return self.shape()


class FinishPhaseTest(FeatureStage):
    def test_documents_and_fix_tasks_of_earlier_phases_do_not_count(self):
        got = self.phase("code", "code", "code", "code", "docs", "docs", "docs", "docs", "fix", "fix")
        self.assertEqual((got.tasks, got.doc_tasks, got.small), (4, 4, True))

    def test_fix_tasks_of_the_finish_phase_hide_no_earlier_task(self):
        self.put(f".work/{self.a.stage}/TASKS.md", "# f\n\n## Tasks\n- task-1 x - review: task\n- task-2 x - review: task\n\nGraph: depends\n")
        for n in (1, 2):
            self.put(f".work/{self.a.stage}/task-{n}.md", "# x\nOrigin: fix-plan\n")
        got = self.phase(*["code"] * 7)
        self.assertEqual((got.tasks, got.small), (7, False))


class ReplannedPhaseTest(FeatureStage):
    """An earlier phase that is planned again after the audits of the finish phase is new work for it, although its tasks have the old numbers."""

    def audited(self):
        self.assertTrue(self.phase("code", "code").small)
        self.evs.append({"ev": "dispatch", "task": "audit-arch", "role": "arch-auditor"})
        self.change(more=700)
        self.assertTrue(self.final().small)

    def init(self):
        with contextlib.redirect_stdout(io.StringIO()):
            cli_plan.main(["stage-init", "--stage", "F/phases/01-a", "--goal", "g", "--archive", "--dir", self.d])

    def test_with_the_old_folder_moved_aside(self):
        self.audited()
        append_event(f"{self.d}/.work/F/phases/01-a/orch.jsonl", {"ev": "report", "id": "a1", "task": "cleanup", "verdict": "DONE"})
        os.utime(f"{self.d}/.work/F/phases/01-a/TASKS.md", (1, 1))
        self.init()
        self.assertEqual(len(list(Path(self.d, ".work/F/phases").glob("01-a-*"))), 1)
        self.assertFalse(Path(self.d, ".work/F/phases/01-a/orch.jsonl").exists())  # a stage that never ran has no log
        got = self.phase("code", "code")
        self.assertEqual((got.small, got.planned), (False, ("F/phases/01-a#1/task-1", "F/phases/01-a#1/task-2")))

    def test_only_a_folder_that_was_moved_aside_counts(self):
        for name in ("01-a-foo", "01-a-20270101-120000-old", "01-ab-20270101-120000"):
            Path(self.d, ".work/F/phases", name).mkdir()
        self.assertEqual(times_replanned(f"{self.d}/.work/F/phases/01-a"), 0)
        self.assertEqual(self.phase("code").planned, ("F/phases/01-a/task-1",))
        Path(self.d, ".work/F/phases/01-a-20270101-120000").mkdir()
        self.assertEqual(times_replanned(f"{self.d}/.work/F/phases/01-a/"), 1)


class SettingsTest(ShapeStage):
    def test_a_limit_that_is_no_count_or_a_list_that_is_none_stops_the_load(self):
        for key, value in (
            (SMALL_BATCH_KEY, "five"),
            (SMALL_AUDIT_LINES_KEY, 2.5),
            (SMALL_AUDIT_LINES_KEY, -1),
            (AUDIT_DOCUMENTS_KEY, "*.md"),
            (INSTRUCTION_FILES_KEY, [1]),
            *((INSTRUCTION_FILES_KEY, [entry]) for entry in ("", "./", "/x", "../x", "a//b", "././a")),
        ):
            with self.subTest(key=key, value=value):
                self.put("pipeline.local.json", json.dumps({key: value}))
                with self.assertRaisesRegex(ConfigError, key.removeprefix("audit_") if value and isinstance(value, list) and value != [1] else key):
                    project(self.d)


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
        self.assertEqual((self.shape().tasks, self.shape().doc_tasks), (5, 0))

    def test_a_patch_that_was_cut_or_renames_code_makes_no_documents_task(self):
        self.task("docs/new.md")
        self.task("docs/new.md")
        self.change(new=1)
        path = Path(self.d, ".work/s/patches/task-2.patch")
        text = path.read_text(encoding="utf-8")
        for changed in (text + "+" * 1_000_000, text.replace("--- a/", "rename from code.txt\nrename to docs/new.md\n--- a/")):
            path.write_text(changed, encoding="utf-8")
            self.evs = []
            self.assertEqual((self.shape().tasks, self.shape().doc_tasks), (2, 1))

    def test_a_file_name_git_writes_in_quotes_is_read(self):
        git(self.d, "checkout", "-q", "-b", "job")
        for name in ("src/m\u00fcll.py", 'a "b"\\c.py', "docs/\u00fc.md"):
            self.put(name, "a\n")
        self.save()
        text = git(self.d, "diff", "stage/s", "job")
        self.assertIn('+++ "b/src/m\\303\\274ll.py"', text)
        self.assertEqual(sorted(files_in(text)), ['a "b"\\c.py', "docs/\u00fc.md", "src/m\u00fcll.py"])
        self.task("x")
        self.put(".work/s/patches/task-2.patch", "diff --git a/docs/a.md b/docs/a.md\n--- a/docs/a.md\n+++ b/docs/a.md\n@@ -1 +1 @@\n-a\n+b\n" + text)
        self.change(new=1)
        self.assertEqual((self.shape().tasks, self.shape().doc_tasks), (2, 0))

    def test_a_renamed_document_with_a_quoted_name_is_a_document(self):
        self.task("x")
        text = 'diff --git "a/docs/\\303\\274.md" b/docs/u.md\nsimilarity index 100%\nrename from "docs/\\303\\274.md"\nrename to docs/u.md\n'
        self.assertEqual(files_in(text), ["docs/u.md"])
        self.put(".work/s/patches/task-2.patch", text)
        self.change(new=1)
        self.assertEqual((self.shape().tasks, self.shape().doc_tasks), (1, 1))

    def test_a_patch_that_changes_a_file_mode_only_contradicts_nothing(self):
        self.put(".work/s/patches/task-1.patch", "diff --git a/old.txt b/old.txt\nold mode 100644\nnew mode 100755\n")
        Path(self.d, "old.txt").chmod(0o755)
        self.save()
        self.assertEqual((self.shape().small, self.shape().lines), (True, 0))

    def test_a_file_the_patch_does_not_name_counts_as_code(self):
        self.task("docs/new.md")
        path = Path(self.d, ".work/s/patches/task-2.patch")
        path.write_text(path.read_text(encoding="utf-8") + "diff --git something else\n", encoding="utf-8")
        self.change(new=1)
        self.assertEqual((self.shape().tasks, self.shape().doc_tasks), (2, 0))

    def test_how_an_entry_of_the_instruction_files_matches(self):
        for entry, yes, no in (
            ("prompts", ("prompts/a.md", "x/prompts/b/a.md", "prompts"), ("my-prompts/a.md",)),
            ("RULES.md", ("RULES.md", "x/RULES.md"), ("MY-RULES.md",)),
            ("./prompts/", ("prompts/a.md", "prompts/b/a.md"), ("x/prompts/a.md",)),
            ("./RULES.md", ("RULES.md",), ("x/RULES.md",)),
            ("x/prompts", ("x/prompts/a.md",), ("x/prompts-old/a.md", "prompts/a.md")),
            ("x/*.md", ("x/a.md",), ("a.md",)),
            ("**/x.md", ("x.md", "a/x.md", "a/b/x.md"), ("y.md", "ax.md")),
            ("**/prompts/", ("prompts/a.md", "a/b/prompts/c/x.md"), ("my-prompts/a.md",)),
            ("*/prompts/", ("x/prompts/a.md",), ("prompts/a.md",)),
        ):
            for name in (*yes, *no):
                with self.subTest(entry=entry, name=name):
                    self.assertEqual(is_audit_document({AUDIT_DOCUMENTS_KEY: ["*"], INSTRUCTION_FILES_KEY: [entry]}, name), name in no)

    def test_instructions_for_agents_count_as_code(self):
        steers = {INSTRUCTION_FILES_KEY: ["agents/", "RULES.md"]}
        self.task("agents/a.md")
        self.put("agents/a.md", "a\n" * 400)
        self.put("RULES.md", "a\n" * 200)
        self.put("docs/agents/a.md", "a\n" * 50)
        self.save()
        got = self.shape(**steers)
        self.assertEqual((got.small, got.tasks, got.lines, got.doc_lines), (True, 2, 600, 50))
        self.put("agents/b.md", "a\n")
        self.save()
        got = self.shape(**steers)
        self.assertEqual((got.small, got.sec, got.lines), (False, True, 601))

    def test_a_stage_of_many_prompts_is_not_small(self):
        for code, prompts, lines in ((1, 20, 20000), (0, 5, 5000)):
            with self.subTest(prompts=prompts):
                self.tasks, self.evs = [], []
                for _ in range(code):
                    self.task("code.txt")
                for _ in range(prompts):
                    self.task("agents/a.md")
                self.put("agents/a.md", "a\n" * lines)
                self.save()
                got = self.shape(**{INSTRUCTION_FILES_KEY: ["agents/"]})
                self.assertEqual((got.small, got.sec, got.tasks, got.lines), (False, True, code + prompts, lines))

    def test_a_document_moved_out_of_the_instructions_counts(self):
        self.put("agents/a.md", "".join(f"{n}\n" for n in range(100)))
        self.save()
        self.put(".work/s/base.txt", git(self.d, "rev-parse", "HEAD"))
        Path(self.d, "docs").mkdir()
        git(self.d, "mv", "agents/a.md", "docs/a.md")
        self.put("docs/a.md", "".join(f"{n}\n" for n in range(101)))
        self.save()
        got = self.shape(**{INSTRUCTION_FILES_KEY: ["agents/"]})
        self.assertEqual((got.lines, got.doc_lines), (1, 0))

    def test_the_repo_of_the_pipeline_names_its_own_instructions(self):
        self.assertEqual(project(self.d)[INSTRUCTION_FILES_KEY], [])
        self.d = tracked_mkdtemp()  # the settings of a folder are read once
        for name in ("agent-pipeline/agents/a.md", "scripts/sync-claude-config.sh"):
            self.put(name, "x\n")
        self.assertEqual(project(self.d)[INSTRUCTION_FILES_KEY], ["agent-pipeline/", "CLAUDE.md", "AUDIT.md"])

    def test_the_project_says_what_a_document_is(self):
        self.change(new=3, docs=4)
        self.assertEqual(self.shape(**{WEB_CHECK_SKIP_KEY: ["*.txt"]}).lines, 3)  # the list of the web check says nothing here
        got = self.shape(**{AUDIT_DOCUMENTS_KEY: ["*.txt"]})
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
    """What the record in the log holds for, and what makes the next step measure again."""

    PLAIN, RISKY = "a\n", "subprocess.run(cmd, shell=True)\n"
    FIX = "Origin: fix-plan\n"

    def grow(self, text, name="grown.py"):
        self.put(name, text)
        self.save()

    def audited(self, *roles):
        """The stage has its shape and its audits by ROLES ran. -> the shape."""
        got = self.shape()
        self.evs += [{"ev": "dispatch", "task": f"audit-{role}", "role": role} for role in roles or ("arch-auditor",)]
        return got

    def no_branch(self):
        git(self.d, "checkout", "-q", "master")
        git(self.d, "branch", "-D", "stage/s")

    def no_files(self, *ids):
        for task in self.tasks:
            if not ids or task["id"] in ids:
                Path(self.d, ".work/s", f"{task['id']}.md").unlink()

    def big(self):
        """A stage that is not small and has no security audit, whose arch audit ran."""
        for _ in range(7):
            self.task("code.txt")
        self.grow(self.PLAIN * 700)
        got = self.audited()
        self.assertEqual((got.small, got.sec, got.tasks), (False, False, 8))
        return got

    def test_it_survives_the_branch_and_the_task_files(self):
        self.change(new=1)
        first = self.shape()
        self.assertEqual((first.small, first.sec, first.planned), (True, False, ("s/task-1",)))
        append_event(f"{self.d}/.work/s/orch.jsonl", {"ev": "dispatch", "task": "audit-arch", "role": "arch-auditor"})
        self.no_branch()
        for _ in range(6):
            self.task("code.txt", head=self.FIX)
        for gone in (False, True):
            with self.subTest(files_gone=gone):
                if gone:
                    self.no_files()
                self.evs = read_jsonl(f"{self.d}/.work/s/orch.jsonl")
                self.assertEqual(self.shape(), first)
                self.assertEqual([e["ev"] for e in self.evs], [EV_AUDIT_SHAPE, "dispatch"])
        self.assertNotIn("task", self.evs[0])

    def test_it_holds_before_any_audit_too_when_nothing_can_be_measured(self):
        self.change(new=1)
        first = self.shape()
        for how in (self.no_files, self.no_branch):
            with self.subTest(how.__name__):
                how()
                self.assertEqual((self.shape(), len(self.evs)), (first, 1))
                self.task("code.txt", head=self.FIX)  # a file is there again, and it is no planned work
        git(self.d, "checkout", "-q", "-b", "stage/s")  # merged: the branch is there and holds no change any more
        self.assertEqual((self.shape(), len(self.evs)), (first, 1))

    def test_a_fix_task_whose_file_is_gone_does_not_count_either(self):
        self.change(new=1)
        self.assertEqual(self.shape().tasks, 1)
        for _ in range(6):
            self.task("code.txt", head=self.FIX)
        self.no_files("task-3", "task-4")
        self.change(more=1)
        self.assertEqual((self.shape().tasks, self.shape().lines), (1, 2))

    def test_until_an_audit_starts_it_is_measured_again_and_the_newest_counts(self):
        self.change(new=1)
        self.assertEqual([self.shape().small, self.shape().small, len(self.evs)], [True, True, 1])  # the same answer adds no event
        self.change(more=700)
        self.assertFalse(self.audited("arch-auditor", "sec-auditor").small)
        self.change(last=1)
        self.assertEqual((self.shape().small, self.shape().lines, len(self.evs)), (False, 701, 4))

    def test_fix_rounds_of_a_small_stage_change_nothing(self):
        self.change(new=1)
        first = self.audited()
        for _ in range(6):
            self.task("code.txt", head=self.FIX)
        self.grow(self.RISKY * 700)
        self.assertEqual(self.shape(), first)

    def test_a_new_planned_task_is_measured_with_all_of_the_stage(self):
        self.change(new=1)
        self.audited()
        for _ in range(6):
            self.task("code.txt")
        self.grow(self.RISKY * 700)
        got = self.shape()
        self.assertEqual((got.small, got.sec, got.tasks, got.lines), (False, True, 7, 701))
        self.assertEqual((got.planned, self.evs[-1]["planned"]), (tuple(f"s/task-{n}" for n in range(1, 8)),) * 2)
        self.assertEqual((self.shape(), len(self.evs)), (got, 3))

    def test_without_any_task_file_nothing_is_measured(self):
        self.change(new=1)
        first = self.shape()
        self.no_files()
        self.change(more=700)
        self.assertEqual((self.shape(), len(self.evs)), (first, 1))

    def test_a_fix_task_without_its_file_is_no_new_work(self):
        self.change(new=1)
        first = self.audited()
        self.task("code.txt", head=self.FIX)
        self.task("code.txt", head=self.FIX)
        self.no_files("task-2")
        self.grow(self.RISKY * 700)
        self.assertEqual((self.shape(), len(self.evs)), (first, 2))

    def test_little_new_work_after_an_audit_or_its_skip_is_not_small(self):
        starts = ({"ev": "dispatch", "task": "audit-arch", "role": "arch-auditor"}, {"ev": "skip", "task": "audit-arch"})
        self.change(new=1)
        for start in starts:
            for again in ([], [{"ev": EV_PLANNED}]):
                for text, sec in ((self.PLAIN, False), (self.RISKY, True)):
                    with self.subTest(start=start["ev"], again=bool(again), sec=sec):
                        self.evs = []
                        del self.tasks[1:]
                        self.grow(self.PLAIN)
                        self.assertTrue(self.shape().small)
                        self.evs += [start, *again]
                        self.task("code.txt")
                        self.grow(text)
                        for _ in range(2):  # the second answer comes from the record of the first
                            got = self.shape()
                            self.assertEqual((got.small, got.sec, got.tasks, got.why), (False, sec, 2, audit_shape.AUDITED))

    def test_a_stage_planned_again_before_any_audit_can_be_small(self):
        self.change(new=1)
        self.shape()
        self.evs.append({"ev": EV_PLANNED})
        self.task("code.txt")
        self.assertTrue(self.shape().small)

    def test_new_work_that_touches_security_adds_the_audit_of_a_stage_that_is_not_small(self):
        self.big()
        self.task("code.txt")
        self.grow(self.RISKY, "more.py")
        got = self.shape()
        self.assertEqual((got.small, got.sec, got.tasks), (False, True, 9))

    def test_a_new_planned_task_nobody_can_measure_has_a_security_audit(self):
        self.change(new=1)
        self.audited()
        self.task("code.txt")
        self.no_branch()
        self.assertEqual((self.shape().small, self.shape().sec), (False, True))

    def test_new_work_takes_no_audit_away(self):
        self.change(new=1)
        for sec in (True, False):
            with self.subTest(sec=sec):
                self.evs = []
                with mock.patch.object(audit_shape, "sec_audit_needed", return_value=sec):
                    got = self.shape(**{SMALL_BATCH_KEY: 0})
                self.assertEqual((got.small, got.sec), (False, sec))
                self.evs.append({"ev": "dispatch", "task": "audit-arch", "role": "arch-auditor"})
                self.task("code.txt")
                got = self.shape()
                self.assertEqual((got.small, got.sec, got.why), (False, sec, audit_shape.AUDITED))

    def test_a_later_round_that_touches_security_gets_its_audit_in_a_stage_that_is_not_small(self):
        first = self.big()
        self.task("code.txt", head=self.FIX)
        self.change(more=5)
        self.assertEqual((self.shape(), len(self.evs)), (first, 2))
        self.grow(self.RISKY * 800, "more.py")
        got = self.shape()
        self.assertEqual((got.small, got.sec, got.tasks, got.planned), (False, True, 8, first.planned))
        self.assertIn(audit_shape.LATER_SECURITY, got.why)
        self.assertEqual((self.shape(), len(self.evs)), (got, 3))

    def test_a_diff_that_is_gone_touches_no_security(self):
        first = self.big()
        self.no_branch()
        self.assertEqual((self.shape(), len(self.evs)), (first, 2))

    def nested(self):
        """-> another repo of the workspace, with a plain line on the stage branch."""
        self.put(".git/info/exclude", "sub/\n")
        repo = Path(self.d, "sub")
        for name in ("master", "stage/s"):
            if name == "master":
                repo.mkdir()
                git(repo, "init", "-q", "-b", name)
            else:
                git(repo, "checkout", "-q", "-b", name)
            Path(repo, "plain.txt").write_text(name, encoding="utf-8")
            git(repo, "add", "-A")
            git(repo, "commit", "-q", "-m", "x")
        return repo

    def test_another_repo_that_git_cannot_read_touches_no_security(self):
        first, repo = self.big(), self.nested()
        git(repo, "checkout", "-q", "--orphan", "other")
        git(repo, "commit", "-q", "-m", "unrelated")
        git(repo, "branch", "-f", "stage/s", "other")
        self.assertEqual((self.shape(), len(self.evs)), (first, 2))

    def test_it_holds_when_only_the_branch_of_the_audited_repo_is_gone(self):
        self.change(new=1)
        self.nested()
        first = self.shape()
        self.assertEqual((first.small, first.lines), (True, 3))
        self.no_branch()
        self.assertEqual((self.shape(), len(self.evs)), (first, 1))

    def test_a_later_round_that_changes_instructions_or_another_repo_touches_security(self):
        first, repo = self.big(), self.nested()
        self.assertEqual(self.shape(), first)
        self.put("agents/a.md", "a\n")
        self.save()
        self.assertEqual(self.shape(), first)
        before = list(self.evs)
        self.assertTrue(self.shape(**{INSTRUCTION_FILES_KEY: ["agents/"]}).sec)
        self.evs = before
        Path(repo, "more.py").write_text(self.RISKY, encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "x")
        self.assertTrue(self.shape().sec)

    def test_a_stage_that_is_planned_again_starts_anew(self):
        self.change(new=1)
        self.audited()
        self.evs.append({"ev": EV_PLANNED})
        self.grow(self.RISKY * 700)
        got = self.shape()
        self.assertEqual((got.small, got.sec, got.lines), (False, True, 701))

    def test_planning_a_stage_again_in_place_is_written_to_its_log(self):
        log = Path(self.d, ".work/s/orch.jsonl")
        self.put(".work/s/TASKS.md", "# s\n\n## Tasks\n\nGraph: depends\n")
        for had_log in (False, True):
            with self.subTest(had_log=had_log), contextlib.redirect_stdout(io.StringIO()):
                if had_log:
                    append_event(str(log), {"ev": "dispatch", "task": "audit-arch", "role": "arch-auditor"})
                cli_plan.main(["stage-init", "--stage", "s", "--goal", "g", "--archive", "--dir", self.d])
                self.assertEqual([e["ev"] for e in read_jsonl(str(log))] if log.exists() else None, ["dispatch", EV_PLANNED] if had_log else None)

    def test_the_arch_audit_covers_security_unless_a_sec_audit_ran_for_the_same_plan(self):
        sec = {"ev": "dispatch", "task": "audit-sec", "role": "sec-auditor"}
        for evs, covers in (([], True), ([sec], False), ([sec, {"ev": EV_PLANNED}], True), ([{"ev": EV_PLANNED}, sec], False)):
            with self.subTest(evs):
                self.assertEqual(covers_security("arch-auditor", evs), covers)

    def test_an_early_skip_of_the_merge_does_not_fix_the_shape(self):
        self.change(new=1)
        self.assertTrue(self.shape().small)
        self.evs.append({"ev": "skip", "task": "master-merged"})
        self.change(more=700)
        self.assertEqual((self.shape().small, self.shape().lines), (False, 701))

    def test_a_skipped_audit_fixes_the_shape(self):
        self.change(new=1)
        skip = {"ev": "skip", "task": "audit-arch"}
        for before in (True, False):  # the skip comes after the first measure, or before any
            with self.subTest(before=before):
                self.evs = [] if before else [skip]
                self.assertTrue(self.shape().small)
                if before:
                    self.evs.append(skip)
                self.change(more=700)
                self.assertEqual((self.shape().small, self.shape().lines), (True, 1))
                git(self.d, "reset", "-q", "--hard", "HEAD~1")

    def test_a_record_that_lists_no_tasks_holds_only_when_one_of_their_files_is_gone(self):
        self.task("code.txt")
        self.grow(self.RISKY * 700)
        by_audits = [{"ev": "dispatch", "task": "audit-arch", "role": "arch-auditor"}]
        for name, evs in (("no record", by_audits), ("no list", [{"ev": EV_AUDIT_SHAPE, "small": True, "sec": False}, *by_audits])):
            with self.subTest(name):
                self.evs = list(evs)
                self.assertEqual((self.shape().small, self.shape().sec, self.shape().tasks), (False, True, 2))
                text = Path(self.d, ".work/s/task-1.md").read_text(encoding="utf-8")
                self.no_files("task-1")
                self.evs = list(evs)
                self.assertEqual((self.shape().small, self.shape().sec, self.evs), (True, False, evs))
                self.put(".work/s/task-1.md", text)
        self.no_branch()
        self.evs = list(by_audits)
        self.assertEqual((self.shape().small, self.evs), (True, by_audits))

    def test_a_log_without_a_record_tells_it_by_its_audits(self):
        self.no_files()
        for roles, small, sec in ((["arch-auditor"], True, False), (["arch-auditor", "sec-auditor"], False, True)):
            with self.subTest(roles):
                self.evs = [{"ev": "dispatch", "task": f"audit-{r}", "role": r} for r in roles]
                self.assertEqual((self.shape().small, self.shape().sec), (small, sec))


if __name__ == "__main__":
    unittest.main()
