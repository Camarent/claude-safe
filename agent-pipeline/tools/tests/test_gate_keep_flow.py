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

    def pr_ready(self, **kw):
        return pr_checks.gates_gate(str(self.main), self.cfg, "dev", log=str(self.work / METRICS_LOG), **kw)

    def pass_elsewhere(self):
        """Record a pass of each check on the files of the main checkout, in another checkout and with the PATH of the final test."""
        other = str(Path(self.t, "other"))
        git(self.main, "worktree", "add", "-q", "--detach", other)
        with mock.patch.dict(os.environ, {"PATH": ci_gate_env(str(self.main))["PATH"]}):
            for name in ("unit", "merge"):
                gate_record.record(other, gate_record.shell_argv(f"{self.script} {name}"), 0)

    def final(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            final_check.main(["--dir", self.t, "--stage", STAGE])
        self.assertTrue(out.getvalue().startswith("VERDICT: DONE"), out.getvalue())
        return out.getvalue()

    def not_run(self):
        rows = [json.loads(line) for line in (self.work / METRICS_LOG).read_text().splitlines()]
        return [(r["kind"], r["gate"], r["why"]) for r in rows if r.get("skipped")]


class SequenceTest(Case):
    def test_each_tree_is_checked_once(self):
        self.preflight()
        self.assertEqual(self.ran(), {"unit": 1, "merge": 1})
        self.job(T1, "a")
        self.task_gate(T1)
        self.assertEqual(self.ran(), {"unit": 1}, "the merge check passed on the stage base in the preflight")
        self.merge(T1)
        self.assertEqual(self.ran(), {"merge": 1}, "the tree of the only task is the merged tree, so its unit pass counts")
        self.job(T2, "b")
        self.task_gate(T2)
        self.assertEqual(self.ran(), {"unit": 1})
        self.merge(T2)
        self.assertEqual(self.ran(), {"merge": 1})
        text = self.pr_ready()
        self.assertEqual(self.ran(), {"unit": 1}, "the unit pass is from the worktree of the task, the merge pass from this checkout")
        self.assertIn(f"skipped {self.script} merge: identical passed tree", text)
        self.final()
        first = self.ran()
        text = self.final()
        self.assertEqual(self.ran(), {}, "a second final test on the same tree")
        self.assertIn("2 of 2 checks did not run now: unit, merge.", text)
        self.assertRegex(text, r"gate merge: skipped, identical passed tree \w{40}, record .* passed at \d{4}-")
        self.assertEqual(first, {"unit": 1, "merge": 1}, "the first final test has a PATH of its own")
        self.assertEqual(
            self.not_run(),
            [
                ("full", "merge", "kept"),  # the comparison on the stage base
                ("merge", "unit", "kept"),
                ("merge", "unit", "kept"),
                ("full", "merge", "kept"),  # pr-ready
                ("full", "unit", "kept"),  # the second final test
                ("full", "merge", "kept"),
            ],
        )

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
    def test_a_pass_from_another_checkout_does_not_count_at_the_final_test_and_pr_ready(self):
        self.pass_elsewhere()
        self.pr_ready()
        self.assertEqual(self.ran(), {"unit": 1, "merge": 1})
        self.final()
        self.assertEqual(self.ran(), {"unit": 1, "merge": 1})


class CiJudgesTest(Case):
    """CI runs the checks before the code lands, so pr-ready takes a pass from the worktree of a task. The final test still has a PATH of its own."""

    more: dict = {"final_gates": "ci"}

    def test_pr_ready_takes_the_passes_of_the_task_and_the_merge_and_the_final_test_its_own(self):
        self.job(T1, "a")
        self.task_gate(T1)
        self.merge(T1)
        self.assertEqual(self.ran(), {"unit": 1, "merge": 2})  # merge: also the comparison on the stage base
        self.pr_ready()
        self.assertEqual(self.ran(), {})
        self.final()
        self.assertEqual(self.ran(), {"unit": 1, "merge": 1})
        text = self.final()
        self.assertEqual(self.ran(), {})
        self.assertIn("2 of 2 checks did not run now: unit, merge.", text)

    def test_pr_ready_without_an_answer_of_ci_takes_no_pass_from_another_checkout(self):
        self.pass_elsewhere()
        self.pr_ready()
        self.assertEqual(self.ran(), {})
        self.pr_ready(everything=True)
        self.assertEqual(self.ran(), {"unit": 1, "merge": 1})


class ContainsTest(Case):
    contains = ("unit",)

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
