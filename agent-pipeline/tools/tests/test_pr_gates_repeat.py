"""pr-ready gates skip a project gate that has a green record for the identical tree; any other tree or a missing record runs it again."""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import final_check
from pipeline import gate_record, pr_checks
from pipeline.configuration import ENV_QRUN_NO_RECORD, ci_gate_env
from tests.support.gitrepo import git

CI_YML = """\
name: ci
jobs:
  test:
    steps:
      - run: scripts/dev.sh check
      - run: scripts/dev.sh extra-ci
"""

CFG = {
    "gates": [{"name": "check", "cmd": "scripts/dev.sh check"}, {"name": "ccn", "cmd": "scripts/dev.sh ccn"}],
    "gates_merge": [],
    "gates_final": [],
}
CHECK = "scripts/dev.sh check"
COMPLEXITY_GATE = "scripts/dev.sh ccn"
EXTRA_CI = "scripts/dev.sh extra-ci"


class FakeRunner:
    """Records each command it runs; every command is green."""

    def __init__(self):
        self.seen = []

    def __call__(self, args, cwd, timeout, env=None):
        self.seen.append(args[-1])
        return SimpleNamespace(returncode=0, stdout="", stderr="")


class PrGatesRepeatTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = self.tmp.name
        wf = os.path.join(self.repo, ".github", "workflows")
        os.makedirs(wf)
        with open(os.path.join(wf, "ci.yml"), "w", encoding="utf-8") as fh:
            fh.write(CI_YML)
        git(self.repo, "init", "-q")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "base")  # a checkout with uncommitted changes reuses nothing

    def record_pass(self, cmd=CHECK, rc=0):
        gate_record.record(self.repo, ["sh", "-c", cmd], rc)

    def run_gates(self):
        fake = FakeRunner()
        note = pr_checks.gates_gate(self.repo, CFG, "stage/x", runner=fake)
        return fake.seen, note

    def test_green_record_of_identical_tree_skips_gate_and_names_it(self):
        self.record_pass()
        seen, note = self.run_gates()
        self.assertNotIn(CHECK, seen)
        self.assertIn(COMPLEXITY_GATE, seen)
        self.assertIn(EXTRA_CI, seen)
        self.assertIn(f"skipped {CHECK}: identical passed tree", note)
        self.assertIn("passed at ", note)

    def test_edited_tree_runs_gate_again(self):
        self.record_pass()
        with open(os.path.join(self.repo, "edit.txt"), "w", encoding="utf-8") as fh:
            fh.write("changed\n")
        seen, note = self.run_gates()
        self.assertIn(CHECK, seen)
        self.assertNotIn("skipped", note)

    def test_new_commit_runs_gate_again(self):
        self.record_pass()
        with open(os.path.join(self.repo, "new.txt"), "w", encoding="utf-8") as fh:
            fh.write("new\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "new file")
        seen, note = self.run_gates()
        self.assertIn(CHECK, seen)
        self.assertNotIn("skipped", note)

    def test_the_coverage_gate_takes_only_a_pass_with_the_path_it_runs_with(self):
        cfg = {"gates": [{"name": pr_checks.COV_GATE_NAME, "cmd": CHECK}]}
        self.record_pass()
        fake = FakeRunner()
        pr_checks.gates_gate(self.repo, cfg, "stage/x", runner=fake)
        self.assertIn(CHECK, fake.seen)
        with mock.patch.dict(os.environ, {"PATH": ci_gate_env(self.repo)["PATH"]}):
            self.record_pass()
        fake = FakeRunner()
        pr_checks.gates_gate(self.repo, cfg, "stage/x", runner=fake)
        self.assertNotIn(CHECK, fake.seen)

    def test_no_record_runs_gate(self):
        seen, note = self.run_gates()
        self.assertIn(CHECK, seen)
        self.assertNotIn("skipped", note)

    def test_red_record_does_not_skip_gate(self):
        self.record_pass(rc=1)
        seen, _note = self.run_gates()
        self.assertIn(CHECK, seen)

    def test_record_of_other_gate_does_not_skip_gate(self):
        self.record_pass(cmd=COMPLEXITY_GATE)
        seen, _note = self.run_gates()
        self.assertIn(CHECK, seen)
        self.assertNotIn(COMPLEXITY_GATE, seen)

    def test_gate_that_edits_tree_makes_later_gate_run_again(self):
        """CHECK runs first and writes a file, so the tree moves off the start tree; COMPLEXITY_GATE's green record is for the start tree, so COMPLEXITY_GATE runs."""
        self.record_pass(cmd=COMPLEXITY_GATE)
        fake = FakeRunner()

        def writing_runner(args, cwd, timeout, env=None):
            if args[-1] == CHECK:
                with open(os.path.join(self.repo, "formatted.txt"), "w", encoding="utf-8") as fh:
                    fh.write("formatted\n")
            return fake(args, cwd, timeout, env)

        pr_checks.gates_gate(self.repo, CFG, "stage/x", runner=writing_runner)
        self.assertIn(CHECK, fake.seen)
        self.assertIn(COMPLEXITY_GATE, fake.seen)

    def pass_through_final_test(self, cmd):
        """Run CMD through the final-test runner, which writes the real record, then run the pr-ready gates on it."""
        env = {k: v for k, v in os.environ.items() if k != ENV_QRUN_NO_RECORD}
        [(_, rc, _, text)] = final_check.run_all([cmd], self.repo, env)
        self.assertEqual(rc, 0, text)
        fake = FakeRunner()
        cfg = {"gates": [{"name": "ok", "cmd": cmd}], "gates_merge": [], "gates_final": []}
        note = pr_checks.gates_gate(self.repo, cfg, "stage/x", runner=fake)
        return fake.seen, note

    def test_pass_written_by_final_test_skips_gate(self):
        seen, note = self.pass_through_final_test("true")
        self.assertNotIn("true", seen)
        self.assertIn("skipped true: ", note)

    def test_pass_of_gate_with_qrun_prefix_skips_gate(self):
        cmd = "cs-qrun -- true"
        seen, note = self.pass_through_final_test(cmd)
        self.assertNotIn(cmd, seen)
        self.assertIn(f"skipped {cmd}: ", note)


if __name__ == "__main__":
    unittest.main()
