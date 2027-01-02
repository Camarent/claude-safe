"""The dev round after a red check: what its brief holds, where the red began, and the ladder up to the stop."""

import contextlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import briefs_notes, changed_select, cli_wave_ask, gate_slots, red_brief, red_origin, red_record, steps, steps_red
from pipeline.classify import env_failure
from pipeline.configuration.event_causes import CODE_NO_TURN
from pipeline.configuration.red_brief import (
    RED_ALLOWED_NOTE,
    RED_BRIEF_HEAD,
    RED_COMPARE_LIMIT_S,
    RED_ELSEWHERE,
    RED_IN_OWN_FILE,
    RED_LINES_MAX,
    RED_NAMES_MAX,
    RED_NO_CHECKOUT,
    RED_NOT_COMPARED,
    RED_ON_STAGE,
    RED_OWN_NOTE,
    RED_SEVERAL_REPOS,
    RED_UNKNOWN,
)
from pipeline.plan_testrun import CheckoutError
from pipeline.secret_mask import REMOVED
from tests.support.vibe_home import without_sign_in

TASK = {"id": "task-1"}
TEST_RED = 'VERDICT: FAIL\n`run-tests a` exited 1:\nok 1 - fine\nFAIL: test_old (t.Case)\n  File "t/a.x", line 12, in test_old\nAssertionError: 2 != 1\n3 passed, 0 failed\n'
GATE_RED = "VERDICT: FAIL\n1 of 2 commands passed\ngate types: FAILED (3s) check-types src\n  src/a.x:97: error: bad type\nok (1s) lint\ngate process (x):\n  TEST_ERROR=1\n"


def ev(kind, step, role, **fields):
    return {"ev": kind, "id": step, "task": "task-1", "role": role, "agent": role, **fields}


def dev(step, model="haiku"):
    return [ev("dispatch", step, "dev", model=model), ev("report", step, "dev", verdict="DONE", file="d.md")]


class ParseTest(unittest.TestCase):
    def test_a_red_test_line_gives_the_test_and_the_lines_that_decide(self):
        (red,) = red_brief.parse(TEST_RED)
        self.assertEqual((red.cmd, red.names), ("run-tests a", ("test_old (t.Case)",)))
        self.assertIn("AssertionError: 2 != 1", red.lines)
        self.assertIn('File "t/a.x", line 12, in test_old', red.lines)
        self.assertNotIn("3 passed, 0 failed", red.lines)

    def test_a_red_gate_ends_at_the_next_command(self):
        (red,) = red_brief.parse(GATE_RED)
        self.assertEqual((red.cmd, red.names, red.lines), ("check-types src", (), ("src/a.x:97: error: bad type",)))

    def test_names_of_several_runners(self):
        for line, name in (
            ("FAILED t/a.py::test_x - AssertionError", "t/a.py::test_x"),
            ("--- FAIL: TestX (0.00s)", "TestX"),
            ("test m::x ... FAILED", "m::x"),
            ("not ok 3 - adds", "adds"),
            ("  \u2715 adds two (5 ms)", "adds two"),
        ):
            self.assertEqual(red_brief.failing_names(line), (name,), line)

    def test_a_report_cut_in_a_long_command_or_past_it_still_names_the_test(self):
        for cut in ("t/y.py t/z.py` exited 1:\n", ""):
            (red,) = red_brief.parse("VERDICT: FAIL\n...\n" + cut + "FAIL: test_old (t.Case)\nAssertionError: 2 != 1\n")
            self.assertEqual(red.names, ("test_old (t.Case)",), cut)

    def test_a_line_that_counts_no_failure_decides_nothing(self):
        output = "error: bad type\nnode: 2 pass, 0 fail, 0 todo\nWARNING no failed test on file a.x:70\n"
        self.assertEqual(red_brief.decisive_lines(output), ("error: bad type",))

    def test_a_report_with_no_red_command_has_none(self):
        self.assertEqual(red_brief.parse("VERDICT: FAIL\nsecret or path gate: findings in the task diff\n"), [])


class CutOutputTest(unittest.TestCase):
    def test_a_long_red_output_keeps_the_failing_test(self):
        out = "FAIL: test_old (t.Case)\nAssertionError: 2 != 1\n" + "".join(f"noise {i}\n" for i in range(500))
        done = subprocess.CompletedProcess("t", 1, out, "")
        verdict, note = changed_select.red_verdict("/nowhere", "t", done)
        self.assertEqual(verdict, "FAIL")
        self.assertIn("test_old (t.Case)", note)
        self.assertNotIn("noise 0\n", note)


class OriginTest(unittest.TestCase):
    """origin_of() with a fake checkout and runner: each ref has one fixed result."""

    parts: tuple[tuple[str, str, str], ...] = (("", "/repo", "/wt"),)
    checkout_error = ""

    def setUp(self):
        without_sign_in(self)

    def origin(self, report, changed="", **results):
        seen = []

        @contextlib.contextmanager
        def tree(_stage_dir, _workspace, ref, _repo, _within):
            seen.append(ref)
            if self.checkout_error:
                raise CheckoutError(self.checkout_error)
            yield ref

        tools = red_origin.Tools(run=lambda wt, _cmd, _env, _left: results[wt], tree=tree, clock=lambda: 0.0)
        with (
            mock.patch.object(red_origin.worktree_base, "live_job", return_value={"base": "stage"}),
            mock.patch.object(red_origin.worktree_marks, "task_parts", return_value=({}, "job", list(self.parts))),
            mock.patch.object(red_origin.worktree_base, "base_branch", return_value="stage"),
            mock.patch.object(red_origin.worktree_base, "git", return_value=changed),
            mock.patch.object(red_origin, "project", return_value={}),
        ):
            self.record = red_origin.origin_of(("/w", "s", "task-1"), report, gate_slots.Slots(0), tools)
        return list(self.record.lines), seen

    def test_the_same_test_red_on_the_stage_branch_was_red_before(self):
        lines, seen = self.origin(TEST_RED, stage=(1, TEST_RED))
        self.assertEqual((lines, seen), ([RED_ON_STAGE + "test_old (t.Case)"], ["stage"]))
        self.assertIn('File "t/a.x", line 12, in test_old', self.record.reproduced)

    def test_green_on_the_stage_branch_is_the_change_or_the_worktree(self):
        lines, seen = self.origin(TEST_RED, stage=(0, ""))
        self.assertEqual((lines, seen), ([RED_ELSEWHERE + "test_old (t.Case)"], ["stage"]))
        self.assertEqual(self.record.reproduced, ())

    def test_a_red_in_a_file_of_the_task_runs_nothing(self):
        for changed in ("a/t.x", "b/c.x\na/t.x"):
            self.assertEqual(self.origin(TEST_RED, changed), ([RED_IN_OWN_FILE + "test_old (t.Case)"], []), changed)
        self.assertEqual(self.origin(GATE_RED, "src/a.x"), ([RED_IN_OWN_FILE + "src/a.x:97: error: bad type"], []))

    def test_a_file_with_a_longer_name_is_not_the_file_of_the_task(self):
        for report, changed in ((TEST_RED, "a/not_t.x"), (TEST_RED.replace("(t.Case)", "(not_t.Case)").replace("t/a.x", "b.x"), "a/t.x")):
            self.assertEqual(self.origin(report, changed, stage=(0, ""))[1], ["stage"], changed)

    def test_a_stage_branch_that_cannot_run_the_test_says_nothing(self):
        lines, _ = self.origin(TEST_RED, stage=(1, "no such file: t/a.x"))
        self.assertEqual(lines, [RED_UNKNOWN + "test_old (t.Case)"])

    def test_a_gate_without_test_names_is_compared_by_its_lines_without_numbers(self):
        lines, _ = self.origin(GATE_RED, stage=(1, "src/a.x:80: error: bad type"))
        self.assertEqual(lines, [RED_ON_STAGE + "src/a.x:97: error: bad type"])

    def test_a_run_that_did_not_end_is_not_known(self):
        self.assertEqual(self.origin(TEST_RED, stage=(124, ""))[0], [RED_UNKNOWN + "test_old (t.Case)"])

    def test_no_time_left_is_not_known_and_runs_nothing(self):
        ran = []
        clock = iter([0.0, 0.0, 0.0, RED_COMPARE_LIMIT_S + 1.0])
        tools = red_origin.Tools(run=lambda *a: ran.append(a), tree=lambda *_: contextlib.nullcontext("wt"), clock=lambda: next(clock))
        with mock.patch.object(red_origin, "project", return_value={}):
            out = red_origin._outputs(red_origin._Job("/w", "s", "/r", gate_slots.Slots(0)), tools, tools.clock() + RED_COMPARE_LIMIT_S, "stage", ["t"])
        self.assertEqual((ran, out["t"][0] in red_origin.CANNOT_TELL), ([], True))

    def test_a_test_the_stage_run_did_not_get_to_is_not_known(self):
        early = "FAIL: test_other (t.Case)\nAssertionError: 1 != 0\n"
        self.assertEqual(self.origin(TEST_RED, stage=(1, early))[0], [RED_UNKNOWN + "test_old (t.Case)"])
        self.assertEqual(self.record.reproduced, ())
        for passed in ("test_old (t.Case) ... ok\n", "test_old (t.Case) ... ok\r\n"):
            self.assertEqual(self.origin(TEST_RED, stage=(1, passed + early))[0], [RED_ELSEWHERE + "test_old (t.Case)"])

    def test_a_command_that_its_time_limit_ended_is_not_compared(self):
        for report, cmd in (
            ("`run-tests a` exited 124:\nFAIL: test_old (t.Case)\n", "run-tests a"),
            ("gate types: FAILED (900s) check-types src\n  timed out after 900s (log: x)\nerror: partial\n", "check-types src"),
        ):
            self.assertEqual(self.origin(report), ([RED_UNKNOWN + RED_NOT_COMPARED + cmd], []), report)

    def test_a_checkout_that_cannot_be_made_is_told_in_words_that_are_no_environment_failure(self):
        self.checkout_error = "setup `npm ci` failed: sh: npm: command not found"
        lines, _ = self.origin(TEST_RED)
        self.assertEqual(lines, [RED_UNKNOWN + RED_NO_CHECKOUT])
        self.assertFalse(env_failure("\n".join([TEST_RED, *lines])))
        self.assertIn("command not found", self.record.error)

    def test_a_secret_that_a_setup_command_printed_is_not_in_the_record(self):
        planted = "sk-" + "a1" * 12  # has the shape of a key and opens nothing
        self.checkout_error = f"setup `x` failed: {planted}"
        self.origin(TEST_RED)
        self.assertEqual(self.record.error, f"setup `x` failed: {REMOVED}")

    def test_a_job_with_several_repos_is_not_compared(self):
        self.parts = (("", "/repo", "/wt"), ("sub", "/repo/sub", "/wt/sub"))
        self.assertEqual(self.origin(TEST_RED), ([RED_UNKNOWN + RED_SEVERAL_REPOS], []))

    def test_the_files_of_the_task_are_recorded_from_the_workspace(self):
        self.parts = (("app", "/w/app", "/wt"),)
        self.origin(TEST_RED, "src/b.x", stage=(0, ""))
        self.assertEqual(self.record.changed, ("app/src/b.x",))

    def test_each_command_of_the_comparison_holds_the_slot_of_its_task(self):
        ran, held = [], []

        @contextlib.contextmanager
        def slot(n, heavy_n=None, budget=None):
            held.append((n, heavy_n, budget is not None))
            yield len(held) > 1

        tools = red_origin.Tools(run=lambda *a: ran.append(a[1]) or (0, ""), tree=lambda *_: contextlib.nullcontext("wt"), clock=lambda: 0.0)
        with mock.patch.object(red_origin, "project", return_value={}), mock.patch.object(gate_slots, "held", slot):
            out = red_origin._outputs(red_origin._Job("/w", "s", "/r", gate_slots.Slots(3, 2)), tools, 9.0, "stage", ["no slot", "slot"])
        self.assertEqual((ran, held), (["slot"], [(3, 2, True)] * 2))
        self.assertEqual(out["no slot"][0], 124)

    def test_a_long_red_is_cut_to_the_named_tests_and_lines(self):
        report = "`t` exited 1:\n" + "".join(f"FAIL: test_{i} (t.Case)\nerror number {i}\n" for i in range(40))
        lines, _ = self.origin(report, stage=(0, ""))
        self.assertEqual(lines[0].count("; "), RED_NAMES_MAX - 1)

    def test_a_green_report_gets_no_line_and_no_run(self):
        self.assertEqual(red_origin.with_origin("DONE", "x", ("/w", "s", "task-1"), gate_slots.Slots(0)), "x")


class RealCheckoutTest(unittest.TestCase):
    """The same answers from a real repo: a real throwaway checkout of the stage branch and a real command."""

    def git(self, *args):
        cmd = ["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args]
        return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout

    def setUp(self):
        without_sign_in(self)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        (self.repo / ".work" / "s").mkdir(parents=True)
        self.git("init", "-q", "-b", "stage")
        (self.repo / ".gitignore").write_text(".work/\n", encoding="utf-8")
        (self.repo / "old.txt").write_text("FAIL: test_old (t.Case)\n", encoding="utf-8")
        (self.repo / "new.txt").write_text("test_new (t.Case) ... ok\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "stage")
        self.git("checkout", "-q", "-b", "job")
        (self.repo / "new.txt").write_text("FAIL: test_new (t.Case)\n", encoding="utf-8")
        self.git("commit", "-q", "-a", "-m", "job")

    def test_each_red_gets_its_own_origin_and_no_checkout_stays(self):
        report = "VERDICT: FAIL\n`sh -c 'cat old.txt new.txt; exit 1'` exited 1:\nFAIL: test_old (t.Case)\nFAIL: test_new (t.Case)\n"
        with (
            mock.patch.object(red_origin.worktree_base, "live_job", return_value={"base": "stage"}),
            mock.patch.object(red_origin.worktree_marks, "task_parts", return_value=({}, "job", [("", str(self.repo), str(self.repo))])),
            mock.patch.object(red_origin.worktree_base, "base_branch", return_value="stage"),
        ):
            lines = red_origin.origin_of((str(self.repo), "s", "task-1"), report, gate_slots.Slots(0)).lines
        self.assertEqual(list(lines), [RED_ON_STAGE + "test_old (t.Case)", RED_ELSEWHERE + "test_new (t.Case)"])
        self.assertEqual(len(self.git("worktree", "list").splitlines()), 1)


class LadderTest(unittest.TestCase):
    def setUp(self):
        self.d = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.d, True)
        self.stage = self.d / ".work" / "s"
        self.stage.mkdir(parents=True)
        (self.d / "pipeline.local.json").write_text(json.dumps({"gate": False, "qualityrun": False}), encoding="utf-8")
        (self.stage / "task-1.md").write_text("Predicted paths: README.md\nTest: run-tests a\n", encoding="utf-8")
        self.a = SimpleNamespace(stage="s", dir=str(self.d))

    def red(self, step, text=TEST_RED, why="test run", origin=None):
        path = self.stage / f"{step}.md"
        path.write_text(text, encoding="utf-8")
        if origin:
            red_record.write(red_record.record_path(str(path)), origin)
        return [ev("dispatch", step, "script", why=why), ev("report", step, "script", verdict="FAIL", file=str(path))]

    def nxt(self, events, full=None):
        self.a.orch_events = full or events
        return steps.next_step(self.a, TASK, events, "a99")

    def test_the_rework_brief_opens_with_the_failing_test(self):
        prompt = self.nxt([*dev("a1"), *self.red("a2")])["prompt"]
        self.assertIn("test_old (t.Case)", prompt)
        self.assertLess(prompt.index(RED_BRIEF_HEAD), prompt.index("Predicted paths: README.md"))
        self.assertLess(prompt.index("AssertionError: 2 != 1"), prompt.index("Predicted paths: README.md"))

    def test_a_red_gate_that_a_rebase_dropped_is_in_the_brief_too(self):
        gate = self.red("a2", GATE_RED, "task gates")
        dropped = {"ev": "retry", "task": "task-1", "id": "a2", "from": "script", "stale_base": True}
        now = self.red("a3")
        with mock.patch("pipeline.stale_base.rerun_ids", return_value={"a2"}):
            prompt = self.nxt([*dev("a1"), *now], [*dev("a1"), *gate, dropped, *now])["prompt"]
        self.assertIn("src/a.x:97: error: bad type", prompt)
        self.assertIn("from before the job branch was rebased", prompt)

    def test_many_failing_tests_are_cut(self):
        prompt = self.nxt([*dev("a1"), *self.red("a2", "`t` exited 1:\n" + "".join(f"FAIL: test_{i} (t.Case)\n" for i in range(40)))])["prompt"]
        names = prompt.split("Failing tests: ", 1)[1].splitlines()[0]
        self.assertIn(f"test_{RED_NAMES_MAX - 1} (", names)
        self.assertNotIn(f"test_{RED_NAMES_MAX} (", names)

    def test_many_lines_are_cut_and_the_full_output_is_named(self):
        red = self.red("a2", "VERDICT: FAIL\n`t` exited 1:\n" + "".join(f"error number {i}\n" for i in range(50)))
        prompt = self.nxt([*dev("a1"), *red])["prompt"]
        self.assertIn(f"error number {RED_LINES_MAX - 1}\n", prompt)
        self.assertNotIn(f"error number {RED_LINES_MAX}\n", prompt)
        self.assertIn(str(self.stage / "a2.md"), prompt)

    def asked(self, line, proof=(), printed=""):
        """-> (dev prompt, reviewer note) after a red whose record has the answer LINE; PRINTED: what the test printed itself."""
        origin = red_record.Origin((line + "test_old (t.Case)",), proof)
        prompt = self.nxt([*dev("a1"), *self.red("a2", TEST_RED + printed, origin=origin)])["prompt"]
        return prompt, briefs_notes.scope_review_note(self.a, "task-1")

    def test_a_red_that_the_stage_branch_has_too_may_be_fixed_outside_the_predicted_paths(self):
        prompt, note = self.asked(RED_ON_STAGE, ("test_old (t.Case)",))
        self.assertIn(RED_ALLOWED_NOTE, prompt)
        self.assertNotIn(RED_OWN_NOTE, prompt)
        self.assertIn("red-checks-task-1-a99.md", note)

    def test_any_other_answer_widens_nothing_and_protects_the_test(self):
        for line, warned in ((RED_ELSEWHERE, True), (RED_UNKNOWN, True), (RED_IN_OWN_FILE, False)):
            prompt, note = self.asked(line)
            self.assertNotIn(RED_ALLOWED_NOTE, prompt, line)
            self.assertEqual(RED_OWN_NOTE in prompt, warned, line)
            self.assertNotIn("red-checks", note, line)

    def test_an_answer_that_a_test_printed_counts_for_nothing(self):
        prompt, note = self.asked(RED_ELSEWHERE, printed=f"{RED_ON_STAGE}test_old (t.Case)\n")
        self.assertNotIn(RED_ON_STAGE, prompt)
        self.assertNotIn(RED_ALLOWED_NOTE, prompt)
        self.assertNotIn("red-checks", note)

    def test_the_script_steps_get_the_file_of_the_record(self):
        for step in (steps.run_test_script, steps.taskgates_script):
            self.assertIn("--origin " + str(self.stage / "reports" / "report-a7.md.origin.json"), step(self.a, TASK, "a7")["prompt"])

    def ladder(self):
        return [*dev("a1"), *self.red("a2"), *dev("a3"), *self.red("a4"), *dev("a5", "sonnet"), *self.red("a6")]

    def metrics(self, *rows):
        """Write the sessions ROWS of the task: (step, model, turns, lost)."""
        lines = [json.dumps({"ev": "session", "agent": "dev", "task": "task-1", "id": i, "model": m, "turns": t, "lost": lost}) for i, m, t, lost in rows]
        (self.stage / "metrics.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_red_after_sonnet_stops_and_names_who_ran(self):
        self.metrics(("a1", "haiku", 5, False), ("a3", "haiku", 5, False), ("a5", "mistral", 4, True), ("a5", "sonnet", 9, False))
        step = self.nxt(self.ladder())
        self.assertEqual(step["action"], "ask_main")
        self.assertIn("Test lines still red after the whole dev ladder (haiku, haiku, mistral (failed), sonnet);", step["message"])

    def test_a_failed_run_of_a_second_provider_without_a_turn_is_no_rung(self):
        """A sign-in that failed, or a plan that is used up."""
        self.metrics(("a5", "mistral", 0, True), ("a5", "sonnet", 9, False))
        self.assertEqual(steps_red.rungs_ran(str(self.stage), "task-1", dev("a5", "sonnet")), [("a5", "sonnet", False)])

    def test_the_block_holds_what_failed_where_it_began_and_what_each_run_reported(self):
        self.metrics(("a1", "haiku", 5, False), ("a5", "sonnet", 9, False))
        reds = [*dev("a1"), *self.red("a2"), *dev("a5", "sonnet"), *self.red("a6", origin=red_record.Origin((RED_ELSEWHERE + "test_old (t.Case)",)))]
        text = cli_wave_ask.ask_text(self.a, self.nxt(reds)["message"], {"task-1"})
        for part in ("test_old (t.Case)", "AssertionError: 2 != 1", "Command: run-tests a", RED_ELSEWHERE, "- a1 haiku: d.md", "- a5 sonnet: d.md", "a2.md"):
            self.assertIn(part, text)
        self.assertEqual([ask[0] for ask in cli_wave_ask.open_asks(text, {"task-1"})], ["task-1"], "its lines are no asks of their own")

    def test_the_block_holds_the_text_of_a_report_with_no_red_command(self):
        reds = [*dev("a1"), *self.red("a2"), *dev("a5", "sonnet"), *self.red("a6", "VERDICT: FAIL\nsecret or path gate: findings in the task diff\n")]
        self.assertIn("secret or path gate: findings", cli_wave_ask.ask_text(self.a, self.nxt(reds)["message"], {"task-1"}))

    def test_a_sonnet_run_that_took_no_turn_is_given_again(self):
        """Its dispatch is dropped from the events of the task (the retry marker), so the last one is the red before it."""
        red = [*dev("a1"), *self.red("a2"), *dev("a3"), *self.red("a4")]
        empty = [ev("dispatch", "a5", "dev", model="sonnet"), ev("retry", "a5", "dev", reason_code=CODE_NO_TURN, **{"from": "script"})]
        step = self.nxt(red, [*red, *empty])
        self.assertEqual((step["action"], step["model"]), ("dispatch", "sonnet"))

    def test_the_rungs_are_those_since_the_last_reset(self):
        self.metrics(("a1", "haiku", 5, False), ("a5", "sonnet", 0, False), ("a7", "sonnet", 3, False))
        empty = [{**e, "reason_code": CODE_NO_TURN} if e["ev"] == "report" else e for e in dev("a5", "sonnet")]
        events = [*dev("a1"), ev("retry", "a1", "dev", manual=True), *empty, *dev("a7", "sonnet")]
        self.assertEqual(steps_red.rungs_ran(str(self.stage), "task-1", events), [("a7", "sonnet", False)])
        self.assertEqual(steps_red.rungs_ran(str(self.stage), "task-2", events), [])

    def test_a_gate_red_that_an_earlier_dev_had_to_fix_is_not_shown_as_red_now(self):
        prompt = self.nxt([*dev("a1"), *self.red("a2", GATE_RED, "task gates"), *dev("a3"), *self.red("a4")])["prompt"]
        self.assertNotIn("error: bad type", prompt)
        self.assertIn(str(self.stage / "a2.md"), prompt)

    def test_red_gates_after_sonnet_stop_too(self):
        reds = [e for i in range(2) for e in [*dev(f"g{i}"), *self.red(f"h{i}", GATE_RED, "task gates")]]
        step = self.nxt([*reds, *dev("a5", "sonnet"), *self.red("a6", GATE_RED, "task gates")])
        self.assertEqual(step["action"], "ask_main")
        self.assertIn("task gates still red after the whole dev ladder (haiku, haiku, sonnet);", step["message"])


if __name__ == "__main__":
    unittest.main()
