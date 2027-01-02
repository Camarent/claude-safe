"""pr-ready gates skip a project gate that has a green record for the identical tree; any other tree or a missing record runs it again."""

import os
import subprocess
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
from tests.support.gate_record import gate_pass, gate_run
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
    """Records each command it runs; every command is green but those of RED."""

    def __init__(self, red=()):
        self.seen, self.red = [], red

    def __call__(self, args, cwd, timeout, env=None):
        self.seen.append(args[-1])
        return SimpleNamespace(returncode=int(args[-1] in self.red), stdout="", stderr="")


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

    def record_pass(self, *cmds):
        gate_pass(self.repo, *(cmds or (CHECK, COMPLEXITY_GATE)))

    def run_gates(self, cfg=CFG, red=()):
        fake = FakeRunner(red)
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
        with mock.patch.object(gate_record, "passed_run", side_effect=OSError("no disk")):
            self.assertEqual(self.run_gates()[0], [CHECK, COMPLEXITY_GATE, EXTRA_CI])

    def test_the_line_when_nothing_ran_says_so(self):
        now = time.time() - 60
        gate_pass(self.repo, CHECK, COMPLEXITY_GATE, now=now)
        at = gate_record.passed_at({"ts": now})
        self.assertIn(f"1 ran green, 2 kept from {at}", self.run_gates()[1])
        os.remove(os.path.join(self.repo, ".github", "workflows", "ci.yml"))
        git(self.repo, "commit", "-qam", "no CI line")
        gate_pass(self.repo, CHECK, COMPLEXITY_GATE, now=now)
        seen, note = self.run_gates()
        self.assertEqual((seen, note.splitlines()[0]), ([], f"pr-ready gates: all 2 checks kept from the gate run at {at}; none ran now"))

    def test_a_red_gate_takes_back_the_pass_of_a_shorter_gate_run(self):
        cfg = {**CFG, "gates_merge": [{"name": "all", "cmd": "make all"}]}
        self.record_pass()
        with self.assertRaises(pr_checks.BlockedError):
            self.run_gates(cfg, red=(CHECK,))
        self.assertEqual([(r["rc"], r["cmd"][-1]) for r in gate_record.records(self.repo)][-2:], [(1, CHECK)] * 2)
        self.assertEqual(self.run_gates()[0], [CHECK, COMPLEXITY_GATE, EXTRA_CI])

    def test_a_timed_out_gate_takes_it_back_too(self):
        self.record_pass()

        def runner(args, _cwd, timeout, env=None):
            raise pr_checks.BlockedError("timed out") from subprocess.TimeoutExpired(args, timeout)

        cfg = {**CFG, "gates_merge": [{"name": "all", "cmd": "make all"}]}
        with self.assertRaises(pr_checks.BlockedError):
            pr_checks.gates_gate(self.repo, cfg, "stage/x", runner=runner)
        self.assertEqual(self.run_gates()[0], [CHECK, COMPLEXITY_GATE, EXTRA_CI])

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
        gate_run(self.repo, CHECK, 1)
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
        self.record_pass()
        gate_run(self.repo, CHECK, 1)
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
        cfg = {"gates": [{"name": "ok", "cmd": cmd}], "gates_merge": [], "gates_final": []}
        env = {k: v for k, v in os.environ.items() if k != ENV_QRUN_NO_RECORD}
        gate = gate_keep.begin(cfg, gate_keep.without_contained(cfg, cfg["gates"]), self.repo, GATE_KIND_FULL, env)
        results = final_check.run_all([cmd], self.repo, gate.env)
        self.assertEqual(results[0][1], 0, results[0][3])
        gate.finish(results)
        fake = FakeRunner()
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
