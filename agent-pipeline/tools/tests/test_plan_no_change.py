"""The `No-change: allowed` task header exempts a DONE dev with no commit from the no-commit guard; any other header or value still fails, and edit-task writes or refuses the field."""

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import maincheck, plan_files, worktree
from pipeline.configuration import NO_COMMIT_NOTE
from tests.support.tmpdirs import tracked_mkdtemp

STAGE, TASK = "s", "task-1"
TID = "task-1"
TAIL = "turns <= 30\nReply in 3 lines: files changed, test result, ESCALATE.\n"


def sh(*cmd):
    subprocess.run(["git", *cmd], check=True, capture_output=True)


def brief(header="", done="Done: C1 the file is checked.\n"):
    """A task file text: a predicted code path, the optional header line, the Done line, the tail."""
    return f"Predicted paths: src/x\n{header}Test: true\n{done}{TAIL}"


class NoChangeGuard(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(self.m)
        os.makedirs(f"{self.t}/.work/{STAGE}")
        with open(f"{self.t}/pipeline.local.json", "w") as f:
            json.dump({"repo": "main", "branch_work": "dev", "worktrees": True}, f)
        sh("-C", self.m, "init", "-q", "-b", "dev")
        with open(f"{self.m}/f", "w") as f:
            f.write("x")
        sh("-C", self.m, "add", "f")
        sh("-C", self.m, "commit", "-qm", "i")
        self.job_root = worktree.create(self.t, STAGE, TASK)["root"]

    def guard(self, text):
        return maincheck.no_commit(self.t, STAGE, TASK, text)

    def test_header_with_empty_job_passes(self):
        self.assertEqual(self.guard(brief("No-change: allowed\n")), "")

    def test_no_header_with_empty_job_fails(self):
        self.assertEqual(self.guard(brief()), NO_COMMIT_NOTE.format(root=self.job_root))

    def test_words_only_in_done_text_fail(self):
        note = self.guard(brief(done="Done: C1 the file is checked.\nNo-change: allowed\n"))
        self.assertEqual(note, NO_COMMIT_NOTE.format(root=self.job_root))

    def test_other_header_value_fails(self):
        note = self.guard(brief("No-change: yes\n"))
        self.assertEqual(note, NO_COMMIT_NOTE.format(root=self.job_root))


class NoChangeField(unittest.TestCase):
    def test_header_is_inserted_after_predicted_paths(self):
        out = plan_files.set_task_field(brief(), TID, "no_change", "allowed")
        self.assertEqual(out, brief("No-change: allowed\n"))

    def test_existing_header_stays_one_line(self):
        out = plan_files.set_task_field(brief("No-change: allowed\n"), TID, "no_change", "allowed")
        self.assertEqual(out, brief("No-change: allowed\n"))

    def test_other_value_is_refused(self):
        with self.assertRaisesRegex(plan_files.PlanError, "no_change 'yes' is refused"):
            plan_files.set_task_field(brief(), TID, "no_change", "yes")

    def test_field_is_listed_in_task_fields(self):
        self.assertEqual(plan_files.TASK_FIELDS["no_change"], "No-change: ")


if __name__ == "__main__":
    unittest.main()
