"""Plan form: a new `Graph: depends` stage reads and writes dependency bullets; an old wave stage keeps its own form byte for byte."""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_stage, plan_derive
from pipeline import plan_files as pf

# Task ids and titles as constants: asserts build their expected text from these, not from literals.
ID_FIRST = "task-1"
ID_SECOND = "task-2"
ID_THIRD = "task-3"
TITLE_FIRST = "Build the a module"
TITLE_SECOND = "Build the b module"
TITLE_THIRD = "Study the c module"
NEW_HEADER = "# Stage\n\nGraph: depends\n\n"
OLD_HEADER = "# Stage\n\n"
CARRIED = "## Carried from earlier phases\n- note\n"
NEW_STAGE_TASKS = (
    NEW_HEADER
    + "## Tasks\n"
    + f"- {ID_FIRST} {TITLE_FIRST} - review: task\n"
    + f"- {ID_SECOND} {TITLE_SECOND} - review: task - depends: {ID_FIRST}\n"
    + f"- {ID_THIRD} {TITLE_THIRD} - review: task - type: research - depends: {ID_FIRST},{ID_SECOND}\n"
    + "\n## Graph\n\n"
    + CARRIED
)
OLD_STAGE_TASKS = (
    OLD_HEADER
    + "## Tasks\n"
    + f"- {ID_FIRST} {TITLE_FIRST} - review: wave W1\n"
    + f"- {ID_SECOND} {TITLE_SECOND} - review: wave W2 - depends: {ID_FIRST}\n"
    + "\n## Graph\n"
    + f"wave 1: {ID_FIRST} | wave 2: {ID_SECOND}\n"
    + "\n"
    + CARRIED
)


def _entry(tid, title, wave=1, depends=(), kind=""):
    return {"id": tid, "title": title, "owner": "", "wave": wave, "review": "", "type": kind, "depends": list(depends)}


def _args():
    return SimpleNamespace(
        test="pytest tests/test_x.py",
        done="the file is written",
        turns=30,
        pattern="",
        affected="",
        also="",
        type="",
        outputs="",
        inputs="",
        mode=None,
        covers="",
    )


class PlanFormTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="plan-format-")
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def _stage(self, text):
        with open(pf.tasks_path(self.dir), "w", encoding="utf-8") as fh:
            fh.write(text)

    def _read(self):
        with open(pf.tasks_path(self.dir), encoding="utf-8") as fh:
            return fh.read()

    def test_read_entries_new_form_reads_bullets_with_explicit_depends_and_no_wave(self):
        self._stage(NEW_STAGE_TASKS)
        ents = {e["id"]: e for e in pf.read_entries(self.dir)}
        self.assertNotIn("wave", ents[ID_THIRD])
        self.assertEqual(ents[ID_THIRD]["depends"], [ID_FIRST, ID_SECOND])
        self.assertEqual(ents[ID_THIRD]["type"], "research")

    def test_read_entries_skips_a_task_bullet_without_review_marker(self):
        self._stage(NEW_HEADER + f"## Tasks\n- {ID_FIRST} {TITLE_FIRST} - review: task\n- {ID_SECOND} just a note\n")
        self.assertEqual([e["id"] for e in pf.read_entries(self.dir)], [ID_FIRST])

    def test_read_entries_old_form_derives_depends_from_waves_when_none_are_written(self):
        self._stage(OLD_HEADER + f"## Tasks\n- {ID_FIRST} {TITLE_FIRST} - review: wave W1\n- {ID_SECOND} {TITLE_SECOND} - review: wave W2\n")
        ents = {e["id"]: e for e in pf.read_entries(self.dir)}
        self.assertEqual(ents[ID_SECOND]["wave"], 2)
        self.assertEqual(ents[ID_SECOND]["depends"], [ID_FIRST])
        self.assertEqual(ents[ID_FIRST]["depends"], [])

    def test_write_tasks_new_form_writes_bullets_keeps_header_and_sections_after_graph(self):
        self._stage(NEW_HEADER + "## Tasks\n- task-9 stale - review: task\n\n## Graph\n\n" + CARRIED)
        entries = [
            _entry(ID_SECOND, TITLE_SECOND, wave=2, depends=[ID_FIRST]),
            _entry(ID_FIRST, TITLE_FIRST),
            _entry(ID_THIRD, TITLE_THIRD, wave=3, depends=[ID_FIRST, ID_SECOND], kind="research"),
        ]
        pf.write_tasks(self.dir, entries)
        self.assertEqual(self._read(), NEW_STAGE_TASKS)

    def test_render_task_writes_no_wave_line(self):
        text = plan_derive.render_task(_entry(ID_FIRST, TITLE_FIRST), _args(), ["a/x.py"])
        self.assertNotIn("Wave:", text)

    def test_check_stage_new_form_reports_no_graph_wave_mismatch(self):
        self._stage(NEW_STAGE_TASKS)
        for e in pf.read_entries(self.dir):
            entry = _entry(e["id"], e["title"], depends=e["depends"])
            with open(os.path.join(self.dir, e["id"] + ".md"), "w", encoding="utf-8") as fh:
                fh.write(plan_derive.render_task(entry, _args(), ["a/x.py"]))
        _, probs = plan_check_stage.check_stage(self.dir, repo=self.dir)
        self.assertFalse([p for p in probs if "Graph wave does not match" in p], probs)

    def test_write_tasks_old_form_keeps_bytes_as_before(self):
        self._stage(OLD_STAGE_TASKS)
        entries = [_entry(ID_FIRST, TITLE_FIRST, wave=1), _entry(ID_SECOND, TITLE_SECOND, wave=2, depends=[ID_FIRST])]
        pf.write_tasks(self.dir, entries)
        self.assertEqual(self._read(), OLD_STAGE_TASKS)

    def test_init_stage_writes_the_graph_depends_header(self):
        pf.init_stage(self.dir, "s", "goal", "flags")
        self.assertIn("\nGraph: depends\n", self._read())

    def test_write_tasks_old_form_adds_a_task_with_no_wave_and_keeps_the_graph(self):
        self._stage(OLD_STAGE_TASKS)
        added = {"id": ID_THIRD, "title": TITLE_THIRD, "owner": "", "review": "", "type": "", "depends": []}
        pf.write_tasks(self.dir, [*pf.read_entries(self.dir), added])
        expected = OLD_STAGE_TASKS.replace("\n## Graph\n", f"- {ID_THIRD} {TITLE_THIRD} - review: task\n\n## Graph\n", 1)
        self.assertEqual(self._read(), expected)

    def test_write_tasks_old_form_first_explicit_depends_keeps_every_other_engine_depends(self):
        self._stage(
            OLD_HEADER
            + "## Tasks\n"
            + f"- {ID_FIRST} {TITLE_FIRST} - review: wave W1\n- {ID_SECOND} {TITLE_SECOND} - review: wave W2\n"
            + f"- {ID_THIRD} {TITLE_THIRD} - review: wave W3\n\n## Graph\nwave 1: {ID_FIRST} | wave 2: {ID_SECOND} | wave 3: {ID_THIRD}\n"
        )
        before = {e["id"]: e["depends"] for e in pf.read_entries(self.dir)}
        ents = pf.read_entries(self.dir)
        ents[2]["depends"] = [*ents[2]["depends"], ID_FIRST]
        ents[2]["depends_written"] = [*ents[2]["depends_written"], ID_FIRST]
        pf.write_tasks(self.dir, ents)
        after = {e["id"]: e["depends"] for e in pf.read_entries(self.dir)}
        self.assertEqual(after[ID_FIRST], before[ID_FIRST])
        self.assertEqual(after[ID_SECOND], before[ID_SECOND])
        self.assertEqual(set(after[ID_THIRD]), {ID_FIRST, ID_SECOND})
        self.assertIn(f"- {ID_SECOND} {TITLE_SECOND} - review: wave W2 - depends: {ID_FIRST}\n", self._read())


if __name__ == "__main__":
    unittest.main()
