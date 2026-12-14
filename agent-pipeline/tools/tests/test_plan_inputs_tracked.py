"""`Inputs:` naming a path git ignores or does not list is a plan error `inputs-ignored:`; `copy_tracked_input` copies it to a tracked path. A tracked input and a depended task's Outputs path (ignored) pass."""

import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_report
from pipeline.configuration.layout import WORK_DIR
from pipeline.plan_files import PlanError
from tests.support.tmpdirs import tracked_mkdtemp

T1, T2 = "task-1", "task-2"
IGNORED_DIR = "secret"
IGNORED = f"{IGNORED_DIR}/data.csv"
TRACKED = "src/data.csv"
UNTRACKED = "loose/new.csv"


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _git(repo, *args):
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True)


class InputsTrackedTest(unittest.TestCase):
    def setUp(self):
        self.ws = tracked_mkdtemp(prefix="inputs-tracked-ws-")
        self.d = os.path.join(self.ws, WORK_DIR, "stage")
        _git(self.ws, "init", "-q")
        _write(os.path.join(self.ws, ".gitignore"), f"{IGNORED_DIR}/\n{WORK_DIR}/\n")
        _write(os.path.join(self.ws, IGNORED), "a,b\n")
        _write(os.path.join(self.ws, TRACKED), "a,b\n")
        _write(os.path.join(self.ws, UNTRACKED), "a,b\n")
        _git(self.ws, "add", ".gitignore", TRACKED)

    def reader(self, inputs, depends=(), outputs=None):
        _write(os.path.join(self.d, T2 + ".md"), f"# t2\nOutputs: {outputs or ''}\n")
        _write(os.path.join(self.d, T1 + ".md"), f"# t1\nInputs: {inputs}\n")
        return [{"id": T1, "wave": 2, "depends": list(depends)}, {"id": T2, "wave": 1, "depends": []}]

    def check(self, ents):
        return plan_report.check_type_inputs(self.d, T1, self.ws, self.ws, ents)

    def test_ignored_input_is_an_inputs_ignored_error_naming_the_copy_step(self):
        got = self.check(self.reader(IGNORED))
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith("inputs-ignored: "), got[0])
        self.assertIn("ignored in git", got[0])
        self.assertIn("cs-plan copy-input --stage stage", got[0])

    def test_work_folder_input_names_the_work_folder(self):
        _write(os.path.join(self.ws, WORK_DIR, "stage", "scratch.csv"), "a\n")
        got = self.check(self.reader(f"{WORK_DIR}/stage/scratch.csv"))
        self.assertEqual(len(got), 1)
        self.assertIn(f"the {WORK_DIR}/ work folder is git-ignored", got[0])

    def test_tracked_input_passes(self):
        self.assertEqual(self.check(self.reader(TRACKED)), [])

    def test_untracked_but_not_ignored_input_is_an_error(self):
        got = self.check(self.reader(UNTRACKED))
        self.assertEqual(len(got), 1)
        self.assertIn("untracked in git", got[0])

    def test_ignored_output_of_a_depended_task_passes(self):
        # decoy: the path is ignored, but the reader depends on the task that makes it
        ents = self.reader(IGNORED, depends=[T2], outputs=IGNORED)
        self.assertEqual(self.check(ents), [])

    def test_copy_tracked_input_copies_an_ignored_file_to_a_tracked_path(self):
        dest = plan_report.copy_tracked_input(self.ws, self.ws, IGNORED, "inputs/data.csv")
        self.assertEqual(dest, os.path.join("inputs", "data.csv"))
        with open(os.path.join(self.ws, dest), encoding="utf-8") as f:
            self.assertEqual(f.read(), "a,b\n")
        self.assertIn("untracked in git", self.check(self.reader(dest))[0])  # the copy is not added yet
        _git(self.ws, "add", dest)
        self.assertEqual(self.check(self.reader(dest)), [])

    def test_copy_tracked_input_refuses_a_destination_in_the_work_folder(self):
        with self.assertRaises(PlanError) as cm:
            plan_report.copy_tracked_input(self.ws, self.ws, IGNORED, f"{WORK_DIR}/copy.csv")
        self.assertIn(WORK_DIR, str(cm.exception))

    def test_copy_tracked_input_refuses_an_ignored_destination(self):
        with self.assertRaises(PlanError) as cm:
            plan_report.copy_tracked_input(self.ws, self.ws, IGNORED, f"{IGNORED_DIR}/copy.csv")
        self.assertIn("git-ignored", str(cm.exception))

    def test_copy_tracked_input_never_overwrites_an_existing_destination(self):
        with self.assertRaises(PlanError):
            plan_report.copy_tracked_input(self.ws, self.ws, IGNORED, TRACKED)

    def test_copy_tracked_input_refuses_a_dest_that_climbs_out_of_the_workspace(self):
        outside = os.path.join(os.path.dirname(self.ws), "escaped.csv")
        with self.assertRaises(PlanError) as ctx:
            plan_report.copy_tracked_input(self.ws, self.ws, IGNORED, os.path.join("..", "..", "escaped.csv"))
        self.assertIn("--dest ../../escaped.csv must stay inside the workspace", str(ctx.exception))
        self.assertFalse(os.path.exists(outside))

    def test_copy_tracked_input_allows_a_dest_that_goes_down_and_back_up_inside(self):
        dest = plan_report.copy_tracked_input(self.ws, self.ws, IGNORED, os.path.join("inputs", "..", "data.csv"))
        self.assertEqual(dest, "data.csv")
        self.assertTrue(os.path.isfile(os.path.join(self.ws, "data.csv")))

    def test_copy_tracked_input_refuses_a_dest_through_a_symlink_outside_the_workspace(self):
        outside = tracked_mkdtemp(prefix="inputs-tracked-outside-")
        link = os.path.join(self.ws, "linked")
        os.symlink(outside, link)
        self.addCleanup(os.unlink, link)
        with self.assertRaises(PlanError) as ctx:
            plan_report.copy_tracked_input(self.ws, self.ws, IGNORED, os.path.join("linked", "data.csv"))
        self.assertIn("--dest linked/data.csv resolves through a symlink outside the workspace", str(ctx.exception))
        self.assertEqual(os.listdir(outside), [])

    def test_copy_tracked_input_refuses_a_dangling_symlink_at_the_dest(self):
        outside = tracked_mkdtemp(prefix="inputs-tracked-leaf-")
        target = os.path.join(outside, "made.csv")
        link = os.path.join(self.ws, "leaf.csv")
        os.symlink(target, link)
        self.addCleanup(os.unlink, link)
        with self.assertRaises(PlanError) as ctx:
            plan_report.copy_tracked_input(self.ws, self.ws, IGNORED, "leaf.csv")
        self.assertIn("--dest leaf.csv is a symlink", str(ctx.exception))
        self.assertFalse(os.path.exists(target))

    def test_copy_tracked_input_copies_to_a_plain_new_dest(self):
        dest = plan_report.copy_tracked_input(self.ws, self.ws, IGNORED, "plain.csv")
        self.assertEqual(dest, "plain.csv")
        self.assertTrue(os.path.isfile(os.path.join(self.ws, "plain.csv")))
        self.assertFalse(os.path.islink(os.path.join(self.ws, "plain.csv")))


if __name__ == "__main__":
    unittest.main()
