"""Report preflight run as a script: the command `tool_cmd` names, on a brief and a report written to a temp dir outside the repo."""

import os
import shlex
import subprocess
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline.configuration import DONE, FAIL, VERDICT_PREFIX, tool_cmd

BRIEF = "Done: C4: mutation: skip the rule, its test fails.\n"
RED = "VERDICT: DONE\nall good\n"
GREEN = "VERDICT: DONE\nmutation: skip the rule, its test fails\n"
VERIFY = "VERDICT: DONE\nretry --verify: Test lines green; 2 gate command(s) green.\n"


class PreflightScriptTest(unittest.TestCase):
    def run_preflight(self, report_text, report_name="report-a3.md", earlier=()):
        """`earlier` holds (file name, text) pairs of the task's earlier dev reports; a None text leaves the file missing."""
        with tempfile.TemporaryDirectory() as d:
            brief = os.path.join(d, "task.md")
            report = os.path.join(d, report_name)
            with open(brief, "w", encoding="utf-8") as f:
                f.write(BRIEF)
            with open(report, "w", encoding="utf-8") as f:
                f.write(report_text)
            cmd = [*shlex.split(tool_cmd("pipeline/report_preflight.py")), "--brief", brief, "--report", report]
            for name, text in earlier:
                path = os.path.join(d, name)
                if text is not None:
                    with open(path, "w", encoding="utf-8") as f:
                        f.write(text)
                cmd += ["--earlier", path]
            return subprocess.run(cmd, cwd=d, capture_output=True, text=True, check=False, timeout=120)

    def test_script_passes_a_report_that_names_the_mutation(self):
        r = self.run_preflight(GREEN)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], f"{VERDICT_PREFIX}{DONE}")

    def test_script_fails_a_report_without_the_mutation(self):
        r = self.run_preflight(RED)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], f"{VERDICT_PREFIX}{FAIL}")
        self.assertIn("mutation", r.stdout)

    def test_script_passes_when_an_earlier_dev_report_names_the_mutation(self):
        r = self.run_preflight(RED, earlier=[("report-a2.md", GREEN)])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], f"{VERDICT_PREFIX}{DONE}")

    def test_script_fails_when_no_report_names_the_mutation(self):
        r = self.run_preflight(RED, earlier=[("report-a2.md", RED)])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], f"{VERDICT_PREFIX}{FAIL}")
        self.assertIn("mutation", r.stdout)

    def test_script_skips_a_missing_earlier_file(self):
        r = self.run_preflight(RED, earlier=[("report-gone.md", None)])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], f"{VERDICT_PREFIX}{FAIL}")
        self.assertIn("mutation", r.stdout)

    def test_script_passes_a_verify_report(self):
        r = self.run_preflight(VERIFY, "report-retry-1.md")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], f"{VERDICT_PREFIX}{DONE}")

    def test_script_fails_a_dev_report_quoting_the_verify_label(self):
        r = self.run_preflight(VERIFY, "report-a3.md")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], f"{VERDICT_PREFIX}{FAIL}")


if __name__ == "__main__":
    unittest.main()
