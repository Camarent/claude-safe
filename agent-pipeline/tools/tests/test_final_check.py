"""Synthetic tests for the scripted final verification. Contract only: what runs, what the verdict is, script vs tester choice."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import final_check as fc
from pipeline import briefs, gate_mode
from tests.support.orch_harness import OrchHarness
from tests.support.tmpdirs import tracked_mkdtemp


class FinalCheckTest(unittest.TestCase):
    def test_commands_from_gates_and_each(self):
        d = tracked_mkdtemp()
        for c in ("a", "b"):
            os.makedirs(f"{d}/courses/{c}")
            open(f"{d}/courses/{c}/course.json", "w").close()
        cfg = {
            "gates": [{"name": "build", "cmd": "make build"}, {"name": "test", "cmd": "make test"}],
            "each": [{"glob": "courses/*/course.json", "cmd": "tool check {dir}"}],
        }
        self.assertEqual(fc.commands(cfg, d), ["make build", "make test", "tool check courses/a", "tool check courses/b"])
        self.assertEqual(fc.commands({}, d), [])

    def test_each_dir_with_space_is_one_shell_word(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        os.makedirs(f"{d}/courses/a b")
        open(f"{d}/courses/a b/course.json", "w").close()
        cfg = {"each": [{"glob": "courses/*/course.json", "cmd": "test -f {dir}/course.json"}]}
        cmds = fc.commands(cfg, d)
        self.assertEqual(cmds, ["test -f 'courses/a b'/course.json"])
        res = fc.run_all(cmds, d, dict(os.environ))
        self.assertEqual(res[0][1], 0, res[0][3])

    def test_timeout_and_oserror_become_failed_results(self):
        def boom(args, **kw):
            if "slow" in args[-1]:
                raise subprocess.TimeoutExpired(args, 1)
            raise OSError("no such file")

        res = fc.run_all(["slow", "fast"], tempfile.gettempdir(), dict(os.environ), runner=boom)
        self.assertEqual([r[1] for r in res], [124, 127])
        self.assertIn("timed out", res[0][3])
        self.assertIn("cannot run", res[1][3])
        self.assertTrue(fc.report(res).startswith("VERDICT: FAIL"))

    def test_leading_qrun_prefix_is_stripped_before_the_run(self):
        seen = []

        def record(args, **kw):
            seen.append(args[-1])
            return subprocess.CompletedProcess(args, 0, "", "")

        cmds = ["cs-qrun -- make test", "make build", "echo cs-qrun -- x"]
        res = fc.run_all(cmds, tempfile.gettempdir(), dict(os.environ), runner=record)
        self.assertEqual(seen, ["make test", "make build", "echo cs-qrun -- x"])
        self.assertEqual([r[0] for r in res], cmds)  # the report keeps the configured command text

    def test_run_all_runs_everything_and_report_puts_failures_first(self):
        d = tracked_mkdtemp()
        res = fc.run_all(["exit 0", "echo bad; exit 3", "exit 0"], d, dict(os.environ))
        self.assertEqual([r[1] for r in res], [0, 3, 0])  # a failure does not stop the rest
        rep = fc.report(res)
        self.assertTrue(rep.startswith("VERDICT: FAIL"))
        self.assertLess(rep.index("FAIL ("), rep.index("ok ("))
        self.assertTrue(fc.report([("x", 0, 0, "")]).startswith("VERDICT: DONE"))

    def test_gate_cmd_record_has_mode_concurrent_and_skipped(self):
        d = tracked_mkdtemp()
        path = f"{d}/metrics.jsonl"
        cmd = "scripts/dev.sh check"
        res = [(cmd, 0, 1, "")]
        fc.log_gate_cmds(path, "merge", res, {cmd: "check"})
        fc.log_gate_cmds(path, "merge", [("scripts/dev.sh test --fast", 0, 0, "")], {}, skipped=True)
        recs = [json.loads(x) for x in open(path, encoding="utf-8")]
        self.assertEqual([r["mode"] for r in recs], [gate_mode.mode_of(cmd), gate_mode.mode_of("scripts/dev.sh test --fast")])
        self.assertEqual([r["concurrent"] for r in recs], [1, 1])  # never ran here: default 1
        self.assertEqual([r["skipped"] for r in recs], [False, True])
        self.assertEqual([r["gate"] for r in recs], ["check", "scripts/dev.sh test --fast"])

    def test_final_run_with_stage_logs_full_kind_and_warns_over_full_limit(self):
        d = tracked_mkdtemp()
        with open(f"{d}/pipeline.json", "w", encoding="utf-8") as f:
            json.dump({"gates": [{"name": "exit", "cmd": "exit 0"}], "gate_time_warn_s": {"unit": 120, "merge": 300, "full": 1}}, f)
        out, err = io.StringIO(), io.StringIO()
        with (
            unittest.mock.patch.object(fc, "run_all", return_value=[("exit 0", 0, 5, "")]) as ra,
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(err),
        ):
            self.assertEqual(fc.main(["--dir", d, "--stage", "s"]), 0)
        self.assertEqual(ra.call_args.args[2][fc.ENV_GATE_KIND], fc.GATE_KIND_FULL)
        with open(os.path.join(d, fc.WORK_DIR, "s", fc.METRICS_LOG), encoding="utf-8") as f:
            recs = [json.loads(x) for x in f]
        self.assertEqual([(r["kind"], r["level"], r["rc"]) for r in recs], [("full", "full", 0)])
        self.assertIn("gate time: full gate run 5s over the 1s limit", err.getvalue())
        self.assertTrue(out.getvalue().startswith("VERDICT: DONE"))  # the report and the exit code do not change

    def test_final_run_without_stage_writes_no_metrics(self):
        d = tracked_mkdtemp()
        with open(f"{d}/pipeline.json", "w", encoding="utf-8") as f:
            json.dump({"gates": [{"name": "exit", "cmd": "exit 0"}]}, f)
        os.makedirs(os.path.join(d, fc.WORK_DIR))  # pre-created, so a write under a wrong stage path would show
        with (
            unittest.mock.patch.object(fc, "run_all", return_value=[("exit 0", 0, 5, "")]) as ra,
            contextlib.redirect_stdout(io.StringIO()),
            unittest.mock.patch.dict(os.environ),
        ):
            os.environ.pop(fc.ENV_GATE_KIND, None)
            self.assertEqual(fc.main(["--dir", d]), 0)
        self.assertNotIn(fc.ENV_GATE_KIND, ra.call_args.args[2])
        self.assertEqual(os.listdir(os.path.join(d, fc.WORK_DIR)), [])


class GrowthGateTest(unittest.TestCase):
    def _main(self, gates, results, growth=None, stage=""):
        d = tracked_mkdtemp()
        cfg = {"gates": [{"name": n, "cmd": c} for n, c in gates]}
        if growth is not None:
            cfg["gate_time_growth"] = growth
        with open(f"{d}/pipeline.json", "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        out = io.StringIO()
        with (
            unittest.mock.patch.object(fc, "run_all", return_value=results),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(fc.main(["--dir", d, *(["--stage", stage] if stage else [])]), 0)
        return out.getvalue(), d

    def test_red_gate_plus_slow_gate_adds_no_growth_failure(self):
        out, _d = self._main(
            [("a", "exit 3"), ("b", "exit 0")],
            [("exit 3", 3, 5, "boom"), ("exit 0", 0, 900, "")],
            growth={"baseline_s": {"b": 100}, "max_pct": 25},
        )
        self.assertTrue(out.startswith("VERDICT: FAIL"))
        self.assertIn("gate a: FAILED (5s) exit 3", out)
        self.assertNotIn("gate time", out)  # b is 900s over its 100s baseline, but the run is red: no growth check

    def test_over_baseline_gate_turns_red_with_growth_line_and_red_metric(self):
        out, d = self._main(
            [("full", "exit 0")],
            [("exit 0", 0, 200, "")],
            growth={"baseline_s": {"full": 100}, "max_pct": 25},
            stage="s",
        )
        self.assertTrue(out.startswith("VERDICT: FAIL"))
        self.assertIn("gate full: FAILED (200s) exit 0", out)
        self.assertIn("gate time full: 200s, baseline 100s, +100% (max +25%)", out)
        with open(os.path.join(d, fc.WORK_DIR, "s", fc.METRICS_LOG), encoding="utf-8") as f:
            recs = [json.loads(x) for x in f]
        self.assertEqual([(r["gate"], r["rc"]) for r in recs], [("full", 1)])

    def test_within_baseline_gate_stays_green_and_line_follows_report(self):
        out, _d = self._main(
            [("full", "exit 0")],
            [("exit 0", 0, 110, "")],
            growth={"baseline_s": {"full": 100}, "max_pct": 25},
        )
        self.assertTrue(out.startswith("VERDICT: DONE"))
        line = "gate time full: 110s, baseline 100s, +10% (max +25%)"
        self.assertGreater(out.index(line), out.index("commands passed"))

    def test_empty_baseline_keeps_report_as_before(self):
        out, _d = self._main([("full", "exit 0")], [("exit 0", 0, 200, "")], growth={"baseline_s": {}})
        self.assertEqual(out, "VERDICT: DONE\n1 of 1 commands passed\nok (200s) exit 0\n")

    def _blocked(self, growth, stage=""):
        """-> (stdout, run_all mock) of main with a raw `gate_time_growth` value (may be null or a list): the run must never start."""
        d = tracked_mkdtemp()
        cfg = {"gates": [{"name": "full", "cmd": "exit 0"}], "gate_time_growth": growth}
        with open(f"{d}/pipeline.json", "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        out = io.StringIO()
        run = unittest.mock.Mock(return_value=[("exit 0", 0, 200, "")])
        with (
            unittest.mock.patch.object(fc, "run_all", run),
            contextlib.redirect_stdout(out),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(fc.main(["--dir", d, *(["--stage", stage] if stage else [])]), 0)
        return out.getvalue(), run, d

    def test_null_growth_is_blocked_not_a_traceback(self):
        out, run, _d = self._blocked(None)
        self.assertTrue(out.startswith("VERDICT: BLOCKED\n"))
        self.assertIn("`gate_time_growth` must be an object", out)
        run.assert_not_called()

    def test_list_growth_is_blocked(self):
        out, run, _d = self._blocked([{"baseline_s": {"full": 100}}])
        self.assertTrue(out.startswith("VERDICT: BLOCKED\n"))
        self.assertIn("`gate_time_growth` must be an object", out)
        run.assert_not_called()

    def test_list_baseline_is_blocked(self):
        out, run, _d = self._blocked({"baseline_s": ["full"]})
        self.assertTrue(out.startswith("VERDICT: BLOCKED\n"))
        self.assertIn("`gate_time_growth.baseline_s` must be an object", out)
        run.assert_not_called()

    def test_string_max_pct_is_blocked(self):
        out, run, _d = self._blocked({"baseline_s": {"full": 100}, "max_pct": "25"})
        self.assertTrue(out.startswith("VERDICT: BLOCKED\n"))
        self.assertIn("`gate_time_growth.max_pct` must be a number", out)
        run.assert_not_called()

    def test_zero_baseline_is_blocked_and_run_all_never_called(self):
        out, run, _d = self._blocked({"baseline_s": {"full": 0}})
        self.assertTrue(out.startswith("VERDICT: BLOCKED\n"))
        self.assertIn("`gate_time_growth.baseline_s.full` must be a positive number", out)
        run.assert_not_called()

    def test_string_baseline_is_blocked_and_run_all_never_called(self):
        out, run, _d = self._blocked({"baseline_s": {"full": "300"}})
        self.assertTrue(out.startswith("VERDICT: BLOCKED\n"))
        self.assertIn("`gate_time_growth.baseline_s.full` must be a positive number", out)
        run.assert_not_called()

    def test_bool_baseline_is_blocked_and_run_all_never_called(self):
        out, run, _d = self._blocked({"baseline_s": {"full": True}})
        self.assertTrue(out.startswith("VERDICT: BLOCKED\n"))
        run.assert_not_called()

    def test_string_max_pct_value_is_blocked_and_run_all_never_called(self):
        out, run, _d = self._blocked({"baseline_s": {"full": 100}, "max_pct": "x"})
        self.assertTrue(out.startswith("VERDICT: BLOCKED\n"))
        self.assertIn("`gate_time_growth.max_pct` must be a number", out)
        run.assert_not_called()

    def test_valid_setting_reaches_growth_check_unchanged(self):
        out, _d = self._main(
            [("full", "exit 0")],
            [("exit 0", 0, 110, "")],
            growth={"baseline_s": {"full": 100.5}, "max_pct": 25},
        )
        self.assertTrue(out.startswith("VERDICT: DONE"))
        self.assertIn("gate time full: 110s, baseline 100.5s, +9% (max +25%)", out)

    def test_unknown_baseline_name_is_blocked_and_run_all_never_called(self):
        out, run, _d = self._blocked({"baseline_s": {"fulll": 100}})
        self.assertTrue(out.startswith("VERDICT: BLOCKED\n"))
        self.assertIn("names no gate: fulll", out)
        run.assert_not_called()

    def test_blocked_run_writes_no_growth_line_or_gate_metric(self):
        out, run, d = self._blocked({"baseline_s": {"nope": 100}}, stage="s")
        self.assertNotIn("gate time", out)
        self.assertFalse(os.path.exists(os.path.join(d, fc.WORK_DIR, "s", fc.METRICS_LOG)))
        run.assert_not_called()


class FinalStepChoice(OrchHarness):
    def run_to_final(self):
        self.answer(self.next(), "VERDICT: DONE")  # dev
        self.answer(self.next(), "VERDICT: DONE")  # scope list (script, its verdict is always DONE)
        self.answer(self.next(), "VERDICT: PASS")  # reviewer
        for _ in range(4):
            d = self.next()
            if d["agent"] == "tester" or "final_check.py" in d["prompt"]:
                return d
            self.answer(d, "VERDICT: DONE")
        return None

    def setUp(self):
        super().setUp()
        with open(f"{self.d}/.work/s/TASKS.md", "w") as f:
            f.write(
                "| task | what | owner | price | review |\n|---|---|---|---|---|\n| task-1 | a | dev | 1 | wave 1, haiku |\n\n## Graph\nwave 1: task-1\nflags: no-docs no-audit no-retro\n"
            )

    def test_script_when_gates_are_set_tester_otherwise(self):
        self.config(gates=[{"name": "t", "cmd": "make test"}])
        d = self.run_to_final()
        self.assertIsNotNone(d)
        self.assertEqual(d["agent"], "script")
        self.assertIn("final_check.py", d["prompt"])
        self.setUp()
        self.config()
        self.assertEqual(self.run_to_final()["agent"], "tester")


class FinalFixRoute(OrchHarness):
    """A red final check gets ONE fix round (architect -> normal tasks -> re-run), then the lead. Contract only."""

    def setUp(self):
        super().setUp()
        with open(f"{self.d}/.work/s/TASKS.md", "w") as f:
            f.write(
                "| task | what | owner | price | review |\n|---|---|---|---|---|\n| task-1 | a | dev | 1 | wave 1, haiku |\n\n## Graph\nwave 1: task-1\nflags: ui no-docs no-audit no-retro\n"
            )
        self.config(gates=[{"name": "t", "cmd": "make test"}])

    def until(self, pred, verdicts=None):
        for _ in range(12):
            d = self.next()
            if pred(d):
                return d
            self.answer(d, "VERDICT: " + (verdicts or {}).get(d["agent"], "PASS" if d["agent"] in ("reviewer", "tester", "web-tester") else "DONE"))
        raise AssertionError("step not reached")

    def triage(self):
        """The final-test triage step after a red suite: red on the stage head only, so the fix round follows."""
        t = self.until(lambda d: d["agent"] == "script" and "steps_finaltest.py" in d["prompt"])
        self.answer(t, "VERDICT: FAIL\nred on the stage head only")

    def fix_round(self, check, report_word):
        a = self.until(lambda d: d["agent"] == "architect")
        self.assertIn(report_word, a["prompt"])
        self.assertIn("BLOCKED", a["prompt"])
        with open(f"{self.d}/.work/s/TASKS.md", "a") as f:
            f.write("| task-2 | fix | dev | 1 | wave 2, haiku |\nwave 2: task-2\n")
        self.answer(a, "VERDICT: DONE")

    def test_red_suite_gets_one_fix_round_then_the_lead(self):
        f = self.until(lambda d: d["agent"] == "script" and "final_check.py" in d["prompt"])
        self.answer(f, "VERDICT: FAIL\nFAIL make test")
        self.triage()
        self.fix_round("final-test", "report-" + f["id"])
        f2 = self.until(lambda d: d["agent"] == "script" and "final_check.py" in d["prompt"])
        self.answer(f2, "VERDICT: FAIL\nstill red")
        self.assertEqual(self.go("next")["action"], "ask_main")  # no second fix round

    def test_fixed_suite_moves_on_and_a_red_browser_check_gets_its_own_round(self):
        # the stub web-tester reports carry no HEAD line: run as the dry walk does, no staleness check
        patcher = unittest.mock.patch.dict(os.environ, {briefs.ENV_DRY_NO_CCN: "1"})
        patcher.start()
        self.addCleanup(patcher.stop)
        f = self.until(lambda d: d["agent"] == "script" and "final_check.py" in d["prompt"])
        self.answer(f, "VERDICT: FAIL\nred")
        self.triage()
        self.fix_round("final-test", f["id"])
        f2 = self.until(lambda d: d["agent"] == "script" and "final_check.py" in d["prompt"])
        self.answer(f2, "VERDICT: DONE")
        w = self.until(lambda d: d["agent"] == "web-tester")
        self.answer(w, "VERDICT: FAIL\nbutton missing")
        a = self.until(lambda d: d["agent"] == "architect")
        self.assertIn("report-" + w["id"], a["prompt"])
        with open(f"{self.d}/.work/s/TASKS.md", "a") as t:
            t.write("| task-3 | fix2 | dev | 1 | wave 3, haiku |\nwave 3: task-3\n")
        self.answer(a, "VERDICT: DONE")
        w2 = self.until(lambda d: d["agent"] == "web-tester")
        self.answer(w2, "VERDICT: PASS")
        r = self.go("next")
        while r.get("action") == "dispatch":  # plan-vs-changes (recall) runs after the checks
            for d in r["dispatches"]:
                self.answer(d, "VERDICT: DONE")
            r = self.go("next")
        self.assertIn("master-merged", r.get("message", ""))  # every check passed: the normal hand-over to the lead

    def test_architect_blocked_means_the_lead(self):
        f = self.until(lambda d: d["agent"] == "script" and "final_check.py" in d["prompt"])
        self.answer(f, "VERDICT: FAIL\ntoolchain missing")
        self.triage()
        a = self.until(lambda d: d["agent"] == "architect")
        self.answer(a, "VERDICT: BLOCKED")
        self.assertEqual(self.go("next")["action"], "ask_main")


if __name__ == "__main__":
    unittest.main()
