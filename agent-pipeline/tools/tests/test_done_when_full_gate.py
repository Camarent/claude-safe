"""A phase done_when that is the project's full check runs under the full-gate script limit with the full gate kind; a narrow done_when keeps the gate timeout."""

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
from pipeline.configuration import ENV_GATE_KIND, GATE_KIND_FULL, GATE_TIMEOUT_S, RETRO_DIR, SLOW_SUITE_FILE
from pipeline.util import script_timeout
from tests.support.tmpdirs import tracked_mkdtemp

FEATURE = "f"
PHASE_DIR = "01-first"
FULL_CMD = "scripts/dev.sh check"
NARROW_CMD = "scripts/dev.sh pytest tests/x.py"
PIPELINE_JSON = {"gates": [{"name": "check", "cmd": FULL_CMD}]}
SLOW_LOG = os.path.join(".work", FEATURE, "phases", PHASE_DIR, RETRO_DIR, SLOW_SUITE_FILE)
DONE_WHEN_OK = subprocess.CompletedProcess(args="", returncode=0, stdout="ok\n", stderr="")


def _phase(done_when: str) -> dict:
    return {"dir": PHASE_DIR, "done_when": done_when, "goal": "g", "depends": [], "status": "open"}


def _workspace() -> SimpleNamespace:
    """-> the args of a run: a fresh workspace folder with the project's pipeline.json (removed when the calling test ends)."""
    d = tracked_mkdtemp(prefix="done-when-full-")
    with open(os.path.join(d, "pipeline.local.json"), "w", encoding="utf-8") as f:
        json.dump(PIPELINE_JSON, f)
    return SimpleNamespace(dir=d, feature=FEATURE)


def _write_slow_log(root, seconds) -> None:
    path = os.path.join(root, SLOW_LOG)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(json.dumps({"kind": "slow-suite", "project": "p", "step": "acceptance", "seconds": seconds, "limit": 900}) + "\n")


@contextlib.contextmanager
def _no_inherited_gate_kind():
    """Runs the body with ENV_GATE_KIND unset, so an outer reviewer session cannot change the expected env."""
    with mock.patch.dict(os.environ):
        os.environ.pop(ENV_GATE_KIND, None)
        yield


class DoneWhenFullGateTest(unittest.TestCase):
    def test_full_check_done_when_runs_under_the_full_gate_limit(self):
        a = _workspace()
        with _no_inherited_gate_kind(), mock.patch("pipeline.cli_feature.subprocess.run", autospec=True, return_value=DONE_WHEN_OK) as run:
            ok, _ = cli_feature.run_done_when(a, _phase(FULL_CMD))
        self.assertTrue(ok)
        self.assertEqual(run.call_args.kwargs["timeout"], script_timeout())
        self.assertEqual(run.call_args.kwargs["env"][ENV_GATE_KIND], GATE_KIND_FULL)

    def test_narrow_done_when_keeps_the_gate_timeout_and_no_gate_kind(self):
        a = _workspace()
        with _no_inherited_gate_kind(), mock.patch("pipeline.cli_feature.subprocess.run", autospec=True, return_value=DONE_WHEN_OK) as run:
            ok, _ = cli_feature.run_done_when(a, _phase(NARROW_CMD))
        self.assertTrue(ok)
        self.assertEqual(run.call_args.kwargs["timeout"], GATE_TIMEOUT_S)
        self.assertNotIn(ENV_GATE_KIND, run.call_args.kwargs["env"])

    def test_slow_run_under_the_full_limit_gives_no_warning(self):
        a = _workspace()
        _write_slow_log(a.dir, GATE_TIMEOUT_S + 100)
        err = io.StringIO()
        with mock.patch("pipeline.cli_feature.subprocess.run", autospec=True, return_value=DONE_WHEN_OK), contextlib.redirect_stderr(err):
            cli_feature.run_done_when(a, _phase(FULL_CMD))
        self.assertEqual(err.getvalue(), "")

    def test_slow_run_over_the_full_limit_warns_on_stderr(self):
        a = _workspace()
        _write_slow_log(a.dir, script_timeout() + 100)
        err = io.StringIO()
        with mock.patch("pipeline.cli_feature.subprocess.run", autospec=True, return_value=DONE_WHEN_OK), contextlib.redirect_stderr(err):
            cli_feature.run_done_when(a, _phase(FULL_CMD))
        self.assertIn(str(script_timeout() + 100), err.getvalue())


if __name__ == "__main__":
    unittest.main()
