"""A phase whose every task the lead skipped has nothing its done_when could check: the phase closes with a note and the command is not run."""

import argparse
import json
import os
import sys
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_feature, cli_plan, cli_wave
from pipeline import plan_files as pf
from pipeline.configuration import DONE, EV_REPORT, EV_SKIP, EXIT_BLOCKED, ORCH_LOG, PHASES_DIR, TASKS_FILE, WORK_DIR
from tests.isolated import isolate_cwd
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

NOTE = "owner decision: not needed"
SKIP = {"ev": EV_SKIP, "task": "task-1", "note": NOTE, "t": 4_000_000_000}  # after every commit of the test


class AllSkippedPhase(unittest.TestCase):
    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        git(self.d, "init", "-q", "-b", "master")
        git(self.d, "commit", "-q", "--allow-empty", "-m", "init")
        cli_plan.main(["plan-init", "--feature", "F", "--goal", "g", "--dir", self.d])
        done_when = "touch ran && test -f made_by_the_phase"
        cli_plan.main(["phase", "--feature", "F", "--name", "a", "--goal", "a", "--done-when", done_when, "--paths", "src/a", "--dir", self.d])
        folder = Path(self.d, WORK_DIR, "F", PHASES_DIR, "01-a")
        folder.mkdir(parents=True, exist_ok=True)
        (folder / TASKS_FILE).write_text("# Stage\n\n## Tasks\n- [ ] task-1 | w1 | make it\n", encoding="utf-8")
        (folder / "task-1.md").write_text("# task-1\nPredicted paths: made_by_the_phase\nDone: x\n", encoding="utf-8")
        self.log = folder / ORCH_LOG

    def run_feature(self, events):
        """One driver run whose stage run leaves EVENTS in the log. -> (exit code, output, status of the phase, True when done_when ran)."""

        def stage_run(_run, on_closing=None):
            self.log.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
            return 0

        a = argparse.Namespace(feature="F", dir=self.d, max_waves=12, max_dispatches=60, max_budget_usd=None, dry_run=False)
        out = StringIO()
        with mock.patch.object(cli_wave, "cmd_run", stage_run), redirect_stdout(out):
            rc = cli_feature.cmd_feature(a)
        return rc, out.getvalue(), pf.read_phases(a)[0]["status"], Path(self.d, "ran").exists()

    def test_the_phase_closes_with_the_note_and_the_command_is_not_run(self):
        rc, out, status, ran = self.run_feature([SKIP])
        self.assertEqual((rc, status, ran), (0, "done", False), out)
        self.assertIn(NOTE, out)

    def test_a_skip_that_accepts_finished_work_still_runs_the_command(self):
        report = {"ev": EV_REPORT, "task": "task-1", "id": "a1", "role": "dev", "verdict": DONE}
        rc, out, status, ran = self.run_feature([report, SKIP])
        self.assertEqual((rc, status, ran), (EXIT_BLOCKED, "todo", True), out)


if __name__ == "__main__":
    unittest.main()
