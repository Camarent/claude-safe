"""pr-ready gates skip a project gate that has a green record for the identical tree; any other tree or a missing record runs it again."""

import os
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import final_check
from pipeline import gate_keep, gate_record, pr_checks
from pipeline.configuration import ENV_QRUN_NO_RECORD, GATE_KIND_FULL
from tests.support.gate_record import gate_run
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

    def record_pass(self, *cmds, rc=0):
        for cmd in cmds or (CHECK, COMPLEXITY_GATE):
            gate_run(self.repo, cmd, rc)

    def run_gates(self, cfg=CFG):
        fake = FakeRunner()
        note = pr_checks.gates_gate(self.repo, cfg, "stage/x", runner=fake)
        return fake.seen, note

    def test_green_record_of_identical_tree_skips_gate_and_names_it(self):
        self.record_pass()
        seen, note = self.run_gates()
        self.assertEqual(seen, [EXTRA_CI])
        self.assertRegex(note, r"(?m)^pr-ready gates: 1 ran green, 2 kept from \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertIn(f"skipped {CHECK}: identical passed tree", note)
        self.assertIn(f"skipped {COMPLEXITY_GATE}: identical passed tree", note)
        self.assertIn("passed at ", note)

    def test_one_gate_without_a_pass_runs_them_all_in_their_order(self):
        for passed in (CHECK, COMPLEXITY_GATE):
            with self.subTest(passed):
                self.record_pass(passed)
                seen, note = self.run_gates()
                self.assertEqual(seen, [CHECK, COMPLEXITY_GATE, EXTRA_CI])
                self.assertIn("pr-ready gates: 3 ran green", note)
                self.assertNotIn("skipped", note)
                os.remove(os.path.join(self.repo, ".git", "gate-runs.jsonl"))

    def test_an_error_in_the_look_up_runs_the_gates(self):
        self.record_pass()
        with mock.patch.object(gate_record, "passed_gates", side_effect=OSError("no disk")):
            self.assertEqual(self.run_gates()[0], [CHECK, COMPLEXITY_GATE, EXTRA_CI])

    def test_the_time_in_the_count_is_that_of_the_last_pass(self):
        now = time.time()
        gate_run(self.repo, CHECK, now=now - 600)
        gate_run(self.repo, COMPLEXITY_GATE, now=now - 60)
        self.assertIn(f"2 kept from {gate_record.passed_at({'ts': now - 60})}", self.run_gates()[1])

    def test_an_uncommitted_change_runs_the_gates_even_when_the_passes_are_on_the_same_files(self):
        with open(os.path.join(self.repo, ".github", "workflows", "ci.yml"), "a", encoding="utf-8") as fh:
            fh.write("# changed\n")
        self.record_pass()
        self.assertEqual(self.run_gates()[0], [CHECK, COMPLEXITY_GATE, EXTRA_CI])
        git(self.repo, "commit", "-qam", "the same files, committed")
        self.assertEqual(self.run_gates()[0], [EXTRA_CI])

    def test_a_contained_gate_is_named_and_not_counted_and_its_later_red_takes_the_pass_back(self):
        cfg = {**CFG, "gates_merge": [{"name": "all", "cmd": "make all", "contains": ["check", "ccn"]}]}
        seen, note = self.run_gates(cfg)
        self.assertEqual(seen, ["make all", EXTRA_CI])
        self.assertIn("pr-ready gates: 2 ran green, 2 contained in all\n", note)
        self.record_pass("make all")
        seen, note = self.run_gates(cfg)
        self.assertEqual(seen, [EXTRA_CI])
        self.assertRegex(note, r"pr-ready gates: 1 ran green, 1 kept from \S+Z, 2 contained in all\n")
        self.record_pass(CHECK, rc=1)
        self.assertEqual(self.run_gates(cfg)[0], ["make all", EXTRA_CI])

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

    def test_no_record_runs_gate(self):
        seen, note = self.run_gates()
        self.assertIn(CHECK, seen)
        self.assertNotIn("skipped", note)

    def test_red_record_does_not_skip_gate(self):
        self.record_pass(rc=1)
        seen, _note = self.run_gates()
        self.assertIn(CHECK, seen)

    def test_gate_that_edits_tree_makes_later_gate_run_again(self):
        self.record_pass(COMPLEXITY_GATE)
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
        env = {k: v for k, v in os.environ.items() if k != ENV_QRUN_NO_RECORD} | gate_keep.step_env(GATE_KIND_FULL)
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
