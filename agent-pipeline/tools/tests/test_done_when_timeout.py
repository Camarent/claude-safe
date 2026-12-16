"""A phase done_when runs under the gate timeout, and a slow recorded run of its stage is named on stderr before it runs."""

import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_feature
from pipeline.configuration import GATE_TIMEOUT_S, RETRO_DIR, SLOW_SUITE_FILE
from tests.support.tmpdirs import tracked_mkdtemp

FEATURE = "f"
PHASE_DIR = "01-first"
PHASE = {"dir": PHASE_DIR, "done_when": "pytest -q tests/x.py", "goal": "g", "depends": [], "status": "open"}
SLOW_LOG = os.path.join(".work", FEATURE, "phases", PHASE_DIR, RETRO_DIR, SLOW_SUITE_FILE)
DONE_WHEN_OK = subprocess.CompletedProcess(args="", returncode=0, stdout="ok\n", stderr="")


def _workspace() -> SimpleNamespace:
    """-> the args of a run: a fresh workspace folder (removed when the calling test ends) for FEATURE."""
    return SimpleNamespace(dir=tracked_mkdtemp(prefix="done-when-"), feature=FEATURE)


def _write_slow_log(root, rows) -> None:
    path = os.path.join(root, SLOW_LOG)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")


def _slow_row(seconds) -> dict:
    return {"kind": "slow-suite", "project": "p", "step": "acceptance", "seconds": seconds, "limit": 900}


class DoneWhenTimeoutTest(unittest.TestCase):
    def test_done_when_runs_under_the_gate_timeout(self):
        a = _workspace()
        with mock.patch("pipeline.cli_feature.subprocess.run", autospec=True, return_value=DONE_WHEN_OK) as run:
            ok, _ = cli_feature.run_done_when(a, PHASE)
        self.assertTrue(ok)
        self.assertEqual(run.call_args.kwargs["timeout"], GATE_TIMEOUT_S)

    def test_slow_recorded_run_over_the_gate_timeout_warns_on_stderr(self):
        a = _workspace()
        _write_slow_log(a.dir, [_slow_row(GATE_TIMEOUT_S + 100)])
        err = io.StringIO()
        with mock.patch("pipeline.cli_feature.subprocess.run", autospec=True, return_value=DONE_WHEN_OK), contextlib.redirect_stderr(err):
            cli_feature.run_done_when(a, PHASE)
        self.assertIn(PHASE["done_when"], err.getvalue())
        self.assertIn(str(GATE_TIMEOUT_S + 100), err.getvalue())

    def test_no_slow_row_gives_no_warning(self):
        a = _workspace()
        _write_slow_log(a.dir, [_slow_row(GATE_TIMEOUT_S - 100)])
        err = io.StringIO()
        with mock.patch("pipeline.cli_feature.subprocess.run", autospec=True, return_value=DONE_WHEN_OK), contextlib.redirect_stderr(err):
            cli_feature.run_done_when(a, PHASE)
        self.assertEqual(err.getvalue(), "")

    def test_missing_slow_log_gives_no_warning(self):
        a = _workspace()
        err = io.StringIO()
        with mock.patch("pipeline.cli_feature.subprocess.run", autospec=True, return_value=DONE_WHEN_OK), contextlib.redirect_stderr(err):
            cli_feature.run_done_when(a, PHASE)
        self.assertEqual(err.getvalue(), "")


if __name__ == "__main__":
    unittest.main()
