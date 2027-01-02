"""The answers of the plan tool: one call names every fault with its rule and an accepted form, and what a script can work out is filled in. Each case is a class
of refusal that stored planning sessions ran into."""

import io
import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_allowed, plan_files, plan_problem, plan_refusal
from pipeline.configuration.plan_tool import KIND_RULES, REFUSAL_RULES, RULES_HEAD
from pipeline.plan_phases import PlanError
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp


class PlanToolCase(unittest.TestCase):
    """A repo with two files of one name, a data file and the test that pins it, and an empty stage."""

    FILES = {
        "a/store.py": "A = 1\n",
        "b/store.py": "B = 1\n",
        "conf/limits.json": "{}\n",
        "tests/test_limits.py": "open('limits.json')\n",
        "src/x.py": "X = 1\n",
    }

    def setUp(self):
        isolate_cwd(self)
        self.d = tracked_mkdtemp()
        for name, text in self.FILES.items():
            path = Path(self.d, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        for args in (["init", "-q"], ["add", "-A"]):
            subprocess.run(["git", "-C", self.d, *args], check=True)
        self.p("stage-init", "--stage", "s", "--goal", "g")
        self.stage = Path(self.d, ".work", "s")

    def p(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            try:
                rc = cli_plan.main([*argv, "--dir", self.d])
            except SystemExit as e:
                rc = int(e.code or 0)
        return rc, out.getvalue(), err.getvalue()

    def task(self, *more, done="ok", test="pytest tests/test_x.py", paths="src/x.py"):
        return self.p("task", "--stage", "s", "--title", "T", "--paths", paths, "--test", test, "--done", done, *more)

    def batch(self, *entries):
        path = Path(self.d, "tasks.json")
        path.write_text(json.dumps(entries), encoding="utf-8")
        return self.p("batch", "--stage", "s", "--file", str(path))

    def entry(self, n, **more):
        return {"title": f"T{n}", "paths": f"src/n{n}.py", "test": "pytest tests/test_x.py", "done": "ok", **more}

    def text(self, n):
        return (self.stage / f"task-{n}.md").read_text(encoding="utf-8")

    def depends(self):
        return {e["id"]: e["depends"] for e in plan_files.read_entries(str(self.stage))}


class AllFaultsAtOnce(PlanToolCase):
    def test_a_task_names_every_fault_and_writes_nothing(self):
        rc, _, err = self.task("--depends", "4,ops-2", "--covers", "nonsense", "--mode", "x", done="store.py and limits.json")
        self.assertEqual(rc, 2)
        for part in ("depends on unknown task-4, ops-2", "store.py names 2 tracked files (a/store.py, b/store.py)", "covers 'nonsense'", "mode 'x'"):
            self.assertIn(part, err)
        self.assertEqual(err.count("Rule: "), 2)  # the two faults that have a rule, each rule once
        self.assertEqual(self.depends(), {})

    def test_a_batch_names_the_faults_of_all_its_entries(self):
        bad = ({"titel": "x", "paths": "p", "done": "d", "type": "docs"}, self.entry(2), {**self.entry(3), "zzz": 1})
        rc, _, err = self.batch(*bad)
        self.assertEqual(rc, 2)
        for part in (
            "task #1 has invalid arguments: unknown titel",
            "task #1 has invalid arguments: missing title, test",
            "task #1 has invalid arguments: type 'docs'",
        ):
            self.assertIn(part, err)
        self.assertIn("task #3 has invalid arguments: unknown zzz", err)
        self.assertEqual(err.count("Rule: "), 1)
        rc, _, err = self.batch(self.entry(1, depends="7"), self.entry(2, done="see store.py", depends="1"), self.entry(3))
        self.assertEqual(rc, 2)
        self.assertIn("task #1 failed, none added: depends on unknown task-7", err)
        self.assertIn("task #2 failed, none added: store.py names 2 tracked files", err)
        self.assertNotIn("task #2 failed, none added: depends on unknown task-1", err)  # a fault of task #1, not of #2
        self.assertEqual(self.depends(), {})

    def test_an_edit_names_every_unknown_field_and_dependency(self):
        self.task()
        rc, _, err = self.p("edit-task", "--stage", "s", "--id", "1", "--field", "foo", "--value", "1", "--field", "bar", "--value", "2")
        self.assertEqual(rc, 2)
        self.assertIn("unknown field foo, bar: use title, paths", err)
        rc, _, err = self.p("edit-task", "--stage", "s", "--id", "1", "--depends", "8,9")
        self.assertEqual(rc, 2)
        self.assertIn("task-8", err)
        self.assertIn("task-9", err)

    def test_a_missing_stage_names_the_command(self):
        rc, _, err = self.p("task", "--stage", "other", "--title", "T", "--paths", "a", "--test", "t", "--done", "d")
        self.assertEqual(rc, 2)
        self.assertIn("cs-plan stage-init --stage NAME", err)

    def test_a_value_the_shell_split_is_told_how_to_pass_it(self):
        rc, _, err = self.task("stray", "words")
        self.assertEqual(rc, 2)
        self.assertIn(REFUSAL_RULES["arguments"], err)

    def test_all_of_runs_every_step_and_prints_a_rule_once(self):
        def bad(text):
            raise PlanError(text)

        with self.assertRaises(PlanError) as got:
            plan_refusal.all_of(lambda: bad("a. Rule: r"), lambda: 1, lambda: bad("b. Rule: r"), lambda: bad("c"))
        self.assertEqual(str(got.exception), "a. Rule: r\nb\nc")
        self.assertEqual(plan_refusal.all_of(lambda: 1, lambda: 2), [1, 2])


class FilledByTheTool(PlanToolCase):
    def test_entries_may_name_later_ones_and_get_their_numbers(self):
        rc, out, err = self.batch(self.entry(1, depends="3"), self.entry(2), self.entry(3, depends=["task-2"]))
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.depends(), {"task-1": ["task-3"], "task-2": [], "task-3": ["task-2"]})
        for line in ("added as task-1", "added as task-3", "OK 3 tasks", "check of the stage:"):
            self.assertIn(line, out)

    def test_a_batch_sent_again_replaces_its_tasks(self):
        entries = [self.entry(1, test="bash -c 'a && b'"), self.entry(2, paths="src/n1.py", test="make two"), self.entry(3, test="make three")]
        self.assertIn("send the whole batch again", self.batch(*entries)[1])
        self.assertEqual(self.depends()["task-2"], ["task-1"])
        entries = [self.entry(1, depends="2"), *(self.entry(n, test=f"make t{n}") for n in (2, 3, 4))]
        entries[1]["paths"] = "src/n1.py"
        rc, out, err = self.batch(*entries)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.depends(), {"task-1": ["task-2"], "task-2": [], "task-3": [], "task-4": []})
        self.assertIn("added as task-4\nreplaced task-1, task-2, task-3\n", out)
        self.p("stage-init", "--stage", "s", "--goal", "g")  # the rows are gone, the files stay
        self.batch(*entries)
        self.assertEqual(list(self.depends()), ["task-1", "task-2", "task-3", "task-4"])

    def test_a_started_task_is_not_replaced(self):
        self.batch(self.entry(1))
        (self.stage / "orch.jsonl").write_text('{"ev": "dispatch", "task": "task-1", "id": "a1"}\n', encoding="utf-8")
        self.batch(self.entry(1, paths="src/other.py"))
        self.assertEqual(list(self.depends()), ["task-1", "task-2"])

    def test_a_cycle_in_a_batch_is_named(self):
        rc, _, err = self.batch(self.entry(1, depends="2"), self.entry(2, depends="3"), self.entry(3, depends="2"))
        self.assertEqual(rc, 2)
        self.assertIn("cycle: task-2 waits for task-3 waits for task-2", err)
        self.assertEqual(self.depends(), {})

    def test_two_entries_with_one_id_are_refused(self):
        rc, _, err = self.batch(self.entry(1, id=4), self.entry(2, id="4"))
        self.assertEqual(rc, 2)
        self.assertIn("task #2 has the id 4 of task #1", err)

    def test_lists_and_labels_become_fields(self):
        entry = {"Title": "T", "Predicted paths": ["src/x.py", "src/y.py"], "test": ["pytest tests/a.py", "pytest tests/b.py"], "Done": ["one", "C2: two"]}
        rc, _, err = self.batch({**entry, "mode": ["a.sh 755", "b.sh 755"]})
        self.assertEqual(rc, 0, err)
        text = self.text(1)
        self.assertEqual([line.split(" -- ")[1] for line in text.splitlines() if line.startswith("Test: ")], ["pytest tests/a.py", "pytest tests/b.py"])
        self.assertIn("Done: C1: one\nC2: two\nturns <= ", text)
        self.assertIn("Predicted paths: src/x.py, src/y.py\n", text)
        self.assertIn("Mode: a.sh 755\nMode: b.sh 755\n", text)

    def test_a_second_test_option_is_a_second_line(self):
        self.assertEqual(self.task("--test", "pytest tests/b.py")[0], 0)
        self.assertEqual(self.text(1).count("\nTest: "), 2)

    def test_a_file_name_is_clear_when_its_path_stands_elsewhere_in_the_task(self):
        self.assertEqual(self.task(done="store.py holds it", paths="a/store.py")[0], 0)
        self.assertIn("Predicted paths: a/store.py, tests/test_x.py\n", self.text(1))
        rc, _, err = self.p("edit-task", "--stage", "s", "--id", "1", "--field", "done", "--value", "store.py is done")
        self.assertEqual(rc, 0, err)
        self.assertIn("Predicted paths: a/store.py, tests/test_x.py\n", self.text(1))

    def test_the_tests_that_pin_a_data_file_are_listed(self):
        self.assertEqual(self.task(paths="conf/limits.json")[0], 0)
        self.assertIn("Pinned tests: tests/test_limits.py\n", self.text(1))
        self.assertIn("Affected tests: tests/test_limits.py\n", self.text(1))
        self.assertNotIn("pins:", self.p("check", "--stage", "s")[1])
        self.task(paths="src/x.py")
        self.p("edit-task", "--stage", "s", "--id", "2", "--field", "paths", "--value", "conf/limits.json")
        self.assertIn("Pinned tests: tests/test_limits.py\n", self.text(2))

    def test_check_fix_lists_them_in_an_older_plan(self):
        self.task(paths="conf/limits.json")
        path = self.stage / "task-1.md"
        path.write_text(self.text(1).replace("Pinned tests: tests/test_limits.py\n", "").replace("tests/test_limits.py", "none"), encoding="utf-8")
        self.assertIn("pins: task-1 now lists", self.p("check", "--stage", "s", "--fix")[1])
        self.assertIn("Pinned tests: tests/test_limits.py\n", self.text(1))

    def test_a_shared_path_orders_the_two_tasks_and_a_started_one_never_waits(self):
        self.task(paths="src/x.py", test="make one")
        self.task(paths="src/y.py", test="make two")
        (self.stage / "orch.jsonl").write_text('{"ev": "dispatch", "task": "task-2", "id": "a1"}\n', encoding="utf-8")
        rc, out, _ = self.p("edit-task", "--stage", "s", "--id", "1", "--field", "paths", "--value", "src/y.py")
        self.assertEqual(rc, 0)
        self.assertIn("task-1 now depends on task-2", out)
        (self.stage / "orch.jsonl").write_text("".join(f'{{"ev": "dispatch", "task": "task-{n}", "id": "a{n}"}}\n' for n in (1, 2, 3)), encoding="utf-8")
        self.p("task", "--stage", "s", "--id", "4", "--title", "T", "--paths", "src/z.py", "--test", "t", "--done", "ok")
        (self.stage / "orch.jsonl").write_text("".join(f'{{"ev": "dispatch", "task": "task-{n}", "id": "a{n}"}}\n' for n in (1, 2, 4)), encoding="utf-8")
        rc, _, err = self.p("edit-task", "--stage", "s", "--id", "4", "--field", "paths", "--value", "src/y.py")
        self.assertEqual(rc, 2)
        self.assertIn("both have started", err)

    def test_any_task_can_go_before_the_stage_runs(self):
        self.task()
        self.task(paths="src/y.py")
        self.assertEqual(self.p("drop-task", "--stage", "s", "--id", "1")[0], 0)
        self.assertEqual(list(self.depends()), ["task-2"])


class EditsKeepTheHeader(PlanToolCase):
    def edit(self, field, value):
        rc, _, err = self.p("edit-task", "--stage", "s", "--id", "1", "--field", field, "--value", value)
        self.assertEqual(rc, 0, err)
        return self.text(1)

    def test_the_ui_line_follows_the_paths(self):
        self.task()
        self.assertIn("UI: no\n", self.text(1))
        self.assertIn("UI: yes\n", self.edit("paths", "src/x.py, web/page.html"))
        self.assertNotIn("ui-flag:", self.p("check", "--stage", "s")[1])
        self.assertIn("UI: no\n", self.edit("paths", "src/x.py"))

    def test_a_ui_line_the_paths_do_not_explain_stays(self):
        self.task()
        path = self.stage / "task-1.md"
        path.write_text(self.text(1).replace("UI: no\n", "UI: yes\n"), encoding="utf-8")
        self.assertIn("UI: yes\n", self.edit("paths", "a/store.py"))

    def test_a_done_edit_keeps_the_db_env_line(self):
        self.task(done="C1: one\nC2: two")
        path = self.stage / "task-1.md"
        path.write_text(self.text(1).replace("turns <= ", "DB env: pg.sh env\nturns <= "), encoding="utf-8")
        self.assertIn("\nDone: three\nDB env: pg.sh env\nturns <= ", self.edit("done", "three"))

    def test_a_test_edit_replaces_every_test_line(self):
        self.task("--test", "make two")
        text = self.edit("test", "make three")
        self.assertEqual([line.split(" -- ")[1] for line in text.splitlines() if line.startswith("Test: ")], ["make three"])


class ResearchTask(PlanToolCase):
    def entries(self, **more):
        reader = self.entry(2, depends="1", inputs="docs/found.md")
        return {"title": "look", "type": "research", "outputs": "docs/found.md", "done": "the file lists the callers", **more}, reader

    def test_it_has_no_test_line_and_passes_the_check(self):
        for more in ({}, {"test": ""}):
            rc, out, err = self.batch(*self.entries(**more))
            self.assertEqual(rc, 0, err)
            self.assertNotIn("Test:", self.text(1))
            self.assertNotIn("research:", out)

    def test_a_blank_test_edit_takes_the_line_away(self):
        rc, out, err = self.batch(*self.entries(test="make x"))
        self.assertEqual(rc, 0, err)
        self.assertIn("research: task-1", out)
        self.p("edit-task", "--stage", "s", "--id", "1", "--field", "test", "--value", "")
        self.assertNotIn("Test:", self.text(1))

    def test_any_other_task_needs_a_command(self):
        rc, _, err = self.p("task", "--stage", "s", "--title", "T", "--paths", "src/x.py", "--done", "ok")
        self.assertEqual(rc, 2)
        self.assertIn("missing --test", err)
        self.assertEqual(self.depends(), {})


class TheRules(PlanToolCase):
    def test_no_planner_text_prescribes_a_shell_string_the_check_refuses(self):
        root = Path(cli_plan.__file__).resolve().parents[2]
        self.assertFalse(plan_allowed.is_test_form("cs-qrun -- bash -c 'a && b'", {}))
        for name in ("agents/architect.md", "agents/architect/rare-rules.md", "agents/plan-reviewer.md", "ORCHESTRATOR.md", "practices/planning.md"):
            self.assertNotIn("cs-qrun -- bash -c", (root / name).read_text(encoding="utf-8"), name)

    def test_the_check_prints_the_rule_of_each_error_kind_once(self):
        for n in (1, 2):
            self.task(paths=f"src/n{n}.py", test="bash -c 'a && b'")
        rc, out, _ = self.p("check", "--stage", "s")
        self.assertEqual(rc, 2)
        self.assertGreater(out.count("sessioncmd: task-"), 1)
        self.assertEqual(out.count(KIND_RULES["sessioncmd"]), 1)
        self.assertEqual(out.count(RULES_HEAD), 1)

    def test_every_kind_with_a_rule_is_an_error_kind_or_has_no_level(self):
        for kind in KIND_RULES:
            self.assertEqual(plan_problem.KIND_LEVELS.get(kind, plan_problem.ERROR), plan_problem.ERROR, kind)

    def test_the_rules_command_prints_what_check_and_refusals_print(self):
        rc, out, _ = self.p("rules")
        self.assertEqual(rc, 0)
        for rule in (*KIND_RULES.values(), *REFUSAL_RULES.values()):
            self.assertIn(rule, out)
        self.assertIn("batch [--dir DIR] --stage STAGE --file FILE", out)

    def test_a_finding_of_a_phase_keeps_its_level(self):
        self.assertEqual(plan_problem.Problem.parse("01-core/size: x").kind, "size")
        self.assertEqual(plan_problem.Problem.parse("01-core/task-1: x").level, plan_problem.ERROR)


if __name__ == "__main__":
    unittest.main()
