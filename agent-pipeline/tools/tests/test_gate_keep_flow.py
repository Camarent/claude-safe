"""The checks of one feature, from the base preflight to the final test, with the real scripts on a real repo: how often does each check really run?
Each check appends its name and its folder to a log outside the repo."""

import argparse
import contextlib
import io
import json
import os
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import merge_wave
from audit import final_check, taskgates
from pipeline import branches, gate_record, pr_checks, worktree, worktree_merge
from pipeline.configuration import DONE, FAIL, METRICS_LOG, ci_gate_env
from tests.support.gate_record import gate_pass
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

STAGE = "s"
T1, T2 = "task-1", "task-2"


class Case(unittest.TestCase):
    contains: tuple = ()
    more: dict = {}

    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        env = mock.patch.dict(os.environ, ident)
        env.start()
        self.addCleanup(env.stop)
        self.t = tracked_mkdtemp()
        self.main, self.log, self.work = Path(self.t, "main"), Path(self.t, "log"), Path(self.t, ".work", STAGE)
        self.script = Path(self.t, "check")  # `check NAME`: red when the file `red-NAME` is in the checkout
        self.script.write_text(f'#!/bin/sh\necho "$1 $PWD" >> {self.log}\n[ ! -e "red-$1" ]\n')
        self.script.chmod(0o755)
        merge_gate = {"name": "merge", "cmd": f"{self.script} merge", **({"contains": list(self.contains)} if self.contains else {})}
        self.cfg = {
            "repo": "main",
            "branch_work": "dev",
            "worktrees": True,
            "gates": [{"name": "unit", "cmd": f"{self.script} unit"}],
            "gates_merge": [merge_gate],
            **self.more,
        }
        Path(self.t, "pipeline.local.json").write_text(json.dumps(self.cfg))
        self.main.mkdir()
        git(self.main, "init", "-q", "-b", "dev")
        self.commit("base")

    def commit(self, name):
        (self.main / name).write_text("x\n")
        git(self.main, "add", "-A")
        git(self.main, "commit", "-qm", f"add {name}")

    def ran(self):
        """-> {check: runs since the last call}."""
        lines = self.log.read_text().splitlines() if self.log.exists() else []
        self.log.unlink(missing_ok=True)
        return dict(Counter(line.split()[0] for line in lines))

    def preflight(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertEqual(branches.red_base_block(argparse.Namespace(dir=self.t, stage=STAGE, feature="", dry_run=False)), "")
        return err.getvalue()

    def job(self, task, *names):
        root = Path(worktree.create(self.t, STAGE, task)["root"])
        for name in names:
            (root / name).write_text(f"{task}\n")
        worktree_merge.commit(self.t, STAGE, task, f"feat(x): work of {task}")

    def task_gate(self, task):
        verdict, text = taskgates.run(STAGE, task, self.t)
        self.assertEqual(verdict, DONE, text)
        return text

    def merge(self, *tasks, verdict=DONE):
        got, text = merge_wave.run(self.t, STAGE, list(tasks))
        self.assertEqual(got, verdict, text)
        return text

    def pr_ready(self):
        return pr_checks.gates_gate(str(self.main), self.cfg, "dev", log=str(self.work / METRICS_LOG))

    def pass_elsewhere(self):
        """Record a pass of each check on the files of the main checkout, in another checkout and with the PATH of the final test."""
        other = str(Path(self.t, "other"))
        git(self.main, "worktree", "add", "-q", "--detach", other)
        with mock.patch.dict(os.environ, {"PATH": ci_gate_env(str(self.main))["PATH"]}):
            gate_pass(other, f"{self.script} unit", f"{self.script} merge")

    def final(self, verdict=DONE):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            final_check.main(["--dir", self.t, "--stage", STAGE])
        self.assertTrue(out.getvalue().startswith(f"VERDICT: {verdict}"), out.getvalue())
        return out.getvalue()

    def not_run(self):
        rows = [json.loads(line) for line in (self.work / METRICS_LOG).read_text().splitlines()]
        return [(r["kind"], r["gate"], r["why"]) for r in rows if r.get("skipped")]


class SequenceTest(Case):
    def test_the_checks_of_a_step_run_all_or_not_at_all(self):
        self.preflight()
        self.assertEqual(self.ran(), {"unit": 1, "merge": 1})
        self.job(T1, "a")
        self.task_gate(T1)
        self.assertEqual(self.ran(), {"unit": 1}, "the merge check passed on the stage base in the preflight")
        self.merge(T1)
        self.assertEqual(self.ran(), {"unit": 1, "merge": 1}, "the gate run of the task had no merge check")
        self.job(T2, "b")
        self.task_gate(T2)
        self.assertEqual(self.ran(), {"unit": 1})
        self.merge(T2)
        self.assertEqual(self.ran(), {"unit": 1, "merge": 1})
        text = self.pr_ready()
        self.assertEqual(self.ran(), {}, "the merge passed both on this tree")
        self.assertIn(f"skipped {self.script} merge: identical passed tree", text)
        self.final()
        first = self.ran()
        text = self.final()
        self.assertEqual(self.ran(), {}, "a second final test on the same tree")
        self.assertRegex(text, r"^VERDICT: DONE\nall 2 checks kept from the gate run at \S+Z; none ran now\n")
        self.assertRegex(text, r"gate merge: skipped, identical passed tree \w{40}, record .* passed at \d{4}-")
        self.assertEqual(first, {"unit": 1, "merge": 1}, "the first final test has a PATH of its own")
        self.assertEqual(
            self.not_run(),
            [
                ("full", "merge", "kept"),  # the comparison on the stage base
                ("full", "unit", "kept"),  # pr-ready
                ("full", "merge", "kept"),
                ("full", "unit", "kept"),  # the second final test
                ("full", "merge", "kept"),
            ],
        )

    def test_a_task_with_the_files_of_another_one_and_a_second_comparison_need_no_run(self):
        self.job(T1, "a")
        self.task_gate(T1)
        self.assertEqual(self.ran(), {"unit": 1, "merge": 1})
        root = Path(worktree.create(self.t, STAGE, T2)["root"])
        (root / "a").write_text(f"{T1}\n")
        worktree_merge.commit(self.t, STAGE, T2, "feat(x): the same work")
        (self.work / taskgates.BASE_TIERS_STAMP).unlink()
        self.assertIn("gate unit: skipped, identical passed tree", self.task_gate(T2))
        self.assertEqual(self.ran(), {})

    def test_a_second_feature_from_the_merged_tree_needs_no_preflight_run(self):
        self.preflight()
        self.ran()
        git(self.main, "commit", "-q", "--allow-empty", "-m", "a commit that changes no file")
        err = self.preflight()
        self.assertEqual(self.ran(), {})
        self.assertNotIn("preflight: running", err)
        self.assertIn("gate merge: skipped, identical passed tree", err)
        self.assertEqual(self.not_run(), [("merge", "unit", "kept"), ("merge", "merge", "kept")])

    def test_a_change_between_two_steps_runs_everything_again(self):
        self.job(T1, "a")
        self.merge(T1)
        self.pr_ready()
        self.ran()
        self.commit("later")
        self.pr_ready()
        self.assertEqual(self.ran(), {"unit": 1, "merge": 1})


class OtherCheckoutTest(Case):
    def test_a_pass_from_another_checkout_counts_at_pr_ready_and_not_at_the_final_test(self):
        self.pass_elsewhere()
        self.pr_ready()
        self.assertEqual(self.ran(), {})
        self.final()
        self.assertEqual(self.ran(), {"unit": 1, "merge": 1})


class CiJudgesTest(Case):
    """CI runs the checks before the code lands, and the final test here still has a PATH of its own."""

    more: dict = {"final_gates": "ci"}

    def test_pr_ready_takes_the_passes_of_the_merge_and_the_final_test_its_own(self):
        self.job(T1, "a")
        self.task_gate(T1)
        self.merge(T1)
        self.assertEqual(self.ran(), {"unit": 2, "merge": 2})  # merge: also the comparison on the stage base
        self.pr_ready()
        self.assertEqual(self.ran(), {})
        self.final()
        self.assertEqual(self.ran(), {"unit": 1, "merge": 1})
        text = self.final()
        self.assertEqual(self.ran(), {})
        self.assertRegex(text, r"^VERDICT: DONE\nall 2 checks kept from the gate run at \S+Z; none ran now\n")


class FinalOnCiTest(Case):
    """CI judges the final checks, so no gate run here has them, and the comparison on the stage base does not ask for them."""

    more: dict = {"final_gates": "ci", "gates_final": [{"name": "last", "cmd": "false"}]}

    def test_the_comparison_takes_the_gate_run_of_the_preflight(self):
        self.preflight()
        self.ran()
        self.job(T1, "a")
        self.task_gate(T1)
        self.assertEqual(self.ran(), {"unit": 1})
        self.assertEqual(self.not_run(), [("full", "merge", "kept")])


class ContainsTest(Case):
    contains = ("unit",)

    def test_a_contained_check_has_no_exit_code_in_the_metrics(self):
        self.job(T1, "red-merge")
        self.merge(T1, verdict=FAIL)
        rows = [r for line in (self.work / METRICS_LOG).read_text().splitlines() if "gate" in (r := json.loads(line))]
        self.assertEqual([(r["gate"], r.get("rc"), r.get("why")) for r in rows], [("unit", None, "contained"), ("merge", 1, None)])
        self.assertNotIn("rc", rows[0])

    def test_the_part_runs_at_the_task_and_not_beside_the_whole(self):
        self.job(T1, "a")
        self.task_gate(T1)
        self.assertEqual(self.ran(), {"unit": 1, "merge": 1})  # merge: the comparison on the stage base
        text = self.merge(T1)
        self.assertEqual(self.ran(), {"merge": 1})
        self.assertIn("gate unit: not run on its own, `merge` contains it", text)
        self.assertIn("gate unit: not run on its own, `merge` contains it", self.pr_ready())
        self.assertEqual(self.ran(), {})
        self.final()
        self.assertEqual(self.ran(), {"merge": 1})


class LeftoverTest(Case):
    """`build` writes an ignored folder that `test` reads. With a tree gone back to an earlier state, the folder holds the output of the other tree."""

    more: dict = {"gates": [{"name": "build", "cmd": "cp src dist"}, {"name": "test", "cmd": "grep -q good dist"}], "gates_merge": []}

    def setUp(self):
        super().setUp()
        (self.main / ".gitignore").write_text("dist\n")
        self.state("bad")

    def state(self, text):
        (self.main / "src").write_text(text + "\n")
        git(self.main, "add", "-A")
        git(self.main, "commit", "-qm", text)

    def test_the_final_test_is_red_again_on_a_tree_where_it_was_red(self):
        self.final(FAIL)
        self.state("good")
        self.final()
        self.state("bad")
        self.assertNotIn("kept", self.final(FAIL))

    def results(self):
        return [(r["cmd"][-1].split()[0], r["rc"]) for r in gate_record.records(str(self.main))]

    def write_cfg(self, **change):
        Path(self.t, "pipeline.local.json").write_text(json.dumps({**self.cfg, **change}))

    def test_a_red_final_test_whose_last_rerun_left_no_record_is_red_again(self):
        """`build` is red once, `test` passes on the `dist` of older files, `build` passes on its rerun, and the rerun of `test` is killed with its launcher."""
        (self.main / "dist").write_text("good\n")
        flaky, seen = Path(self.t, "flaky"), Path(self.t, "seen")
        build = f"cp src dist.new; [ -e {flaky} ] || {{ touch {flaky}; exit 1; }}; mv dist.new dist"
        test = f"echo x >> {seen}; [ $(wc -l < {seen}) != 2 ] || kill -9 $PPID; grep -q good dist"
        (self.main / ".gitignore").write_text("dist\ndist.new\n")
        git(self.main, "commit", "-qam", "ignore")
        self.write_cfg(gates=[{"name": "build", "cmd": build}, {"name": "test", "cmd": test}])
        self.final(FAIL)
        self.assertEqual([rc for _cmd, rc in self.results()], [1, 0, 0], "the sequence of the review")
        self.assertNotIn("kept", self.final(FAIL))

    def test_checks_put_into_another_order_run(self):
        build, test = self.cfg["gates"]
        (self.main / "dist").write_text("good\n")
        self.write_cfg(gates=[test, build])
        self.final()
        self.assertIn("none ran now", self.final())
        self.write_cfg()
        self.assertNotIn("kept", self.final(FAIL))

    def test_pr_ready_is_red_too(self):
        self.final(FAIL)
        self.state("good")
        self.final()
        self.state("bad")
        with self.assertRaisesRegex(pr_checks.BlockedError, "grep -q good dist"):
            self.pr_ready()

    def test_the_task_gate_and_the_merge_are_red_too(self):
        self.state("good")
        root = Path(worktree.create(self.t, STAGE, T1)["root"])
        for text, verdict in (("bad", FAIL), ("good and new", DONE), ("bad", FAIL)):
            (root / "src").write_text(text + "\n")
            worktree_merge.commit(self.t, STAGE, T1, f"feat(x): state {text}")
            self.assertEqual(taskgates.run(STAGE, T1, self.t)[0], verdict, text)
        (self.main / "dist").write_text("good\n")  # the output of the base
        self.merge(T1, verdict=FAIL)


class RedTest(Case):
    def test_a_red_merge_is_compared_on_the_task_tree_with_the_red_check_only_and_runs_again_next_time(self):
        self.job(T1, "red-merge")
        self.merge(T1, verdict=FAIL)
        runs = self.ran()
        self.assertEqual(runs["unit"], 1, "the green check is not part of the comparison")
        self.assertGreater(runs["merge"], 2)  # the run, its rerun and the one on the task tree
        self.merge(T1, verdict=FAIL)
        self.assertGreater(self.ran()["merge"], 0)


if __name__ == "__main__":
    unittest.main()
