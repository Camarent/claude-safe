"""plan_allowed rule of the plan check: a Test: part or a backticked Done command that a dev session may not run is a `sessioncmd:` error; the allowlist is the session's own (SESSION_ALLOW plus the language tools of the repo); a test run inside cs-qrun passes."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_stage
from pipeline.plan_allowed import check_session_commands

TID = "task-1"  # task id under test; a named constant keeps the asserts free of path-like literals
QRUN = "cs-qrun"  # the qrun wrapper name the rule reads
PREDICTED = "Predicted paths: src/a.py\n"


class SessionCommands(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.d = os.path.join(td.name, "stage")
        self.ws = os.path.join(td.name, "workspace")
        os.makedirs(self.d)
        os.makedirs(self.ws)

    def task(self, *lines, ws=None):
        with open(os.path.join(self.d, TID + ".md"), "w", encoding="utf-8") as f:
            f.write(PREDICTED + "\n".join(lines) + "\n")
        return check_session_commands(self.d, TID, ws or self.ws)

    def test_unwrapped_sudo_test_part_is_error(self):
        probs = self.task("Test: sudo rm -rf x")
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("sessioncmd: task-1:"))
        self.assertIn("sudo rm -rf x", probs[0])

    def test_go_commands_pass_in_a_go_repo_only(self):
        denied = self.task("Test: go vet ./...")
        self.assertEqual(len(denied), 1)
        self.assertIn("only in a repo with go.mod or go.work in its root", denied[0])
        with open(os.path.join(self.ws, "go.mod"), "w", encoding="utf-8") as f:
            f.write("module example.com/x\n")
        for cmd in ("go vet ./...", "gofmt -l .", "golangci-lint run", f"{QRUN} -- go test ./..."):
            with self.subTest(cmd):
                self.assertEqual(self.task(f"Test: {cmd}"), [])

    def test_a_command_the_project_names_in_tools_passes(self):
        with open(os.path.join(self.ws, "pipeline.json"), "w", encoding="utf-8") as f:
            f.write('{"tools": ["mytool", "bin/"]}')
        for cmd in ("mytool check", "mytool", "bin/verify --all", f"{QRUN} -- mytool check"):
            with self.subTest(cmd):
                self.assertEqual(self.task(f"Test: {cmd}"), [])
        for cmd in ("othertool check", "mytoolbox check", "sudo mytool check"):
            with self.subTest(cmd):
                self.assertEqual(len(self.task(f"Test: {cmd}")), 1)

    def test_unwrapped_venv_pytest_is_error(self):
        probs = self.task("Test: .venv/bin/pytest tests/test_x.py")
        self.assertEqual(len(probs), 1)
        self.assertIn(".venv/bin/pytest tests/test_x.py", probs[0])

    def test_wrapped_pytest_passes(self):
        self.assertEqual(self.task(f"Test: {QRUN} -- pytest tests/test_x.py"), [])

    def test_wrapped_script_test_passes(self):
        self.assertEqual(self.task(f"Test: {QRUN} -- scripts/dev.sh pytest tests/test_x.py"), [])

    def test_wrapped_venv_pytest_passes(self):
        self.assertEqual(self.task(f"Test: {QRUN} -- .venv/bin/pytest tests/test_x.py"), [])

    def test_wrapped_sudo_is_error(self):
        probs = self.task(f"Test: {QRUN} -- sudo rm -rf x")
        self.assertEqual(len(probs), 1)
        self.assertIn("sudo rm -rf x", probs[0])

    def test_negated_allowed_part_passes(self):
        self.assertEqual(self.task("Test: ! grep -q x f"), [])

    def test_negated_denied_part_is_error(self):
        probs = self.task("Test: ! sudo x")
        self.assertEqual(len(probs), 1)
        self.assertIn("sudo x", probs[0])

    def test_chained_parts_judged_one_by_one(self):
        probs = self.task(f"Test: cd src && {QRUN} -- pytest a.py && sudo rm b")
        self.assertEqual(len(probs), 1)
        self.assertIn("sudo rm b", probs[0])
        self.assertNotIn("pytest", probs[0])

    def test_background_amp_part_judged_one_by_one(self):
        probs = self.task("Test: echo x & sudo rm y")
        self.assertEqual(len(probs), 1)
        self.assertIn("sudo rm y", probs[0])

    def test_redirect_amp_is_no_separator(self):
        self.assertEqual(self.task("Test: echo x 2>&1"), [])

    def test_done_backticked_binary_path_is_error(self):
        probs = self.task("Done: the run passes `.venv/bin/pytest x` clean")
        self.assertEqual(len(probs), 1)
        self.assertIn(".venv/bin/pytest x", probs[0])

    def test_done_backticked_sudo_is_error(self):
        probs = self.task("Done: `sudo reboot` runs")
        self.assertEqual(len(probs), 1)
        self.assertIn("sudo reboot", probs[0])

    def test_done_backticked_wrapped_test_passes(self):
        self.assertEqual(self.task(f"Done: `{QRUN} -- pytest x` is green"), [])

    def test_done_backticked_symbol_or_file_is_no_finding(self):
        self.assertEqual(self.task("Done: `check_session_commands` in `plan_allowed.py` exists"), [])

    def test_check_stage_reports_the_error(self):
        # the check command mounts the rule: plan_check_stage runs it per task
        with open(os.path.join(self.d, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write("## Tasks\n- [ ] task-1 one - owner: haiku - review: task\n\n## Graph\nGraph: depends\n")
        self.task("Test: sudo rm -rf x")
        _, probs = plan_check_stage.check_stage(self.d, repo=self.ws)
        self.assertTrue(any(p.startswith("sessioncmd: task-1:") for p in probs), probs)


if __name__ == "__main__":
    unittest.main()
