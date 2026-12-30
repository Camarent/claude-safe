"""plan_files behaviour: phase table parsing, phase references, next open phase, phase insertion, path modes and the graph line."""

import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_files, plan_phases
from pipeline.configuration import WORK_DIR

PHASES_TEXT = (
    "| phase | goal | done_when | depends | paths | status | tasks |\n"
    "|---|---|---|---|---|---|---|\n"
    "| 01-a | goal a | done a | | src/a.py | done | 3 |\n"
    "| 02-b | goal b | done b | 01-a | | todo |\n"
)


def _phase(dir_, depends=(), status="todo"):
    return {"dir": dir_, "goal": "g", "done_when": "d", "depends": list(depends), "paths": [], "status": status, "tasks": 0}


class PhaseFixtureTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.args = SimpleNamespace(dir=tmp.name, feature="feat")
        self.root = os.path.join(tmp.name, WORK_DIR, "feat")
        os.makedirs(os.path.join(self.root, "phases"))
        Path(self.root, "Plan.md").write_text(PHASES_TEXT, encoding="utf-8")

    def test_parse_phase_rows(self):
        self.assertEqual(
            plan_files.parse_phase_rows(PHASES_TEXT),
            [
                {"dir": "01-a", "goal": "goal a", "done_when": "done a", "depends": [], "paths": ["src/a.py"], "status": "done", "tasks": 3},
                {"dir": "02-b", "goal": "goal b", "done_when": "done b", "depends": ["01-a"], "paths": [], "status": "todo", "tasks": 0},
            ],
        )

    def test_a_pipe_in_a_cell_keeps_the_row(self):
        for goal, want in (("run `a | b` once", "run `a | b` once"), ('print "x | y"', 'print "x | y"'), ("a \\| b", "a | b"), ("`a \\| b`", "`a | b`")):
            for tail in ("| true | | | todo | 3 |", "| true | | | todo |"):
                with self.subTest(goal=goal, tail=tail):
                    text = plan_phases.PHASE_HEAD + f"| 01-a | {goal} {tail}\n"
                    self.assertEqual([p["goal"] for p in plan_phases.parse_phase_rows(text)], [want])
                    self.assertEqual(plan_phases.broken_phase_rows(text), [])

    def test_a_row_that_cannot_be_parsed_is_named_and_never_dropped(self):
        for row, why in (
            ("| 01-a | a | b | true | | | todo | 3 |", "8 columns"),
            ("| 01-a | a | b | true | | | todo |", "tasks column holds `todo`"),  # an old 6-column row: the bare pipe makes it 7
            ("| 1-a | goal | true | | | todo | 3 |", "`1-a` is no `NN-name`"),
        ):
            with self.subTest(row=row):
                text = plan_phases.PHASE_HEAD + row + "\n| 02-b | goal | true | 01-a | | todo | 1 |\n"
                self.assertEqual([p["dir"] for p in plan_phases.parse_phase_rows(text)], ["02-b"])
                broken = plan_phases.broken_phase_rows(text)
                self.assertEqual(len(broken), 1)
                self.assertIn(why, broken[0])

    def test_phase_ref_by_full_or_suffix_name(self):
        phases = plan_files.parse_phase_rows(PHASES_TEXT)
        self.assertEqual(self._dir(plan_files.phase_ref(phases, "02-b")), "02-b")
        self.assertEqual(self._dir(plan_files.phase_ref(phases, "b")), "02-b")
        self.assertIsNone(plan_files.phase_ref(phases, "zz"))

    def test_next_open_phase_waits_for_depends(self):
        phases = [_phase("01-a"), _phase("02-b", ["01-a"])]
        self.assertEqual(self._dir(plan_files.next_open_phase(phases)), "01-a")
        phases[0]["status"] = "done"
        self.assertEqual(self._dir(plan_files.next_open_phase(phases)), "02-b")

    @staticmethod
    def _dir(phase):
        assert phase is not None  # the fixture always has this phase
        return phase["dir"]

    def test_insert_phase_renumbers_finish_and_adds_depends(self):
        phases = [_phase("01-a"), _phase("02-finish", ["01-a"])]
        out = plan_files.insert_phase(self.args, phases, _phase("x"), after="a")
        self.assertEqual([p["dir"] for p in out], ["01-a", "02-x", "03-finish"])
        self.assertEqual(out[2]["depends"], ["01-a", "02-x"])


class TaskTextFixtureTest(unittest.TestCase):
    def test_path_modes_reads_annotations_and_quotes(self):
        text = 'Predicted paths: a.jsonl (rows), "b, c.tsv (mass)", d.py\n'
        self.assertEqual(plan_files.path_modes(text), [("a.jsonl", "rows"), ("b, c.tsv", "mass"), ("d.py", "")])

    def test_empty_predicted_paths_does_not_read_the_next_line(self):
        self.assertEqual(plan_files.path_modes("Predicted paths: \nAffected tests: test_a.py\n"), [])


if __name__ == "__main__":
    unittest.main()
