"""A fault of the plan goes to the architect once; the corrected task file is checked, then the step that found the fault runs again on the model it had.
Also the plan check of a Test line that selects no test."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from pipeline import plan_check_stage, plan_collect, plan_fix_check, plan_testrun, steps, steps_dispatch, steps_fields, steps_gate, steps_history, worktree_base
from pipeline.configuration import (
    AFFECTED_EMPTY_EXITS_KEY,
    ARCHITECT,
    BLOCKED,
    DONE,
    ESCALATE,
    EXTRA_ROUND_WHY,
    FAIL,
    MODEL_HAIKU,
    MODEL_SONNET,
    PYTEST_NO_TESTS_EXIT,
    TEST_RUN_WHY,
)
from pipeline.configuration.step_texts import PLAN_FIX_CHECK_WHY
from tests.support.task_gates import TASK, _SeqBase, dev, done, ev

GAP_LINE = "{}: PLAN GAP: test-line: `runner tests/a_test.x` runs no test, the marker option is missing (task-1.md:9)\n"
GAP = GAP_LINE.format(ESCALATE)
RUN_EMPTY = "VERDICT: FAIL\n`runner tests/a_test.x` exited 5:\nFAIL exit 5 (log: /tmp/x.log)\n"


def done_check(i):
    return ev("report", id=i, role="script", verdict=DONE, file="c.md")


class PlanGapRouteTest(_SeqBase):
    def report(self, i, verdict, text, role="dev"):
        path = Path(self.d, f"{i}.md")
        path.write_text(f"VERDICT: {verdict}\n{text}", encoding="utf-8")
        return ev("report", id=i, role=role, verdict=verdict, file=str(path))

    def architect(self, i, verdict=DONE):
        return [ev("dispatch", id=i, agent="architect", role="architect", model=None, why=None, free=True), self.report(i, verdict, "", "architect")]

    def fixed(self, i):
        """The architect round I that ends DONE, and its green check."""
        return [*self.architect(i), ev("dispatch", id=i + "c", agent="script", role="script", model=None, why=PLAN_FIX_CHECK_WHY), done_check(i + "c")]

    def review(self, i, text="wrong 1\n", model=MODEL_HAIKU):
        return [ev("dispatch", id=i, agent="reviewer", role="reviewer", model=model, why=None), self.report(i, FAIL, text, "reviewer")]

    def red_run(self, i, text=RUN_EMPTY):
        return [ev("dispatch", id=i, agent="script", role="script", model=None, why=TEST_RUN_WHY), self.report(i, FAIL, text, "script")]

    def test_an_escalate_and_a_blocked_with_a_plan_gap_go_to_the_architect(self):
        for verdict in (ESCALATE, BLOCKED):
            with self.subTest(verdict):
                r = self.nxt([dev("a1"), self.report("a1", verdict, GAP_LINE.format(verdict))])
                self.assertEqual((r["agent"], r["free"]), ("architect", True))
                self.assertIn("the marker option is missing", r["prompt"])

    def test_the_fixed_task_goes_back_to_the_dev_on_haiku(self):
        mine = [dev("a1"), self.report("a1", ESCALATE, GAP), *self.fixed("a2")]
        r = self.nxt(mine)
        self.assertEqual(self.who(r), ("dispatch", "dev", MODEL_HAIKU))
        self.assertIn("The task file is corrected since", r["prompt"])

    def test_a_second_plan_gap_goes_to_the_lead(self):
        mine = [dev("a1"), self.report("a1", ESCALATE, GAP), *self.fixed("a2"), dev("a3"), self.report("a3", ESCALATE, GAP)]
        self.assertIn("PLAN GAP again after the architect fix", self.nxt(mine)["message"])

    def test_an_architect_that_finds_no_fault_asks_the_lead(self):
        self.assertEqual(self.nxt([dev("a1"), self.report("a1", ESCALATE, GAP), *self.architect("a2", BLOCKED)])["action"], "ask_main")

    def test_a_reason_of_the_code_after_a_plan_fix_still_gets_its_one_sonnet_dev(self):
        mine = [
            dev("a1"),
            self.report("a1", ESCALATE, GAP),
            *self.fixed("a2"),
            dev("a3"),
            self.report("a3", ESCALATE, "ESCALATE: the lock is never freed\n"),
        ]
        self.assertEqual(self.who(self.nxt(mine)), ("dispatch", "dev", MODEL_SONNET))

    def test_a_retry_by_the_lead_after_a_plan_gap_stays_on_haiku(self):
        log = [dev("a1"), self.report("a1", ESCALATE, GAP), ev("retry")]
        self.a.orch_events = log
        r = steps.next_step(self.a, TASK, [], "a9") or {}
        self.assertEqual(r["model"], MODEL_HAIKU)

    def empty_run(self, *exits):
        self.cfg(testrun=True, **{AFFECTED_EMPTY_EXITS_KEY: list(exits)})
        return [dev("a1"), done("a1"), *self.red_run("t1"), dev("a2"), done("a2"), *self.red_run("t2")]

    def test_a_test_line_that_selects_nothing_twice_goes_to_the_architect(self):
        mine = self.empty_run(5)
        self.assertEqual(self.who(self.nxt(mine[:4])), ("dispatch", "dev", MODEL_HAIKU))  # the dev may have written no test yet
        self.assertEqual(self.nxt(mine)["agent"], "architect")
        after = [*mine, *self.fixed("a5")]
        r = self.nxt(after)
        self.assertEqual((r["agent"], r["why"][: len(TEST_RUN_WHY)]), ("script", TEST_RUN_WHY))  # the work is there: no dev run
        after += self.red_run("t3", "VERDICT: FAIL\n`runner x` exited 1:\n1 failed\n")
        self.assertEqual(self.who(self.nxt(after)), ("dispatch", "dev", MODEL_HAIKU))  # the reds of the wrong line do not count toward E1(a)
        after += [dev("a6"), done("a6")]
        self.assertIn(TEST_RUN_WHY, self.nxt(after)["why"])  # the work of each dev is tested, however many runs came before

    def test_the_corrected_task_file_is_checked_and_a_problem_goes_to_the_lead(self):
        mine = [dev("a1"), self.report("a1", ESCALATE, GAP), *self.architect("a2")]
        r = self.nxt(mine)
        self.assertIn("plan_fix_check.py --stage s --task task-1", r["prompt"])
        check = ev("dispatch", id="c1", agent="script", role="script", model=None, why=r["why"])
        r = self.nxt([*mine, check, self.report("c1", FAIL, "task-2: this task file changed\n", "script")])
        self.assertIn("still wrong after the architect fix", r["message"])

    def test_the_dev_after_the_fix_gets_the_open_review(self):
        mine = [dev("a1"), done("a1"), *self.review("r1"), dev("a2"), self.report("a2", ESCALATE, GAP), *self.fixed("a3")]
        r = self.nxt(mine)
        self.assertEqual(self.who(r), ("dispatch", "dev", MODEL_HAIKU))
        self.assertIn(str(Path(self.d, "r1.md")), r["prompt"])

    def test_a_gap_in_the_extra_round_keeps_the_round(self):
        two = [dev("a1"), done("a1"), *self.review("r1"), dev("a2"), done("a2"), *self.review("r2")]
        extra = self.nxt(two)
        self.assertIn(EXTRA_ROUND_WHY, extra["why"])
        disp = ev("dispatch", **{k: extra[k] for k in ("id", "agent", "role", "model", "why")})
        mine = [*two, disp, self.report(extra["id"], ESCALATE, GAP), *self.fixed("a4")]
        self.cfg(gate=True)  # the judge read the failure against the old task file: it has no say now
        r = self.nxt(mine)
        self.assertEqual(self.who(r), ("dispatch", "dev", MODEL_SONNET))
        self.assertIn(EXTRA_ROUND_WHY, r["why"])
        self.assertIn(f"reviews-all-task-1-{extra['id']}.md", r["prompt"])

    def test_a_plan_error_in_the_judging_round_still_gets_its_reviewer(self):
        mine = [dev("a1"), done("a1"), *self.review("r1"), dev("a2"), done("a2"), *self.review("r2")]
        extra = ev("dispatch", id="x1", agent="dev", role="dev", model=MODEL_SONNET, why=EXTRA_ROUND_WHY)
        mine += [extra, done("x1"), *self.review("r3", "PLAN-ERROR: the Done line names a wrong path\n")]
        self.assertEqual(self.nxt(mine)["agent"], "architect")
        mine += self.fixed("a4")
        with mock.patch.object(steps_dispatch, "tries_used_up", return_value=True):
            self.assertEqual(self.nxt(mine)["agent"], "reviewer")
            again = [*mine, *self.review("r6")]
            self.assertEqual(self.nxt(again)["action"], "ask_main")

    def test_neither_the_judge_nor_the_same_commit_stops_a_step_after_the_fix(self):
        mine = [*self.review("r1"), *self.fixed("a3")]
        self.assertTrue(steps_history.plan_fixed_since(mine, mine[1]))
        with mock.patch.object(steps_dispatch, "job_heads", return_value="h1"):
            head = {**mine[0], "head": "h1"}
            self.a.orch_events = []
            self.assertIsNotNone(steps_dispatch.no_commit_ask(self.a, TASK, [head, mine[1]]))
            self.assertIsNone(steps_dispatch.no_commit_ask(self.a, TASK, [head, *mine[1:]]))
        red = {"action": "dispatch", "agent": "dev", "model": MODEL_SONNET, "why": "E1(b)"}
        self.cfg(gate=True)
        self.a.orch_events = mine
        self.assertEqual((steps_gate.run_gate(self.a, TASK, mine[:2], "a9", red) or {})["agent"], "script")
        self.assertEqual(steps_gate.run_gate(self.a, TASK, mine, "a9", red), red)

    def test_an_auto_retry_of_the_dev_gives_no_second_architect_round(self):
        log = [dev("a1"), self.report("a1", ESCALATE, GAP), *self.fixed("a2"), dev("a3"), ev("retry", auto=True, role="dev")]
        since = [dev("a4"), self.report("a4", ESCALATE, GAP)]
        self.a.orch_events = [*log, *since]
        self.assertEqual((steps.next_step(self.a, TASK, since, "a9") or {})["action"], "ask_main")
        self.a.orch_events = [*log, ev("retry"), *since]
        self.assertEqual((steps.next_step(self.a, TASK, since, "a9") or {})["agent"], "architect")

    def test_zero_tests_of_a_path_that_matches_no_file_go_to_the_architect_at_once(self):
        self.cfg(testrun=True)
        folder = Path(self.d, ".work", "s")
        folder.mkdir(parents=True)
        Path(folder, "TASKS.md").write_text("", encoding="utf-8")
        Path(folder, "task-1.md").write_text("# task-1: t\nPredicted paths: src/a.py\nTest: runner tests/gone.py\n", encoding="utf-8")
        red = self.red_run("t1", "VERDICT: FAIL\n`runner tests/gone.py` exited 3:\nSKIPPED/EMPTY: zero tests detected\n")
        self.assertEqual(self.nxt([dev("a1"), done("a1"), *red])["agent"], "architect")

    def test_an_exit_the_project_does_not_name_is_a_red_test(self):
        self.assertEqual(self.who(self.nxt(self.empty_run())), ("dispatch", "dev", MODEL_SONNET))


class SelectsNothingTest(unittest.TestCase):
    """The plan run of a Test line (judge_empty) that ends with an exit of the project's fact `affected_test_empty_exits`, for runners of several languages."""

    def judge(self, cmd, predicted=()):
        return plan_testrun.judge_empty("task-1", cmd, PYTEST_NO_TESTS_EXIT, predicted, str(TOOLS))

    def test_a_line_that_runs_nothing_is_a_problem(self):
        for cmd in ("cs-qrun -- .venv/bin/pytest turn_warning.py", "npx vitest run web/app.test.ts", "python3 -m pytest turn_warning.py"):
            with self.subTest(cmd):
                self.assertIn("matched no test", self.judge(cmd, ["turn_warning.py"]))

    def test_a_test_file_the_task_creates_is_accepted_in_any_language(self):
        for path in ("tests/new_case.py", "web/new.test.ts", "pkg/new_test.go", "tests/new.rs"):
            with self.subTest(path):
                self.assertEqual(self.judge(f"runner {path}", [path]), "")

    def test_a_new_test_named_in_a_file_the_task_changes_is_accepted(self):
        for cmd in ("pytest turn_warning.py -k new_case", "vitest run turn_warning.py -t 'new case'", "runner turn_warning.py -run=TestNew"):
            with self.subTest(cmd):
                self.assertEqual(self.judge(cmd, ["turn_warning.py"]), "")
                self.assertIn("matched no test", self.judge(cmd, ["other.py"]))


class SelectorWordsTest(unittest.TestCase):
    """Which words of a Test line count as the tests it names (S5, S6 forms of several runners)."""

    def refused(self, cmd, *predicted):
        return bool(plan_testrun.judge_empty("task-1", cmd, PYTEST_NO_TESTS_EXIT, predicted, str(TOOLS)))

    def test_option_values_and_versions_are_no_tests(self):
        self.assertFalse(self.refused("pytest tests/new.py --timeout 1.5", "tests/new.py"))
        self.assertFalse(self.refused("npx vitest@2.1 run web/new.test.ts", "web/new.test.ts"))
        self.assertFalse(self.refused("npx vitest run --config web/vite.config.ts web/new.test.ts", "web/new.test.ts"))

    def test_a_folder_that_holds_a_predicted_path_is_accepted(self):
        for cmd, path in (
            ("go test ./pkg -run TestNew", "pkg/new_test.go"),
            ("go test ./...", "pkg/new_test.go"),
            ("npx jest web", "web/new.test.ts"),
            ("pytest tests -k new", "tests/test_a.py"),
        ):
            with self.subTest(cmd):
                self.assertFalse(self.refused(cmd, path))
                self.assertEqual(self.refused(cmd, "src/other.x"), cmd != "go test ./...")

    def test_another_missing_test_file_is_still_refused(self):
        self.assertTrue(self.refused("pytest tests/new.py tests/gone.py", "tests/new.py"))


class PlanFixCheckTest(unittest.TestCase):
    """The check step after the architect round: the other task files, the plan rules of the task, its Test line once."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        self.w = Path(self.d, ".work", "s")
        self.w.mkdir(parents=True)
        for n in (1, 2):
            Path(self.w, f"task-{n}.md").write_text(f"# task-{n}\n", encoding="utf-8")
        Path(self.w, "TASKS.md").write_text("", encoding="utf-8")
        before = steps_fields.fix_round_fields(str(self.w), [], {"role": ARCHITECT, "task": "task-1", "id": "a1"})
        row = {"ev": "dispatch", "id": "a1", "task": "task-1", "role": ARCHITECT, **before}
        Path(self.w, "orch.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")

    def check(self, rules=(), line=()):
        a = SimpleNamespace(stage="s", dir=self.d)
        with (
            mock.patch.object(plan_check_stage, "task_problems", return_value=list(rules)),
            mock.patch.object(plan_testrun, "checkout"),
            mock.patch.object(plan_testrun, "run_lines", return_value=(1, list(line))) as run,
        ):
            return *plan_fix_check.run(a, "task-1"), run

    def test_a_changed_task_file_alone_is_fine_and_its_line_runs_once(self):
        Path(self.w, "task-1.md").write_text("# task-1: corrected\n", encoding="utf-8")
        verdict, _text, run = self.check()
        self.assertEqual((verdict, run.call_args.kwargs["only"], run.call_count), (DONE, "task-1", 1))

    def test_each_problem_is_named(self):
        self.assertEqual(self.check(rules=["task-1: no Done line"])[:2], (FAIL, "task-1: no Done line"))
        self.assertEqual(self.check(line=["task-1: matched no test"])[:2], (FAIL, "task-1: matched no test"))
        Path(self.w, "task-2.md").unlink()
        self.assertIn("task-2: this task file changed", self.check()[1])

    def test_the_plan_rules_read_the_one_task(self):
        Path(self.w, "TASKS.md").write_text(
            "## Tasks\n- [ ] task-1 a - owner: haiku - review: task\n- [ ] task-2 b - owner: haiku - review: task\n\n## Graph\nGraph: depends\n",
            encoding="utf-8",
        )
        probs = plan_check_stage.task_problems(str(self.w), "task-1", self.d)
        self.assertTrue(probs)
        self.assertFalse([p for p in probs if p.startswith("task-2")])

    def log(self, *rows):
        with Path(self.w, "orch.jsonl").open("a", encoding="utf-8") as f:
            f.writelines(json.dumps(r) + "\n" for r in rows)

    def test_a_task_file_with_an_edit_of_its_own_is_skipped(self):
        Path(self.w, "task-2.md").write_text("# task-2: corrected\n", encoding="utf-8")
        self.log({"ev": "retry", "task": "task-2", "auto": True})
        self.assertEqual(self.check()[0], FAIL)  # an automatic retry edits no file
        own = {"ev": "dispatch", "id": "b1", "task": "task-2", "role": ARCHITECT}
        for row in (own, {"ev": "retry", "task": "task-2"}):
            with self.subTest(row["ev"]):
                log = Path(self.w, "orch.jsonl")
                old = log.read_text(encoding="utf-8")
                self.log(row)
                self.assertEqual(self.check()[0], DONE)
                log.write_text(old, encoding="utf-8")

    def test_a_round_of_the_other_task_that_began_earlier_and_still_ran_is_skipped(self):
        log = Path(self.w, "orch.jsonl")
        first = json.dumps({"ev": "dispatch", "id": "b1", "task": "task-2", "role": ARCHITECT}) + "\n"
        own = log.read_text(encoding="utf-8")
        Path(self.w, "task-2.md").write_text("# task-2: corrected\n", encoding="utf-8")
        report = json.dumps({"ev": "report", "id": "b1", "task": "task-2", "role": ARCHITECT, "verdict": DONE}) + "\n"
        for text, verdict in ((first + own, DONE), (first + own + report, DONE), (first + report + own, FAIL)):
            log.write_text(text, encoding="utf-8")
            self.assertEqual(self.check()[0], verdict)


class JobCheckoutTest(unittest.TestCase):
    """The plan rules read the commit of the job, and only an error that the round brought counts."""

    HEAD = "# task-1: add the thing\nPredicted paths: src/a.py\n"

    def git(self, *args, cwd=None):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=cwd or self.repo, check=True, capture_output=True)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo, self.job = Path(tmp.name, "repo"), Path(tmp.name, "job")
        Path(self.repo, "src").mkdir(parents=True)
        Path(self.repo, "src", "a.py").write_text("def old_name():\n    return 1\n", encoding="utf-8")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.git("worktree", "add", "-q", "-b", "job", str(self.job))
        Path(self.job, "src", "fresh.py").write_text("def made_by_the_job():\n    return 1\n", encoding="utf-8")
        with Path(self.job, "src", "a.py").open("a", encoding="utf-8") as f:
            f.write("\n\ndef added_by_the_job():\n    return 1\n")
        Path(self.job, "tests").mkdir()
        Path(self.job, "tests", "test_fresh.py").write_text(
            "import unittest\n\n\nclass T(unittest.TestCase):\n    def test_it(self):\n        pass\n", encoding="utf-8"
        )
        self.git("add", "-A", cwd=self.job)
        self.git("commit", "-qm", "work", cwd=self.job)
        self.w = Path(self.repo, ".work", "s")
        self.w.mkdir(parents=True)
        Path(self.w, "TASKS.md").write_text("## Tasks\n- [ ] task-1 a - owner: haiku - review: task\n\n## Graph\nGraph: depends\n", encoding="utf-8")

    def check(self, before, after, merged=False):
        Path(self.w, "task-1.md").write_text(before, encoding="utf-8")
        a = SimpleNamespace(stage="s", dir=str(self.repo), orch_events=[])
        steps_dispatch.plan_fix(a, TASK, [], "a1", {"role": "dev", "file": "r.md"}, "again", "why")
        Path(self.w, "orch.jsonl").write_text(json.dumps({"ev": "dispatch", "id": "a1", "task": "task-1", "role": ARCHITECT}) + "\n", encoding="utf-8")
        Path(self.w, "task-1.md").write_text(after, encoding="utf-8")
        with mock.patch.object(worktree_base, "live_job", return_value=None if merged else {"root": str(self.job)}):
            return plan_fix_check.run(a, "task-1")

    def run_lines(self, _w, _repo, wt, **_kw):
        """The Test line of the corrected file finds its test in the checkout, or not."""
        return (1, []) if Path(wt, "tests", "test_fresh.py").exists() else (1, ["task-1: matched no test"])

    def test_what_only_the_job_has_is_no_error(self):
        old, new = "Test: cs-qrun -- python3 -m unittest src/a.py\n", "Test: cs-qrun -- python3 -m unittest tests/test_fresh.py\n"
        before = self.HEAD + old + "Done: `old_name` returns 1\n"
        for name, after in {
            "symbol": self.HEAD + old + "Done: `added_by_the_job` (src/a.py:5) returns 1\n",
            "file": self.HEAD + old + "Done: src/fresh.py holds the function\n",
            "test": self.HEAD + new + "Done: `old_name` returns 1\n",
        }.items():
            with self.subTest(name), mock.patch.object(plan_testrun, "run_lines", side_effect=self.run_lines):
                self.assertEqual(self.check(before, after), (DONE, "the corrected task file holds"))
                _verdict, text = self.check(before, after, merged=True)  # the same file read against the main checkout
                self.assertTrue(text.replace("task-1: matched no test", "").strip(), text)

    def test_an_old_error_does_not_stop_the_task_and_a_new_one_does(self):
        line = "Test: cs-qrun -- python3 -m unittest tests/test_fresh.py\n"
        old = self.HEAD + line + "Test: if then (\nDone: it works\n"
        with mock.patch.object(plan_testrun, "run_lines", return_value=(0, [])):
            self.assertEqual(self.check(old, old + "More.\n")[0], DONE)
            verdict, text = self.check(self.HEAD + line + "Done: it works\n", old)
        self.assertEqual(verdict, FAIL)
        self.assertIn("shell-syntax", text)
        self.assertEqual(list(self.w.glob("plan-fix-check-*")), [])


class CollectPrefixTest(unittest.TestCase):
    """plan_collect knows pytest behind cs-qrun and in a project's own environment: the form of the lines that selected nothing in real plans."""

    def test_each_form_is_collected(self):
        with tempfile.TemporaryDirectory() as d:
            for cmd in ("cs-qrun -- .venv/bin/pytest tests/test_a.py", "cs-qrun -- python3 -m pytest tests/test_a.py", ".venv/bin/pytest tests/test_a.py"):
                with self.subTest(cmd), mock.patch.object(plan_collect, "_collect_code", return_value=PYTEST_NO_TESTS_EXIT) as run:
                    Path(d, "task-1.md").write_text(f"# T\nPredicted paths: tests/test_a.py\nTest: {cmd}\n", encoding="utf-8")
                    self.assertIn("selects zero tests", "".join(plan_collect.collect_problems(d, "task-1", d)))
                    Path(d, "task-1.md").write_text(f"# T\nPredicted paths: tests/test_a.py\nTest: {cmd} -k new\n", encoding="utf-8")
                    self.assertEqual(plan_collect.collect_problems(d, "task-1", d), [])
                    self.assertEqual(run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
