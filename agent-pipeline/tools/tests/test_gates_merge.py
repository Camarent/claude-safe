"""`gates_merge` (pipeline.json): gates that run only at the merge gate and the final test, never in a task's job worktree, except a red one
that the merge runs again there to record whether the task tree is red too (task_tree.red_on_tasks)."""

import argparse
import json
import os
import sys
import unittest
import unittest.mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import merge_wave
from audit import final_check, taskgates
from pipeline import phases, phases_test, plan_check_feature
from pipeline.configuration import MERGE_GATES_KEY, ConfigError, all_gates_of, gates_of, merge_gates_of, project
from tests.support.gate_record import gate_pass, gate_run
from tests.support.gates_merge import Base


class ConfigTest(Base):
    def test_merge_gates_parse_like_gates_and_all_gates_lists_both(self):
        cfg = project(self.t)
        self.assertEqual([g["name"] for g in merge_gates_of(cfg)], ["slow"])
        self.assertEqual([g["name"] for g in all_gates_of(cfg)], ["t", "slow"])
        self.assertEqual([g["name"] for g in gates_of(cfg)], ["t"])  # task gates never see it

    def test_a_bad_entry_or_a_name_used_in_both_lists_is_a_config_error(self):
        for bad, why in (
            ({MERGE_GATES_KEY: "x"}, "must be a list"),
            ({MERGE_GATES_KEY: [{"name": "a"}]}, "empty `cmd`"),
            ({MERGE_GATES_KEY: [{"name": "t", "cmd": "y"}]}, "both"),
        ):
            self.cfg.update(bad)
            self.write_cfg()
            with self.assertRaises(ConfigError, msg=why) as c:
                project(self.t)
            self.assertIn(why, str(c.exception))
            self.setUp()

    def test_selection_by_where_the_gates_run(self):
        cfg = project(self.t)
        self.assertEqual(final_check.commands(cfg), ["true"])
        self.assertEqual(final_check.commands(cfg, merge=True), ["true", self.cfg[MERGE_GATES_KEY][0]["cmd"]])
        self.assertEqual(final_check.gate_names(cfg, merge=True)[self.cfg[MERGE_GATES_KEY][0]["cmd"]], "slow")
        self.assertNotIn(self.cfg[MERGE_GATES_KEY][0]["cmd"], final_check.gate_names(cfg))
        self.cfg[MERGE_GATES_KEY][0]["parallel"] = "g"
        self.write_cfg()
        self.assertEqual(final_check.gate_groups(project(self.t), merge=True), {self.cfg[MERGE_GATES_KEY][0]["cmd"]: "g"})
        self.assertEqual(final_check.gate_groups(project(self.t)), {})

    def test_the_merge_prompt_and_final_test_step_know_the_merge_gates_the_dev_prompt_does_not(self):
        cfg = project(self.t)
        self.assertNotIn("slow", phases.gate_text(cfg))
        self.assertIn("slow", phases.gate_text(cfg, merge=True))
        self.cfg["gates"] = []
        self.write_cfg()
        a = argparse.Namespace(dir=self.t, stage="s")
        step = phases_test._final_test_step(a, project(self.t), "task-1", "final-test", None, None)
        self.assertEqual(step["agent"], "script")  # gates_merge alone is enough for the script final test


class WhereTheyRunTest(Base):
    def test_probed_on_the_base_once_at_the_first_gate_then_one_run_at_the_merge_gate(self):
        self.job()
        v, text = taskgates.run("s", "task-1", self.t)
        self.assertEqual(v, "DONE", text)
        self.assertEqual(self.hits(), 1)  # the first gate run compared the skipped merge tier on the stage base once
        v, text = merge_wave.run(self.t, "s", ["task-1"])
        self.assertEqual(v, "DONE", text)
        self.assertEqual(self.hits(), 2)
        recs = [r for r in map(json.loads, open(f"{self.t}/.work/s/metrics.jsonl", encoding="utf-8")) if r["ev"] == "gate_cmd"]
        self.assertEqual([(r["kind"], r["gate"]) for r in recs if r["gate"] == "slow"], [("merge", "slow")])
        self.assertEqual([r["kind"] for r in recs if r["gate"] == "t"], ["task", "merge"])

    def test_final_check_script_runs_it_too(self):
        out = unittest.mock.MagicMock()
        with unittest.mock.patch("builtins.print", out):
            final_check.main(["--dir", self.t])
        self.assertEqual(self.hits(), 1)
        self.assertIn("VERDICT: DONE", out.call_args_list[0][0][0])


class MergeRedTest(Base):
    """A red merge gate goes to the fix step; the base's red is never cleared (the red-base preflight blocks it before the run)."""

    def setUp(self):
        super().setUp()
        self.cfg[MERGE_GATES_KEY] = [{"name": "slow", "cmd": "exit 3"}]
        self.write_cfg()
        self.job()

    def test_red_merge_gate_goes_to_the_fix_step(self):
        v, text = merge_wave.run(self.t, "s", ["task-1"])
        self.assertEqual(v, "FAIL", text)
        self.assertIn("gate slow: FAILED", text)
        self.assertNotIn("red on the stage base too", text)

    def test_the_final_test_reports_the_red(self):
        out = unittest.mock.MagicMock()
        with unittest.mock.patch("builtins.print", out):
            final_check.main(["--dir", self.t, "--stage", "s"])
        self.assertIn("VERDICT: FAIL", out.call_args_list[0][0][0])


class FlakyGateTest(Base):
    """A red command of the merge gate and of the final test runs once more, unchanged: green then is a flake the report and the metrics name."""

    def setUp(self):
        super().setUp()
        self.mark = f"{self.t}/ran-once"
        self.cfg[MERGE_GATES_KEY] = [{"name": "slow", "cmd": f"test -e {self.mark} || {{ touch {self.mark}; exit 1; }}"}]
        self.write_cfg()

    def merge(self):
        self.job()
        return "\n".join(merge_wave.run(self.t, "s", ["task-1"]))

    def final(self):
        os.makedirs(f"{self.t}/.work/s", exist_ok=True)
        with unittest.mock.patch("builtins.print") as out:
            final_check.main(["--dir", self.t, "--stage", "s"])
        return out.call_args_list[-1][0][0].removeprefix("VERDICT: ")

    def test_a_flake_is_green_and_named(self):
        for run in (self.merge, self.final):
            with self.subTest(run=run.__name__):
                if os.path.exists(self.mark):
                    os.remove(self.mark)
                text = run()
                self.assertTrue(text.startswith("DONE"), text)
                self.assertIn("gate slow: flaky, red once and green on an unchanged rerun", text)
                recs = [r for r in map(json.loads, open(f"{self.t}/.work/s/metrics.jsonl", encoding="utf-8")) if r.get("gate") == "slow"]
                self.assertTrue(recs[-1]["flaky"])

    def test_no_rerun_when_the_setting_is_off(self):
        self.cfg["gate_flake_rerun"] = False
        self.write_cfg()
        self.assertTrue(self.final().startswith("FAIL"))

    def test_red_twice_stays_red(self):
        self.cfg[MERGE_GATES_KEY] = [{"name": "slow", "cmd": f"echo x >> {self.mark}; exit 1"}]
        self.write_cfg()
        # the merge runs the red command in the main checkout, its rerun, and once more in the job worktree (task_tree.red_on_tasks); the counts add up
        for run, runs in ((self.merge, 3), (self.final, 5)):
            with self.subTest(run=run.__name__):
                text = run()
                self.assertTrue(text.startswith("FAIL"), text)
                self.assertNotIn("flaky", text)
                with open(self.mark, encoding="utf-8") as f:
                    self.assertEqual(len(f.readlines()), runs)


class RerunProofTest(Base):
    """What a green rerun must prove, in the task gate, the merge gate and the final test alike."""

    ONCE = "test -e {mark} || {{ touch {mark}; exit 1; }}"  # red on its first run, green on the next

    def gates(self, *cmds, **cfg):
        self.once = self.ONCE.format(mark=f"{self.t}/ran-once")
        self.cfg.pop(MERGE_GATES_KEY, None)
        self.cfg["gates"] = [{"name": f"g{i}", "cmd": c.replace("ONCE", self.once)} for i, c in enumerate(cmds)]
        self.cfg.update(cfg)
        self.write_cfg()

    def task(self):
        return taskgates.run("s", "task-1", self.t)[0]

    def merge(self):
        return merge_wave.run(self.t, "s", ["task-1"])[0]

    def final(self, *extra):
        with unittest.mock.patch("builtins.print") as out:
            final_check.main(["--dir", self.t, *extra])
        return out.call_args_list[-1][0][0].splitlines()[0].removeprefix("VERDICT: ")

    def test_a_gate_after_a_flake_runs_again_on_what_the_flake_wrote(self):
        self.job()
        out = f"{self.t}/out"
        self.gates(f"ONCE; echo bad > {out}", f"grep -q good {out}", gate_reuse=False)
        for run in (self.task, self.merge, self.final):
            with self.subTest(run=run.__name__):
                if os.path.exists(f"{self.t}/ran-once"):
                    os.remove(f"{self.t}/ran-once")
                with open(out, "w", encoding="utf-8") as f:
                    f.write("good\n")  # left by an earlier build
                self.assertEqual(run(), "FAIL")

    def test_a_green_that_the_rerun_took_back_is_not_reused_by_the_next_gate_run(self):
        self.job()
        self.gates(f"ONCE; echo bad > {self.t}/out", f"grep -q good {self.t}/out")
        with open(f"{self.t}/out", "w", encoding="utf-8") as f:
            f.write("good\n")
        self.assertEqual([self.task(), self.task()], ["FAIL", "FAIL"])

    def test_only_the_gates_after_the_flake_run_again(self):
        seen = f"{self.t}/seen"
        self.gates(f"echo a >> {seen}", f"echo b >> {seen}; ONCE", f"echo c >> {seen}")
        self.assertEqual(self.final(), "DONE")
        with open(seen, encoding="utf-8") as f:
            self.assertEqual(f.read().split(), ["a", "b", "c", "b", "c"])

    def test_a_rerun_on_a_changed_tracked_tree_is_not_green(self):
        self.job()
        self.gates("grep -q good f || { echo good > f; exit 1; }")
        self.assertEqual(self.task(), "FAIL")
        with unittest.mock.patch("builtins.print") as out:
            final_check.main(["--dir", self.t])
        self.assertIn("VERDICT: FAIL", out.call_args_list[-1][0][0])
        self.assertIn("files changed since the first run", out.call_args_list[-1][0][0])

    def test_a_rerun_after_the_red_run_wrote_a_new_file_is_not_green(self):
        self.job()
        self.gates("test -e golden || { echo x > golden; exit 1; }")
        self.assertEqual([self.task(), self.final()], ["FAIL", "FAIL"])

    def test_no_green_is_reused_for_a_gate_after_one_that_has_to_run(self):
        self.job()
        out = f"{self.t}/out"
        build, check = f"cp {self.t}/src {out}", f"grep -q good {out}"
        self.gates(build, check)
        with open(f"{self.t}/src", "w", encoding="utf-8") as f:
            f.write("bad\n")
        cwd = taskgates.testrun.workdir(self.t, "s", "task-1")
        for run in (self.task, self.merge):
            with self.subTest(run=run.__name__):
                gate_pass(cwd, build, check)  # green on the output of an earlier build
                gate_run(cwd, build, 1)  # a later red one: both have to run
                self.assertEqual(run(), "FAIL")

    def test_a_command_listed_twice_keeps_a_result_for_each_place(self):
        seen = f"{self.t}/seen"
        once = f"echo a >> {seen}; ONCE"
        self.gates(once, f"echo b >> {seen}", once)
        with unittest.mock.patch("builtins.print") as out:
            final_check.main(["--dir", self.t])
        self.assertIn("VERDICT: DONE", out.call_args_list[-1][0][0])
        self.assertIn("flaky, red once", out.call_args_list[-1][0][0])
        with open(seen, encoding="utf-8") as f:
            self.assertEqual(f.read().split(), ["a", "b", "a", "a", "b", "a"])

    def test_the_old_base_head_option_is_accepted_and_ignored(self):
        self.gates("true")
        self.assertEqual(self.final("--base-head", "no-such-commit"), "DONE")


class PlanCheckTest(Base):
    def test_a_bad_merge_gate_command_is_a_plan_problem_named_with_its_key(self):
        self.cfg[MERGE_GATES_KEY] = [{"name": "slow", "cmd": "bash scripts/missing-premerge.sh"}]
        self.write_cfg()
        probs = plan_check_feature._gate_command_problems(argparse.Namespace(dir=self.t))
        self.assertTrue(any("gates_merge `slow`" in p for p in probs), probs)
        self.cfg[MERGE_GATES_KEY] = [{"name": "slow", "cmd": "true"}]
        self.write_cfg()
        self.assertEqual(plan_check_feature._gate_command_problems(argparse.Namespace(dir=self.t)), [])


class ReadersTest(Base):
    def test_ci_drift_and_prepare_checks_see_the_merge_gates(self):
        from pipeline import ci_drift, prepare_checks

        os.makedirs(f"{self.m}/.github/workflows")
        with open(f"{self.m}/.github/workflows/ci.yml", "w") as f:
            f.write("jobs:\n  t:\n    steps:\n      - run: slow-suite --all\n")
        self.cfg[MERGE_GATES_KEY] = [{"name": "slow", "cmd": "slow-suite --all"}]
        self.write_cfg()
        self.assertEqual(ci_drift.drift(self.t, project(self.t)), [])  # a CI command that is a merge gate is not drift
        self.cfg[MERGE_GATES_KEY] = [{"name": "slow", "cmd": "no-such-tool-xyz --x"}]
        self.write_cfg()
        self.assertTrue(any("gate `slow`" in p and "no-such-tool-xyz" in p for p in prepare_checks.toolchain_problems(self.t)))
        self.cfg[MERGE_GATES_KEY] = [{"name": "slow", "cmd": "no-such-tool-xyz ${SRC}"}]
        self.write_cfg()
        problems = prepare_checks.toolchain_problems(self.t)
        self.assertTrue(any("`no-such-tool-xyz`" in p for p in problems))
        self.assertFalse(any("'SRC'" in p or "`SRC" in p for p in problems))  # a `${VAR}` word is no tool


if __name__ == "__main__":
    unittest.main()
