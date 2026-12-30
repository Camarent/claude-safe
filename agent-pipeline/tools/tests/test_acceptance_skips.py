"""Acceptance after the lead skipped a whole phase: a command that needs a file only that phase would have made is not run, the reviewer hears what is out of
scope, and the step passes with the Plan.md checklist as written."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import acceptance, acceptance_skips
from pipeline.configuration import BASE_FILE, DONE, EV_DISPATCH, EV_REPORT, EV_RETRY, EV_SKIP, FAIL, ORCH_LOG, PASS, PHASES_DIR, WORK_DIR, work_branch
from tests.support.acceptance import make_repo

GONE = "tools/tests/test_sandbox.py"
NOTE = "owner decision: ship without the sandbox"
SKIPPED_CMD = "scripts/dev.sh pytest test_sandbox.py"
PLAN = f"# Plan: f\n\n## Acceptance checklist\n- cmd: {SKIPPED_CMD}\n- cmd: check f.txt\n- eyes: every entry is done\n\n## Phases\n"


SKIP_TIME = 4_000_000_000  # after every commit a test makes


def skip(tid, t=SKIP_TIME):
    return {"ev": EV_SKIP, "task": tid, "note": NOTE, "t": t}


def git(repo, *args):
    ident = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    return subprocess.run(["git", "-C", repo, *ident, *args], check=True, capture_output=True, text=True).stdout.strip()


class SkippedPhaseAcceptance(unittest.TestCase):
    def setUp(self):
        self.d = make_repo(PLAN)
        self.ran: list[str] = []
        self.briefs: list[str] = []

    def phase(self, events, name="05-sandbox", paths=(GONE, "f.txt")):
        """A phase folder with one task per path of PATHS and the orch log EVENTS."""
        folder = Path(self.d, WORK_DIR, "f", PHASES_DIR, name)
        folder.mkdir(parents=True)
        (folder / BASE_FILE).write_text(git(self.d, "rev-parse", work_branch({}, "f")) + "\n", encoding="utf-8")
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

    def _commit(self, path):
        """Commit a change of PATH on the work branch, which stays not checked out."""
        git(self.d, "checkout", "-q", "--detach", work_branch({}, "f"))
        Path(self.d, path).write_text("changed\n", encoding="utf-8")
        git(self.d, "add", path)
        git(self.d, "commit", "-qm", "work")
        git(self.d, "branch", "-f", work_branch({}, "f"), "HEAD")

    def test_a_skip_that_accepts_finished_work_keeps_the_phase_in_scope(self):
        for n, (role, verdict) in enumerate((("dev", DONE), ("reviewer", PASS))):
            with self.subTest(role):
                report = {"ev": EV_REPORT, "task": "task-1", "id": "a1", "role": role, "verdict": verdict}
                self.phase([report, {**report, "id": "a2", "role": "reviewer", "verdict": FAIL}, skip("task-1"), skip("task-2")], name=f"0{n}-made")
                self.assertEqual(self.accept()[0], FAIL)
                self.assertNotIn("out of scope", self.briefs[-1])

    def test_work_the_lead_committed_before_the_skip_keeps_the_phase_in_scope(self):
        self.phase([skip("task-1"), skip("task-2")])
        self._commit("f.txt")
        self.assertEqual(self.accept()[0], FAIL)
        self.assertNotIn("out of scope", self.briefs[-1])

    def test_a_commit_after_the_skip_or_of_another_file_leaves_the_phase_out_of_scope(self):
        self.phase([skip("task-1", t=1), skip("task-2", t=1)], name="04-later")
        self.phase([skip("task-1")], name="05-other", paths=(GONE,))
        self._commit("f.txt")
        self.assertEqual(self.accept()[0], DONE)
        self.assertIn("04-later", self.briefs[-1])
        self.assertIn("05-other", self.briefs[-1])

    def test_a_command_that_names_a_file_of_the_tree_runs(self):
        phases = [acceptance_skips.SkippedPhase("05-x", "", frozenset({"pkg/tests/test_x.py", "pkg/tests/test_gone.py"}))]
        Path(self.d, "tests").mkdir()
        Path(self.d, "tests", "test_x.py").write_text("", encoding="utf-8")
        Path(self.d, "ptest.py").write_text("", encoding="utf-8")
        for cmd, runs in (
            ("pytest tests/test_x.py", True),
            ("pytest test_x.py", True),  # the runner finds it by its name
            ("pytest tests/test_x.py test_gone.py", True),
            ("pytest pkg/tests/test_x.py", False),
            ("python3 -I ptest.py test_gone.py", False),  # the runner script is no checked file
        ):
            with self.subTest(cmd):
                self.assertEqual(len(acceptance_skips.split_items([("cmd:", cmd)], phases, self.d)[0]), int(runs))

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
