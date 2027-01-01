"""Task lines: the plain list item is what we write; old boxed lines still parse."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import graph_problems, plan_check_stage, plan_rows, tasks
from pipeline import plan_files as pf

# Task ids as constants: asserts build their expected text from these, not from literals.
ID_FIRST = "task-1"
ID_SECOND = "task-2"
ID_PREV = "task-0"
PLAIN = f"- {ID_FIRST} Build the a module - review: task\n"
BOXED = f"- [ ] {ID_FIRST} Build the a module - review: task - depends: ops-1\n"
GRAPH = "\n## Graph\nGraph: depends\nflags: no-merge\n"


def _entry(**kw):
    e = {"id": ID_FIRST, "title": "Build the a module", "owner": "", "review": "", "depends": []}
    e.update(kw)
    return e


class TaskLineFormatTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="tlf-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.path = os.path.join(self.dir, "TASKS.md")

    def _write(self, text):
        with open(self.path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_writer_emits_plain_bullet_without_box(self):
        line = pf.bullet(_entry(depends=[ID_PREV]))
        self.assertEqual(line, f"- {ID_FIRST} Build the a module - review: task - depends: {ID_PREV}")
        self.assertNotIn("[", line)

    def test_writer_keeps_type_in_row_and_reader_reads_it_back(self):
        line = pf.bullet(_entry(type="webtest", depends=[ID_PREV]))
        self.assertEqual(line, f"- {ID_FIRST} Build the a module - review: task - type: webtest - depends: {ID_PREV}")
        m = pf.BULLET.match(line)
        assert m is not None
        self.assertEqual(m[4], "webtest")  # reader group 4 is the Type
        self.assertNotIn("type:", pf.bullet(_entry()))  # no Type given: the row stays as before

    def test_plain_and_boxed_bullets_match_reader_regex(self):
        for line in (PLAIN, BOXED):
            m = pf.BULLET.match(line.rstrip("\n"))
            self.assertIsNotNone(m, line)
            assert m is not None
            self.assertEqual(m[1], ID_FIRST)
            self.assertEqual(m[2], "Build the a module")

    def test_task_row_accepts_both_forms(self):
        for line in (PLAIN, BOXED, f"- [x] {ID_FIRST} Build\n", f"* {ID_FIRST} Build\n"):
            row = tasks.task_row(line)
            self.assertEqual(row["id"], ID_FIRST, line)

    def test_manual_step_accepts_both_forms(self):
        for line in ("- ops-1 manual: rotate the key\n", "- [ ] ops-1 manual: rotate the key\n", "- [X] ops-1 manual: rotate the key\n"):
            row = tasks.task_row(line)
            self.assertEqual(row["id"], "ops-1", line)
            self.assertEqual(row["manual"], "rotate the key")

    def test_parse_tasks_plain_and_boxed_with_graph_order(self):
        second = f"{ID_SECOND} Second - review: task - depends: {ID_FIRST}\n"
        graph = "\n## Graph\nGraph: depends\nflags: no-merge\n"
        for body in (PLAIN + f"- {second}", BOXED + f"- [ ] {second}"):
            self._write("## Tasks\n" + body + graph)
            rows = tasks.parse_tasks(self.path)
            self.assertEqual([r["id"] for r in rows], [ID_FIRST, ID_SECOND])

    def test_parse_tasks_plain_manual_step_in_graph(self):
        self._write("## Tasks\n" + PLAIN + "- ops-1 manual: apply the forms\n" + GRAPH)
        rows = tasks.parse_tasks(self.path)
        self.assertEqual([r["id"] for r in rows], [ID_FIRST, "ops-1"])
        self.assertEqual(rows[1]["manual"], "apply the forms")

    def test_a_rewrite_keeps_the_form_line_that_stood_under_the_graph_heading(self):
        self._write("# Stage: s\n\n## Tasks\n" + PLAIN + "\n## Graph\nGraph: depends\n")
        pf.write_tasks(self.dir, pf.read_entries(self.dir))
        self.assertIsNone(tasks.form_problem(self.path))

    def test_a_rewrite_of_a_file_without_tasks_adds_the_form_line(self):
        for start in ("", "# Stage: s\nGoal: g\nflags: no-merge\n"):
            with self.subTest(start):
                self._write(start)
                pf.write_tasks(self.dir, [_entry()])
                self.assertIsNone(tasks.form_problem(self.path))
                self.assertEqual([e["id"] for e in pf.read_entries(self.dir)], [ID_FIRST])

    def test_a_rewrite_does_not_pass_off_an_old_plan_as_the_new_form(self):
        self._write(f"# Stage: s\n\n## Tasks\n- {ID_FIRST} Build - review: wave W1\n\n## Graph\nwave 1: {ID_FIRST}\n")
        pf.write_tasks(self.dir, pf.read_entries(self.dir))
        self.assertIsNotNone(tasks.form_problem(self.path))  # its order was in the waves: it must be planned again

    def test_read_entries_keeps_the_tasks_of_a_finished_old_plan(self):
        self._write(
            f"## Tasks\n- {ID_FIRST} Build - owner: haiku - review: wave W1\n- [x] {ID_SECOND} Test - review: wave W12, sonnet - type: report - depends: {ID_FIRST}\n"
        )
        got = pf.read_entries(self.dir)
        self.assertEqual(
            [(e["id"], e["title"], e["type"], e["depends"]) for e in got], [(ID_FIRST, "Build", "", []), (ID_SECOND, "Test", "report", [ID_FIRST])]
        )

    def test_read_entries_reads_plain_lines_the_writer_wrote(self):
        entries = [_entry(id=ID_FIRST), _entry(id=ID_SECOND, title="Second", depends=[ID_FIRST], wave=2)]
        pf.write_tasks(self.dir, entries)
        text = open(self.path, encoding="utf-8").read()
        self.assertNotIn("[ ]", text)
        got = pf.read_entries(self.dir)
        self.assertEqual([e["id"] for e in got], [ID_FIRST, ID_SECOND])
        self.assertEqual(got[1]["depends"], [ID_FIRST])

    def test_both_readers_take_a_depends_list_with_spaces(self):
        for deps in ("task-1,ops-3", "task-1, ops-3", "task-1 ,  ops-3 "):
            with self.subTest(deps):
                self._write(f"Graph: depends\n\n## Tasks\n{PLAIN}- {ID_SECOND} Second - review: task - type: report - depends: {deps}\n")
                self.assertEqual([(e["id"], e["depends"]) for e in pf.read_entries(self.dir)], [(ID_FIRST, []), (ID_SECOND, [ID_FIRST, "ops-3"])])
                self.assertEqual(tasks.parse_tasks(self.path)[1]["depends"], [ID_FIRST, "ops-3"])

    def test_a_row_no_reader_takes_is_an_error_of_the_check_the_driver_and_a_write(self):
        for row in ("- Task-2 Second - review: task", "- **task-2** Second - review: task", "- task 2 Second", "- ops-1 rotate the key", "| task-2 | short |"):
            with self.subTest(row):
                self._write(f"Graph: depends\n\n## Tasks\n{PLAIN}{row}\n")
                self.assertTrue([p for p in plan_check_stage.check_stage(self.dir, repo=self.dir)[1] if row in p])
                stop = graph_problems.task_list_problem(None, self.path, tasks.parse_tasks(self.path), [])
                self.assertIn(row, stop["message"])
                with self.assertRaisesRegex(pf.PlanError, "Nothing is written"):
                    plan_rows.entries_to_write(self.dir)

    def test_a_row_only_the_engine_takes_is_an_error_of_the_check(self):
        for tail in ("review: task - depends: task-1 task-3", "review: tasks"):
            with self.subTest(tail):
                self._write(f"Graph: depends\n\n## Tasks\n{PLAIN}- {ID_SECOND} Second - {tail}\n")
                self.assertIn(f"{ID_SECOND}: TASKS.md entry not in plan.py format", plan_check_stage.check_stage(self.dir, repo=self.dir)[1])

    def test_a_note_in_the_tasks_section_is_no_lost_row(self):
        self._write(f"Graph: depends\n\n## Tasks\n{PLAIN}- the tasks run in order\nops: none\n- ops-1 manual: rotate the key\n")
        self.assertIsNone(tasks.unread_problem(self.path))


if __name__ == "__main__":
    unittest.main()
