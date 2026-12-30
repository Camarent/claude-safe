"""Acceptance after the lead skipped a whole phase: a command that needs a file only that phase would have made is not run, the reviewer hears what is out of
scope, and the step passes with the Plan.md checklist as written."""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import acceptance, acceptance_skips
from pipeline.configuration import DONE, EV_DISPATCH, EV_REPORT, EV_RETRY, EV_SKIP, FAIL, ORCH_LOG, PHASES_DIR, WORK_DIR
from tests.support.acceptance import make_repo

GONE = "tools/tests/test_sandbox.py"
NOTE = "owner decision: ship without the sandbox"
SKIPPED_CMD = "scripts/dev.sh pytest test_sandbox.py"
PLAN = f"# Plan: f\n\n## Acceptance checklist\n- cmd: {SKIPPED_CMD}\n- cmd: check f.txt\n- eyes: every entry is done\n\n## Phases\n"


def skip(tid):
    return {"ev": EV_SKIP, "task": tid, "note": NOTE}


class SkippedPhaseAcceptance(unittest.TestCase):
    def setUp(self):
        self.d = make_repo(PLAN)
        self.ran: list[str] = []
        self.briefs: list[str] = []

    def phase(self, events, name="05-sandbox", paths=(GONE, "f.txt")):
        """A phase folder with one task per path of PATHS and the orch log EVENTS."""
        folder = Path(self.d, WORK_DIR, "f", PHASES_DIR, name)
        folder.mkdir(parents=True)
        for n, path in enumerate(paths, 1):
            (folder / f"task-{n}.md").write_text(f"# task-{n}\nPredicted paths: {path}\nDone: x\n", encoding="utf-8")
        (folder / ORCH_LOG).write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")

    def accept(self):
        """-> (verdict, text) of the step in the finish phase; a command fails when it names the sandbox test, which no worktree holds."""

        def runner(cmd, cwd, timeout):
            self.ran.append(cmd)
            return (4, "file not found") if "test_sandbox" in cmd else (0, "")

        def reviewer(brief):
            self.briefs.append(brief)
            return "MANUAL 1: PASS - ok"

        return acceptance.run(self.d, f"f/{PHASES_DIR}/06-finish", "f", runner, reviewer)

    def test_a_phase_with_every_task_skipped_does_not_fail_the_step(self):
        self.phase([skip("task-1"), skip("task-2")])
        verdict, text = self.accept()
        self.assertEqual(verdict, DONE, text)
        self.assertEqual(self.ran, ["check f.txt"])
        self.assertIn(f"- SKIPPED: `{SKIPPED_CMD}`: {GONE} belongs to phase 05-sandbox", text)
        self.assertIn(f"05-sandbox ({NOTE})", self.briefs[0])
        self.assertIn("out of scope", self.briefs[0])

    def test_a_phase_with_one_task_left_or_restarted_still_fails_the_step(self):
        restarted = [skip("task-1"), skip("task-2"), {"ev": EV_RETRY, "task": "task-2"}, {"ev": EV_DISPATCH, "task": "task-2", "id": "a1", "role": "dev"}]
        landed = [skip("task-1"), {"ev": EV_REPORT, "task": "task-2", "id": "a1", "role": "dev", "verdict": DONE}]
        for n, events in enumerate(([skip("task-1")], restarted, landed)):
            with self.subTest(n):
                self.phase(events, name=f"0{n}-part")
                verdict, _ = self.accept()
                self.assertEqual(verdict, FAIL)
                self.assertNotIn("out of scope", self.briefs[-1])

    def test_a_command_is_left_out_only_for_a_missing_file_of_the_phase(self):
        phases = [acceptance_skips.SkippedPhase("05-x", "", frozenset({GONE, "f.txt"}))]
        for cmd, runs in (
            (f"pytest ./{GONE}", False),
            ("pytest tests/test_sandbox.py", False),
            ("pytest other/test_sandbox.py", True),  # another file with the same name
            ("pytest test_sandbox.py.bak", True),
            ("check f.txt", True),  # the file is there: somebody made it
        ):
            with self.subTest(cmd):
                kept, lines = acceptance_skips.split_items([("cmd:", cmd)], phases, self.d)
                self.assertEqual((len(kept), len(lines)), (1, 0) if runs else (0, 1))


if __name__ == "__main__":
    unittest.main()
