"""Script steps: a start line before the step runs, heartbeat lines while it runs past HEARTBEAT_S, and one result line at the end."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import driver, driver_script
from pipeline.configuration.literals import TOOL_ENV_PREFIX

HEARTBEAT_ENV = TOOL_ENV_PREFIX + "HEARTBEAT_S"  # env override of the HEARTBEAT_S tool setting: 0.2 s between heartbeat lines
STUB = "import time\ntime.sleep(0.7)  # past several heartbeats; nothing busy-waits\nprint('VERDICT: PASS')\n"


class ScriptHeartbeatTest(unittest.TestCase):
    def test_start_heartbeat_and_result_lines_for_a_long_step(self):
        with tempfile.TemporaryDirectory() as td, mock.patch.dict(os.environ, {HEARTBEAT_ENV: "0.2"}):
            with open(os.path.join(td, "stub.py"), "w", encoding="utf-8") as f:
                f.write(STUB)
            err = io.StringIO()
            with mock.patch.object(driver_script, "SCRIPT_PREFIX", f"python3 -I {td}/"), contextlib.redirect_stderr(err):
                r = driver.run_script(f"{driver_script.SCRIPT_PREFIX}stub.py", td, timeout=30, step="stub")
        lines = err.getvalue().splitlines()
        self.assertTrue(lines[0].startswith("script start: step stub"), lines)
        self.assertTrue(any(ln.startswith("script heartbeat:") for ln in lines), lines)
        self.assertTrue(lines[-1].startswith("script result: PASS in "), lines)
        self.assertTrue(r["result"].startswith("VERDICT: PASS"), r["result"])

    def test_non_finite_limit_fails_without_spawning(self):
        # pr_checks_timeout: Infinity or NaN in pipeline.json: the step must FAIL at once, not run with no limit
        for limit in (float("inf"), float("nan")):
            with (
                self.subTest(limit=limit),
                mock.patch.object(driver.subprocess, "Popen", side_effect=AssertionError("spawned")),
                contextlib.redirect_stderr(io.StringIO()),
            ):
                r = driver.run_script(f"{driver_script.SCRIPT_PREFIX}stub.py", ".", timeout=limit, step="stub")
                self.assertTrue(r["result"].startswith("VERDICT: FAIL"), r["result"])
                self.assertIn("non-finite limit", r["result"])
                self.assertTrue(r["error"])


if __name__ == "__main__":
    unittest.main()
