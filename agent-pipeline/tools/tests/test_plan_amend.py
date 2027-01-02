"""`cs-plan amend --feature F --phase P --note TEXT`: note appended to the goal, given fields replaced, refusals, and the feature check after the write."""

import argparse
import io
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_feature, cli_plan, plan_amend
from pipeline import plan_files as pf
from tests.isolated import isolate_cwd
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp


class PlanAmendTest(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        self.assertEqual(self.p("plan-init", "--feature", "f", "--goal", "big goal")[0], 0)
        plan = pf.plan_path(argparse.Namespace(dir=self.d, feature="f"))
        with open(plan, encoding="utf-8") as fh:
            txt = fh.read()
        with open(plan, "w", encoding="utf-8") as fh:  # the feature check needs one acceptance line
            fh.write(txt.replace("## Acceptance checklist\n", "## Acceptance checklist\n- cmd: true\n"))
        self.assertEqual(self.p("phase", "--feature", "f", "--name", "core", "--goal", "g", "--done-when", "true", "--paths", "src/core")[0], 0)
        self.assertEqual(
            self.p("phase", "--feature", "f", "--name", "ui", "--goal", "g2", "--done-when", "true", "--depends", "core", "--paths", "src/ui")[0], 0
        )

    def p(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli_plan.main([*argv, "--dir", self.d])
        return rc, out.getvalue(), err.getvalue()

    def phase(self, name):
        return next(x for x in pf.read_phases(argparse.Namespace(dir=self.d, feature="f")) if x["dir"] == name)

    def stage_tasks(self, phase, ids):
        """The phase's TASKS.md and task files through the plan writer: a git repo (the check needs the predicted paths in one), stage-init, then one task per id."""
        git(self.d, "init", "-q")
        self.assertEqual(self.p("stage-init", "--stage", f"f/phases/{phase}", "--goal", "g")[0], 0)
        for i in ids:
            rc, _, err = self.p(
                "task",
                "--stage",
                f"f/phases/{phase}",
                "--id",
                str(i),
                "--title",
                f"t{i}",
                "--paths",
                f"src/{phase}/f{i}.py",
                "--test",
                "echo ok",
                "--done",
                "ok",
            )
            self.assertEqual(rc, 0, err)

    def entries(self, phase):
        return pf.read_entries(os.path.join(self.d, ".work", "f", "phases", phase))

    def test_note_is_appended_to_the_goal_and_the_check_runs(self):
        rc, out, _ = self.p("amend", "--feature", "f", "--phase", "core", "--note", "use the new API")
        self.assertEqual(rc, 0)
        self.assertIn("OK", out)  # the feature check ran and printed its result
        self.assertEqual(self.phase("01-core")["goal"], "g Amended: use the new API")

    def test_given_fields_are_replaced_and_the_others_kept(self):
        rc, _, _ = self.p("amend", "--feature", "f", "--phase", "ui", "--note", "n", "--goal", "new goal", "--paths", "src/ui2,src/ui3", "--depends", "core")
        self.assertEqual(rc, 0)
        ui = self.phase("02-ui")
        self.assertEqual(ui["goal"], "new goal Amended: n")
        self.assertEqual(ui["paths"], ["src/ui2", "src/ui3"])
        self.assertEqual(ui["done_when"], "true")
        self.assertEqual(ui["depends"], ["core"])  # stored as given

    def test_unknown_phase_is_refused(self):
        rc, _, err = self.p("amend", "--feature", "f", "--phase", "nope", "--note", "n")
        self.assertEqual(rc, 2)
        self.assertIn("unknown phase nope", err)

    def test_done_phase_is_refused(self):
        self.assertEqual(self.p("phase-done", "--feature", "f", "--name", "core")[0], 0)
        rc, _, err = self.p("amend", "--feature", "f", "--phase", "core", "--note", "n")
        self.assertEqual(rc, 2)
        self.assertIn("is done: amend refused", err)
        self.assertEqual(self.phase("01-core")["goal"], "g")  # nothing written

    def test_a_broken_done_when_fails_the_check_after_the_amend(self):
        # an unclosed quote is not a shell command (`sh -n` fails): the check run after the write must report it
        rc, out, _ = self.p("amend", "--feature", "f", "--phase", "core", "--note", "n", "--done-when", 'echo "unclosed')
        self.assertEqual(rc, 2)
        self.assertIn("01-core: done_when is not a shell command", out)
        self.assertEqual(self.phase("01-core")["done_when"], 'echo "unclosed')

    def test_a_path_only_done_when_naming_a_missing_file_fails_the_check(self):
        rc, out, _ = self.p("amend", "--feature", "f", "--phase", "core", "--note", "n", "--done-when", "cat src/nope.txt")
        self.assertEqual(rc, 2)
        self.assertIn("01-core: done_when needs src/nope.txt", out)
        self.assertEqual(self.phase("01-core")["done_when"], "cat src/nope.txt")

    def test_amend_keeps_the_whole_task_graph(self):
        self.stage_tasks("01-core", (1, 2))
        rc, out, _ = self.p("amend", "--feature", "f", "--phase", "core", "--note", "n")
        self.assertEqual(rc, 0, out)
        self.assertEqual([e["id"] for e in self.entries("01-core")], ["task-1", "task-2"])  # the amend changed no task

    def test_the_row_of_the_phase_must_be_right_whatever_was_wrong_before(self):
        broken = 'echo "unclosed'
        self.p("amend", "--feature", "f", "--phase", "core", "--note", "n", "--done-when", broken)
        for more in ([], ["--done-when", 'echo "still unclosed'], ["--done-when", "cat src/nope.txt"]):
            rc, out, _ = self.p("amend", "--feature", "f", "--phase", "core", "--note", "n", *more)
            self.assertEqual(rc, 2, more)
            self.assertIn("phase core is written, but it is not right yet", out)
            self.assertIn("  01-core: done_when", out)
        self.assertEqual(self.p("amend", "--feature", "f", "--phase", "core", "--note", "n", "--done-when", "true")[0], 0)

    def test_an_older_error_of_another_phase_is_named_and_does_not_count(self):
        self.p("amend", "--feature", "f", "--phase", "ui", "--note", "n", "--done-when", "cat src/nope.txt")
        rc, out, _ = self.p("amend", "--feature", "f", "--phase", "core", "--note", "n")
        self.assertEqual(rc, 0)
        self.assertIn("at other places:\n  02-ui: done_when needs src/nope.txt", out)
        rc, out, _ = self.p("amend", "--feature", "f", "--phase", "core", "--note", "n", "--done-when", "cat src/gone.txt")
        self.assertEqual(rc, 2)
        mine, _, older = out.partition("Errors that were there before")
        self.assertIn("  01-core: done_when needs src/gone.txt", mine.partition("not right yet")[2])
        self.assertIn("  02-ui: done_when needs src/nope.txt", older)

    def test_an_error_is_known_by_its_rule_and_place_and_by_how_many_there_are(self):
        had = ["sessioncmd: 02-ui/task-1: `make a` at line 4", "size: 02-ui/task-1: 9 files"]
        now = ["sessioncmd: 02-ui/task-1: `make b` at line 7", "sessioncmd: 02-ui/task-1: `make c`", "sessioncmd: 02-ui/task-2: `make a`"]
        self.assertEqual(plan_amend.sort_errors(had, now, "01-core"), (now[1:], now[:1]))

    def test_amend_names_an_older_error_and_is_done(self):
        # the planner rewrote TASKS.md with only the flagged task: the other task file stayed on disk but left the graph
        self.stage_tasks("01-core", (1, 2))
        d = os.path.join(self.d, ".work", "f", "phases", "01-core")
        pf.write_tasks(d, [e for e in pf.read_entries(d) if e["id"] == "task-1"])
        rc, out, _ = self.p("amend", "--feature", "f", "--phase", "core", "--note", "n")
        self.assertEqual(rc, 0)
        self.assertIn("phase core is amended; errors that were there before this change, at other places:\n", out)
        self.assertIn("orphan-task", out)
        self.assertIn("task-2", out)

    def test_pipes_in_a_cell_survive_the_table(self):
        done = r"grep -qE 'a|b\|c\\|d' notes.txt || true"
        self.p("amend", "--feature", "f", "--phase", "core", "--note", "x | y", "--done-when", done)
        row = self.phase("01-core")
        self.assertEqual(row["done_when"], done)
        self.assertIn("x | y", row["goal"])
        self.assertEqual((row["paths"], row["status"]), (["src/core"], "todo"))
        self.assertEqual(self.phase("02-ui")["depends"], ["core"])  # the next phase still finds its dependency
        self.p("amend", "--feature", "f", "--phase", "core", "--note", "again")
        self.assertEqual(self.phase("01-core")["done_when"], done)  # a second write does not escape it again

    def break_row(self):
        plan = pf.plan_path(argparse.Namespace(dir=self.d, feature="f"))
        with open(plan, encoding="utf-8") as fh:
            text = fh.read()
        with open(plan, "w", encoding="utf-8") as fh:  # a hand edit: a bare pipe in the done_when cell of 01-core
            fh.write(text.replace("| true |", "| grep -qE 'a|b' f |", 1))
        return plan, text

    def test_a_broken_row_is_named_and_never_dropped_by_a_write(self):
        plan, _ = self.break_row()
        with open(plan, encoding="utf-8") as fh:
            broken = fh.read()
        rc, _, err = self.p("amend", "--feature", "f", "--phase", "ui", "--note", "n")
        self.assertNotEqual(rc, 0)
        self.assertIn("the row of phase 01-core is broken", err)
        with open(plan, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), broken)

    def test_the_driver_names_the_broken_row(self):
        self.break_row()
        ns = argparse.Namespace(dir=self.d, feature="f")
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out), mock.patch.object(cli_feature, "block", side_effect=lambda _a, why: why):
            phase, why = cli_feature._pick_phase(ns, ns)
        self.assertIsNone(phase)
        self.assertIn("the row of phase 01-core is broken", why)
        self.assertNotIn("dependency", why)


if __name__ == "__main__":
    unittest.main()
