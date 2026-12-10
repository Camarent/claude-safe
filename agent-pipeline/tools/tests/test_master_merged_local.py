"""master-merged of a repo with no PR flow: the `landed` script step confirms the local squash instead of the lead's ask."""

import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import phases, pr_ops
from pipeline.configuration import project
from tests.support.gitrepo import git
from tests.support.pr_steps import Base

FLAGS = {"push": True, "index": False, "release": False, "ui": False, "live": False, "test": True}


class LandedTest(Base):
    def setUp(self):
        super().setUp()
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "-m", "files")
        git(self.d, "switch", "-q", "-c", "stage/f")
        Path(self.d, "g").write_text("y\n", encoding="utf-8")
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "-m", "work")
        git(self.d, "switch", "-q", "master")
        self.a = SimpleNamespace(dir=self.d, stage="f")

    def landed(self):
        return pr_ops.run("landed", self.d, "f", "f")

    def master_merged_steps(self):
        c = phases._Final(self.a, dict(FLAGS), project(self.d))
        return [s for group in phases._master_merged(c) for s in group]

    def test_work_not_in_release_blocks_and_asks(self):
        v, t = self.landed()
        self.assertEqual(v, "BLOCKED", t)
        self.assertIn("local-merge", t)
        self.assertIn("skip master-merged", t)

    def test_landed_after_local_merge_is_done(self):
        self.assertEqual(pr_ops.run("local-merge", self.d, "f", "f")[0], "DONE")
        v, t = self.landed()
        self.assertEqual(v, "DONE", t)

    def test_missing_stage_branch_is_done(self):
        git(self.d, "branch", "-D", "stage/f")
        v, t = self.landed()
        self.assertEqual(v, "DONE", t)

    def test_no_origin_master_merged_is_landed_script_not_a_lead_pause(self):
        steps = self.master_merged_steps()
        self.assertEqual([s["id"] for s in steps], ["master-merged"])
        self.assertEqual(steps[0]["agent"], "script")
        self.assertNotIn("pause", steps[0])
        self.assertIn(" landed --dir ", steps[0]["prompt"])

    def test_origin_keeps_the_pr_merge_step(self):
        self.add_origin()
        steps = self.master_merged_steps()
        self.assertEqual([s["id"] for s in steps], ["master-merged"])
        self.assertIn(" merge --dir ", steps[0]["prompt"])
        self.assertNotIn(" landed ", steps[0]["prompt"])


if __name__ == "__main__":
    unittest.main()
