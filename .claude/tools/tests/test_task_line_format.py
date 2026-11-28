"""Task lines: the plain list item is what we write; old boxed lines still parse."""

import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_files as pf
from pipeline import tasks

# Task ids as constants: asserts build their expected text from these, not from literals.
ID_FIRST = "task-1"
ID_SECOND = "task-2"
ID_PREV = "task-0"
PLAIN = f"- {ID_FIRST} Build the a module - review: wave W1\n"
BOXED = f"- [ ] {ID_FIRST} Build the a module - review: wave W1\n"
GRAPH = f"\n## Graph\nwave 1: ops-1 | wave 2: {ID_FIRST}, {ID_SECOND}\nflags: no-merge\n"


def _entry(**kw):
    e = {"id": ID_FIRST, "title": "Build the a module", "owner": "", "wave": 1, "review": "", "depends": []}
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
        self.assertEqual(line, f"- {ID_FIRST} Build the a module - review: wave W1 - depends: {ID_PREV}")
        self.assertNotIn("[", line)

    def test_writer_keeps_type_in_row_and_reader_reads_it_back(self):
        line = pf.bullet(_entry(type="webtest", depends=[ID_PREV]))
        self.assertEqual(line, f"- {ID_FIRST} Build the a module - review: wave W1 - type: webtest - depends: {ID_PREV}")
        m = pf.BULLET.match(line)
        assert m is not None
        self.assertEqual(m[6], "webtest")  # reader group 6 is the Type
        self.assertNotIn("type:", pf.bullet(_entry()))  # no Type given: the row stays as before

    def test_plain_and_boxed_bullets_match_reader_regex(self):
        for line in (PLAIN, BOXED):
            m = pf.BULLET.match(line.rstrip("\n"))
            self.assertIsNotNone(m, line)
            assert m is not None
            self.assertEqual(m[1], ID_FIRST)
            self.assertEqual(m[2], "Build the a module")
            self.assertEqual(m[4], "1")

    def test_task_row_accepts_both_forms(self):
        for line in (PLAIN, BOXED, f"- [x] {ID_FIRST} Build\n", f"* {ID_FIRST} Build\n"):
            row = tasks._task_row(line)
            self.assertEqual(row["id"], ID_FIRST, line)

    def test_manual_step_accepts_both_forms(self):
        for line in ("- ops-1 manual: rotate the key\n", "- [ ] ops-1 manual: rotate the key\n", "- [X] ops-1 manual: rotate the key\n"):
            row = tasks._task_row(line)
            self.assertEqual(row["id"], "ops-1", line)
            self.assertEqual(row["manual"], "rotate the key")

    def test_parse_tasks_plain_and_boxed_with_graph_order(self):
        second = f"{ID_SECOND} Second - review: wave W2 - depends: {ID_FIRST}\n"
        graph = f"\n## Graph\nwave 1: {ID_FIRST} | wave 2: {ID_SECOND}\nflags: no-merge\n"
        for body in (PLAIN + f"- {second}", BOXED + f"- [ ] {second}"):
            self._write("## Tasks\n" + body + graph)
            rows = tasks.parse_tasks(self.path)
            self.assertEqual([r["id"] for r in rows], [ID_FIRST, ID_SECOND])

    def test_parse_tasks_plain_manual_step_in_graph(self):
        self._write("## Tasks\n" + PLAIN + "- ops-1 manual: apply the forms\n" + GRAPH)
        rows = tasks.parse_tasks(self.path)
        self.assertEqual([r["id"] for r in rows], ["ops-1", ID_FIRST])
        self.assertEqual(rows[0]["manual"], "apply the forms")

    def test_read_entries_reads_plain_lines_the_writer_wrote(self):
        entries = [_entry(id=ID_FIRST), _entry(id=ID_SECOND, title="Second", depends=[ID_FIRST], wave=2)]
        pf.write_tasks(self.dir, entries)
        text = open(self.path, encoding="utf-8").read()
        self.assertNotIn("[ ]", text)
        got = pf.read_entries(self.dir)
        self.assertEqual([e["id"] for e in got], [ID_FIRST, ID_SECOND])
        self.assertEqual(got[1]["depends"], [ID_FIRST])


if __name__ == "__main__":
    unittest.main()
