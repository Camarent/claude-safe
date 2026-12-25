"""orch.py skip prints a backlog.md reminder on stderr; the stdout JSON and the recorded event stay unchanged."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch
from pipeline.configuration import BACKLOG_WRAPPER, SKIP_REMINDER
from tests.support.tmpdirs import tracked_mkdtemp

STEP = "skip-step"


class OrchSkipReminderTest(unittest.TestCase):
    def setUp(self):
        self.root = os.path.realpath(tracked_mkdtemp())
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        os.makedirs(os.path.join(self.root, ".work", "s"))
        subprocess.run(["git", "-C", self.root, "init", "-q"], check=True)
        old = os.getcwd()
        self.addCleanup(os.chdir, old)
        os.chdir(self.root)

    def run_skip(self, step):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cli_orch.main(["skip", "--stage", "s", "--step", step, "--dir", self.root, "--note", "owner accepted"])
        return out.getvalue(), err.getvalue()

    def test_skip_prints_the_reminder_on_stderr_only(self):
        out, err = self.run_skip(STEP)
        self.assertEqual(err.strip(), SKIP_REMINDER.format(backlog=BACKLOG_WRAPPER, step=STEP))
        self.assertIn(f"{BACKLOG_WRAPPER} add --kind lesson --problem TEXT --done TEXT --src {STEP}", err)
        self.assertNotIn("reminder", out)
        self.assertEqual(json.loads(out)["recorded"], "skip")

    def test_skip_still_records_the_event(self):
        out, _ = self.run_skip(STEP)
        log = json.loads(out)["log"]
        last = json.loads(open(log, encoding="utf-8").read().splitlines()[-1])
        self.assertEqual((last["ev"], last["task"], last["note"]), ("skip", STEP, "owner accepted"))

    def test_retry_prints_no_reminder(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            cli_orch.main(["retry", "--stage", "s", "--step", STEP, "--dir", self.root, "--note", "edit a.py:1 set the value"])
        self.assertNotIn("reminder", err.getvalue())
