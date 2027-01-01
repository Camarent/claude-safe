"""task_text Covers header: the header decides the e2e fact when it is valid; the Done prose is read only when it is absent or invalid."""

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, task_text
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp

E2E_PROSE = "Done: C1: the end-to-end checkout flow runs in a browser against the running server and passes"
UNIT_PROSE = "Done: C1: the helper returns the right value; proven by test_helper.py"


def _task(*header_and_done: str) -> str:
    return "# task-1: Example\n" + "\n".join(header_and_done) + "\nGoal: check the flow\nTest: cs-qrun -- pytest x.py\n"


class CoversGivesSetTest(unittest.TestCase):
    def test_header_names_values_as_set(self):
        self.assertEqual(task_text.covers(_task("Covers: e2e, mock")), {"e2e", "mock"})

    def test_none_alone_gives_empty_set(self):
        self.assertEqual(task_text.covers(_task("Covers: none")), set())

    def test_absent_header_gives_none(self):
        self.assertIsNone(task_text.covers(_task(UNIT_PROSE)))

    def test_empty_value_gives_none(self):
        self.assertIsNone(task_text.covers(_task("Covers:")))

    def test_unknown_value_gives_none(self):
        self.assertIsNone(task_text.covers(_task("Covers: e2e, bogus")))

    def test_none_mixed_with_value_gives_none(self):
        self.assertIsNone(task_text.covers(_task("Covers: none, e2e")))

    def test_fenced_header_is_ignored(self):
        text = _task("```", "Covers: none", "```", E2E_PROSE)
        self.assertIsNone(task_text.covers(text))


class DeclaredTest(unittest.TestCase):
    def test_true_when_header_names_value(self):
        self.assertTrue(task_text.declared(_task("Covers: e2e"), "e2e"))

    def test_false_when_header_names_other_values(self):
        self.assertFalse(task_text.declared(_task("Covers: mock"), "e2e"))

    def test_none_when_header_absent(self):
        self.assertIsNone(task_text.declared(_task(UNIT_PROSE), "e2e"))


class E2eTaskTest(unittest.TestCase):
    def test_header_e2e_wins_over_other_prose(self):
        self.assertTrue(task_text.e2e_task(_task("Covers: e2e, mock", UNIT_PROSE)))

    def test_header_none_wins_over_e2e_prose(self):
        self.assertFalse(task_text.e2e_task(_task("Covers: none", E2E_PROSE)))

    def test_absent_header_reads_done_prose(self):
        self.assertTrue(task_text.e2e_task(_task(E2E_PROSE)))
        self.assertFalse(task_text.e2e_task(_task(UNIT_PROSE)))

    def test_unknown_value_reads_done_prose(self):
        self.assertTrue(task_text.e2e_task(_task("Covers: e2e, bogus", E2E_PROSE)))
        self.assertFalse(task_text.e2e_task(_task("Covers: bogus", UNIT_PROSE)))

    def test_fenced_header_is_ignored(self):
        self.assertTrue(task_text.e2e_task(_task("```", "Covers: none", "```", E2E_PROSE)))


class HasE2eTaskTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stage = tmp.name

    def _write(self, tid: str, text: str) -> None:
        with open(os.path.join(self.stage, tid + ".md"), "w", encoding="utf-8") as handle:
            handle.write(text)

    def test_header_task_in_later_wave_counts(self):
        self._write("task-1", _task(UNIT_PROSE))
        self._write("task-2", _task("Covers: e2e"))
        ents = [{"id": "task-1", "wave": 1}, {"id": "task-2", "wave": 2}]
        self.assertTrue(task_text.has_e2e_task(self.stage, ents))

    def test_prose_task_with_retry_addendum_counts(self):
        self._write("task-1", _task(UNIT_PROSE, "## ADDENDUM", E2E_PROSE))
        ents = [{"id": "task-1", "wave": 1}]
        self.assertTrue(task_text.has_e2e_task(self.stage, ents))

    def test_audit_fix_task_never_counts_when_skipped(self):
        self._write("task-1", _task("Audit-fix: yes", "Covers: e2e"))
        ents = [{"id": "task-1", "wave": 1}]
        self.assertFalse(task_text.has_e2e_task(self.stage, ents, skip_fix=True))


if __name__ == "__main__":
    unittest.main()


FLAGS = "no-merge no-test no-audit no-retro no-index no-push no-clean"
COVERS_LINE = "Covers: e2e, per_file"
DECOY_DONE = "Done: C1 the note quotes Covers: e2e and nothing else"


class CoversWriteTest(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)

    def repo(self):
        d = tracked_mkdtemp()
        subprocess.run(["git", "-C", d, "init", "-q"], check=True)  # plan check wants Predicted paths inside a git repo
        Path(d, "pipeline.local.json").write_text(json.dumps({"gate": False, "testrun": False, "qualityrun": False}), encoding="utf-8")
        self.assertEqual(self.p(d, "stage-init", "--stage", "s", "--goal", "g", "--flags", FLAGS)[0], 0)
        return d

    def p(self, d, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli_plan.main([*argv, "--dir", d])
        return rc, out.getvalue(), err.getvalue()

    def task_text(self, d):
        return Path(d, ".work", "s", "task-1.md").read_text(encoding="utf-8")

    def add_task(self, d, *extra, done="ok"):
        argv = ["task", "--stage", "s", "--id", "1", "--title", "Do it", "--paths", "b/y.js", "--test", "t", "--done", done, *extra]
        rc, _, err = self.p(d, *argv)
        self.assertEqual(rc, 0, err)

    def edit(self, d, *pairs):
        argv = ["edit-task", "--stage", "s", "--id", "1"]
        for field, value in pairs:
            argv += ["--field", field, "--value", value]
        return self.p(d, *argv)

    def batch(self, d, entries):
        path = Path(d, "tasks.json")
        path.write_text(json.dumps(entries), encoding="utf-8")
        return self.p(d, "batch", "--stage", "s", "--file", str(path))

    def test_task_covers_flag_writes_one_line_in_value_order(self):
        d = self.repo()
        self.add_task(d, "--covers", "per_file,e2e")
        self.assertIn(f"\n{COVERS_LINE}\n", self.task_text(d))
        self.assertEqual(task_text.covers(self.task_text(d)), {"e2e", "per_file"})

    def test_task_without_covers_flag_writes_no_covers_line(self):
        d = self.repo()
        self.add_task(d)
        self.assertNotIn("Covers:", self.task_text(d))

    def test_batch_covers_list_and_string_write_the_same_line(self):
        base = {"id": "1", "title": "Do it", "paths": "b/y.js", "test": "t", "done": "ok"}
        for value in (["e2e", "per_file"], "e2e,per_file"):
            with self.subTest(value=value):
                d = self.repo()
                rc, _, err = self.batch(d, [{**base, "covers": value}])
                self.assertEqual(rc, 0, err)
                self.assertIn(f"\n{COVERS_LINE}\n", self.task_text(d))

    def test_edit_task_replaces_covers_line_and_leaves_decoy_done_line(self):
        d = self.repo()
        self.add_task(d, "--covers", "e2e", done=DECOY_DONE)
        rc, _, err = self.edit(d, ("covers", "none"))
        self.assertEqual(rc, 0, err)
        text = self.task_text(d)
        self.assertIn("\nCovers: none\n", text)
        self.assertNotIn("\nCovers: e2e\n", text)
        self.assertIn(DECOY_DONE, text)

    def test_edit_task_adds_covers_line_after_predicted_paths_when_missing(self):
        d = self.repo()
        self.add_task(d, done=DECOY_DONE)
        rc, _, err = self.edit(d, ("covers", "per_file,e2e"))
        self.assertEqual(rc, 0, err)
        text = self.task_text(d)
        self.assertIn(f"Predicted paths: b/y.js\n{COVERS_LINE}\n", text)
        self.assertEqual(text.count("Covers:"), 2)  # the new line and the one quoted in the Done line
        self.assertIn(DECOY_DONE, text)

    def test_unknown_or_mixed_none_value_is_refused_before_any_write(self):
        d = self.repo()
        self.add_task(d, "--covers", "e2e")
        before = self.task_text(d)
        for bad in ("bogus", "none,e2e", "e2e,bogus", ""):
            with self.subTest(value=bad):
                rc, _, err = self.edit(d, ("covers", bad))
                self.assertEqual(rc, 2, err)
                self.assertEqual(self.task_text(d), before)

    def test_bad_covers_on_task_and_batch_write_nothing(self):
        d = self.repo()
        rc, _, err = self.p(d, "task", "--stage", "s", "--id", "1", "--title", "Do it", "--paths", "b/y.js", "--test", "t", "--done", "ok", "--covers", "bogus")
        self.assertEqual(rc, 2, err)
        self.assertFalse(Path(d, ".work", "s", "task-1.md").exists())
        rc, _, err = self.batch(d, [{"id": "1", "title": "Do it", "paths": "b/y.js", "test": "t", "done": "ok", "covers": "none,e2e"}])
        self.assertEqual(rc, 2, err)
        self.assertFalse(Path(d, ".work", "s", "task-1.md").exists())

    def test_covers_line_survives_depends_wave_move_and_done_edit(self):
        d = self.repo()
        self.add_task(d, "--covers", "e2e,per_file")
        self.add_task(d, "--covers", "e2e,per_file")  # same id written again with --covers
        self.assertIn(COVERS_LINE, self.task_text(d))
        rc, _, err = self.edit(d, ("done", "C1 the flow runs"))
        self.assertEqual(rc, 0, err)
        self.assertIn(COVERS_LINE, self.task_text(d))
        self.p(d, "task", "--stage", "s", "--id", "2", "--title", "Do 2", "--paths", "b/z.js", "--test", "t", "--done", "ok")
        rc, _, err = self.p(d, "edit-task", "--stage", "s", "--id", "1", "--depends", "2")
        self.assertEqual(rc, 0, err)
        self.assertIn(COVERS_LINE, self.task_text(d))
