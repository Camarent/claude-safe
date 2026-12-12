"""Acceptance run() on a checklist of one `- none: <reason>` line: nothing runs, the step is DONE and the note carries the reason; a checklist with a cmd line and a none line still runs the cmd line."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import acceptance
from pipeline.configuration import ACCEPTANCE_FILE, DONE
from tests.support.acceptance import make_repo, worktrees

NONE_PLAN = "## Acceptance checklist\n- none: docs-only change, no end-state item applies\n"
DECOY_PLAN = "## Acceptance checklist\n- cmd: true\n- none: docs-only change\n"


class RunNoneTest(unittest.TestCase):
    def test_none_only_checklist_is_a_pass_and_runs_nothing(self):
        d = make_repo(NONE_PLAN)
        seen = []

        def runner(cmd, cwd, timeout):
            seen.append(cmd)
            return 0, ""

        v, text = acceptance.run(d, "f", "f", runner)
        self.assertEqual(v, DONE)
        self.assertEqual(seen, [])
        self.assertEqual(len(worktrees(d)), 1)
        self.assertIn("no checklist, reason: docs-only change, no end-state item applies", text)
        md = open(os.path.join(d, ".work", "f", ACCEPTANCE_FILE), encoding="utf-8").read()
        self.assertIn("- none: no checklist, reason: docs-only change, no end-state item applies", md)

    def test_decoy_cmd_line_beside_a_none_line_still_runs(self):
        d = make_repo(DECOY_PLAN)
        seen = []

        def runner(cmd, cwd, timeout):
            seen.append(cmd)
            return 0, ""

        v, _ = acceptance.run(d, "f", "f", runner)
        self.assertEqual(v, DONE)
        self.assertEqual(seen, ["true"])
