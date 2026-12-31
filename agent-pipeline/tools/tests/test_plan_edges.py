"""Order between tasks, through the real `cs-plan check` and the real scheduler: a `depends` edge needs a reason a script can see, and two tasks that share
only test files or docs files are not ordered (synthetic data only)."""

import contextlib
import io
import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import cli_feature, cli_plan, early_plan_recheck, early_plan_state, graph, graph_merge_steps, plan_edges, plan_files, plan_run, plan_start_gate
from pipeline import session as session_mod
from pipeline.configuration import EARLY_PLAN_PLANNED, METRICS_LOG
from pipeline.plan_check import errors_of
from pipeline.plan_check_publish import overlap_problems, shared_warnings
from pipeline.plan_check_stage import check_stage
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

STAGE = "s"
SHARED_TEST, SHARED_DOC = "tests/test_all.py", "docs/guide.md"
BASE = {"src/a.py": "def old_name():\n    pass\n", "src/b.py": "", "src/c.py": "", SHARED_TEST: "", SHARED_DOC: ""}


class StageCase(unittest.TestCase):
    """A project folder that is a git repo with the BASE files, and one stage."""

    def setUp(self):
        self.root = Path(tracked_mkdtemp())
        self.d = self.root / ".work" / STAGE
        self.d.mkdir(parents=True)
        for name, text in BASE.items():
            (self.root / name).parent.mkdir(exist_ok=True)
            (self.root / name).write_text(text, encoding="utf-8")
        self.configure()
        git(self.root, "init", "-q", "-b", "dev")
        git(self.root, "add", "src", "tests", "docs")
        git(self.root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")
        self.rows: dict[int, tuple[int, ...]] = {}
        plan_edges.record_asked(str(self.d))  # the planner of this plan was asked for the reasons; OlderPlanTest takes it back

    def configure(self, **settings):
        (self.root / "pipeline.json").write_text(json.dumps({"gate": False, "testrun": False, "qualityrun": False, **settings}), encoding="utf-8")

    def task(self, n, paths, depends=(), **fields):
        """Write task-N, which predicts PATHS; FIELDS are its other lines (done="...")."""
        self.rows[n] = tuple(depends)
        lines = [f"# task-{n}: work {n}", *([f"Depends: {', '.join(f'task-{x}' for x in depends)}"] if depends else []), f"Predicted paths: {paths}"]
        lines += [f"{name.capitalize()}: {value}" for name, value in {"test": "true", "done": "ok", **fields}.items()]
        (self.d / f"task-{n}.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
        rows = "".join(
            f"- task-{i} work {i} - review: task" + (f" - depends: {','.join(f'task-{x}' for x in deps)}" if deps else "") + "\n"
            for i, deps in self.rows.items()
        )
        (self.d / "TASKS.md").write_text(
            f"# Stage: {STAGE}\nGoal: g\nflags: no-test no-audit no-retro no-index no-push no-clean\nGraph: depends\nPRE-APPROVED: master merge\n\n"
            f"## Tasks\n{rows}\n## Graph\n",
            encoding="utf-8",
        )

    def check(self, *args):
        """-> the output lines of the real `cs-plan check`."""
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            cli_plan.main(["check", "--stage", STAGE, "--dir", str(self.root), *args])
        return out.getvalue().splitlines()

    def needless(self):
        """-> the (dependent, dependency) pairs `cs-plan check` names as needless, each on an error line."""
        lines = [x.split(plan_edges.NEEDLESS_PREFIX)[1].split() for x in self.check() if x.startswith(f"[error] {plan_edges.NEEDLESS_PREFIX}")]
        return [(w[0], w[3].rstrip(",")) for w in lines]

    def depends(self):
        return {int(e["id"][5:]): [int(x[5:]) for x in e["depends"]] for e in plan_files.read_entries(str(self.d))}

    def starts(self):
        """-> the tasks the driver starts first."""
        with mock.patch.object(graph_merge_steps, "run_index", return_value=0):
            got = graph.decide(SimpleNamespace(dir=str(self.root), stage=STAGE))
        return sorted(d["task"] for d in got["dispatches"])


class ReasonTest(StageCase):
    def assert_kept(self, **fields):
        """An edge is needless with a bare task-2 and has a reason once task-2 has FIELDS."""
        self.task(2, "src/b.py", [1])
        self.assertEqual(self.needless(), [("task-2", "task-1")])
        self.task(2, "src/b.py", [1], **fields)
        self.assertEqual(self.needless(), [])

    def test_an_edge_without_a_reason_is_an_error_that_names_it(self):
        self.task(1, "src/a.py")
        self.task(2, "src/b.py", [1])
        self.assertEqual(self.needless(), [("task-2", "task-1")])
        line = next(x for x in self.check() if plan_edges.NEEDLESS_PREFIX in x)
        state, drop = "cs-plan edit-task --id 2 --field inputs --value PATH", "cs-plan check --fix"
        self.assertLess(0, line.index(state))
        self.assertLess(line.index(state), line.index(drop))  # the real need first, the drop only without one

    def test_a_shared_source_file_is_a_reason(self):
        self.task(1, "src/a.py, src/c.py")
        self.task(2, "src/b.py, src/c.py", [1])
        self.assertEqual(self.needless(), [])

    def test_a_named_file_the_earlier_task_makes_is_a_reason(self):
        self.task(1, "src/new.py")
        for fields in (
            {"pattern": "src/new.py load"},
            {"test": "cd src && run new.py"},
            {"done": "all hold.\nC1: src/new.py is called"},
            {"inputs": "src/new.py"},
        ):
            with self.subTest(fields=fields):
                self.assert_kept(**fields)

    def test_a_file_the_earlier_task_only_changes_is_a_reason_on_the_inputs_line(self):
        self.task(1, "src/a.py")
        self.task(2, "src/b.py", [1], pattern="src/a.py old_name", done="src/a.py is unchanged")
        self.assertEqual(self.needless(), [("task-2", "task-1")])
        self.assert_kept(inputs="src/a.py")

    def test_a_named_symbol_the_earlier_task_makes_is_a_reason(self):
        self.task(1, "src/a.py", done="`Loader` and read_rows replace old_name")
        self.assert_kept(done="calls read_rows")
        self.assert_kept(done="builds a Loader")

    def test_a_symbol_the_repo_has_already_is_no_reason(self):
        self.task(1, "src/a.py", done="old_name is faster")
        self.task(2, "src/b.py", [1], done="calls old_name")
        self.assertEqual(self.needless(), [("task-2", "task-1")])

    def test_a_shared_test_or_docs_file_is_no_reason(self):
        for path in (SHARED_TEST, SHARED_DOC):
            with self.subTest(path=path):
                self.task(1, f"src/a.py, {path}")
                self.task(2, f"src/b.py, {path}", [1], done=f"{path} covers it")
                self.assertEqual(self.needless(), [("task-2", "task-1")])

    def test_a_manual_step_and_a_started_task_are_not_judged(self):
        self.task(1, "src/a.py")
        self.task(2, "src/b.py", [1])
        (self.d / "orch.jsonl").write_text(json.dumps({"ev": "dispatch", "task": "task-1", "id": "a1"}) + "\n", encoding="utf-8")
        self.assertEqual(self.needless(), [])
        tasks = self.d / "TASKS.md"
        tasks.write_text(tasks.read_text(encoding="utf-8").replace("depends: task-1", "depends: ops-1"), encoding="utf-8")
        self.assertEqual(self.needless(), [])


class FixTest(StageCase):
    def test_fix_drops_the_edge_from_both_files(self):
        self.task(1, "src/a.py")
        self.task(2, "src/b.py", [1])
        self.assertIn("dropped: task-2 no longer depends on task-1 (no shared source file, nothing of it named)", self.check("--fix"))
        self.assertEqual(self.depends(), {1: [], 2: []})
        self.assertNotIn("Depends:", (self.d / "task-2.md").read_text(encoding="utf-8"))

    def test_fix_keeps_an_order_with_a_reason_that_went_through_a_dropped_edge(self):
        self.task(1, "src/a.py")
        self.task(2, "src/b.py", [1])
        self.task(3, "src/a.py", [2])
        self.task(4, "src/a.py", [3])
        self.assertIn("depends: task-3 now depends on task-1 (it did through a dropped edge)", self.check("--fix"))
        self.assertEqual(self.depends(), {1: [], 2: [], 3: [1], 4: [3]})
        self.assertEqual(self.needless(), [])
        self.assertEqual(overlap_problems(str(self.d), plan_files.read_entries(str(self.d))), [])

    def test_a_plan_run_leaves_the_edge_to_the_architect(self):
        self.task(1, "src/a.py")
        self.task(2, "src/b.py", [1])
        _, probs = plan_run.check_now(SimpleNamespace(feature=STAGE, dir=str(self.root)))
        self.assertEqual(len([p for p in errors_of(probs) if p.startswith(plan_edges.NEEDLESS_PREFIX)]), 1)
        self.assertEqual(self.depends(), {1: [], 2: [1]})

    def test_a_chain_by_habit_becomes_wide(self):
        for n in range(1, 7):
            self.task(n, f"src/m{n}.py", [n - 1] if n > 1 else [])
        self.assertEqual(self.starts(), ["task-1"])
        self.assertEqual(len(self.needless()), 5)
        self.check("--fix")
        self.assertEqual(self.starts(), [f"task-{n}" for n in range(1, 7)])


class OlderPlanTest(StageCase):
    """A plan written before the rule: no record that its planner was asked for reasons."""

    def setUp(self):
        super().setUp()
        (self.d / METRICS_LOG).unlink()
        self.cs_plan("stage-init", "--goal", "g", "--flags", "no-merge no-test no-audit no-retro no-index no-push no-clean")
        self.new_task("--id", "1", "--paths", "src/n1.py")
        self.new_task("--id", "2", "--paths", "src/n2.py", "--depends", "1")

    def cs_plan(self, command, *args):
        """Run the real `cs-plan COMMAND` on the stage; it must succeed."""
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
            rc = cli_plan.main([command, "--stage", STAGE, "--dir", str(self.root), *args])
        self.assertEqual(rc, 0, out.getvalue())

    def new_task(self, *args):
        self.cs_plan("task", "--title", "t", "--test", "echo ok", "--done", "ok", *args)

    def test_the_finding_is_a_warning_and_fix_drops_nothing(self):
        for args in ((), ("--fix",)):
            with self.subTest(args=args):
                out = self.check(*args)
                found = [x for x in out if "task-2 depends on task-1" in x]
                self.assertEqual(len(found), 1, out)
                self.assertTrue(found[0].startswith(f"[advisory] {plan_edges.OLD_PREFIX}"), found)
                self.assertNotIn("--fix", found[0])
                self.assertEqual(self.depends(), {1: [], 2: [1]})
        self.assertEqual(errors_of([p for p in check_stage(str(self.d))[1] if "depends on" in p]), [])

    def test_a_driver_start_keeps_the_plan_and_its_order(self):
        self.assertEqual(plan_start_gate.start_block_lines(str(self.d)), [])
        self.assertEqual(self.starts(), ["task-1"])

    def test_an_early_plan_of_a_later_phase_is_kept_at_the_phase_start(self):
        """The driver checks a phase planned ahead with the whole plan check when the phase starts, and throws a red plan away."""
        a = SimpleNamespace(dir=str(self.root), feature=STAGE)
        head = git(self.root, "rev-parse", "HEAD").strip()
        seams = replace(early_plan_recheck.real_seams(a, lambda _pid: None), changed=lambda _commit: [])
        for asked in (False, True):
            with self.subTest(asked=asked):
                if asked:
                    plan_edges.record_asked(str(self.d))
                early_plan_state.write_record(str(self.d), early_plan_state.EarlyPlanState(head, early_plan_state.row_digest({}), EARLY_PLAN_PLANNED, 0))
                early_plan_recheck.recheck({}, str(self.d), seams)
                self.assertFalse(early_plan_state.holds_record(str(self.d)))
                self.assertEqual((self.d / "TASKS.md").exists(), not asked)

    def test_a_task_put_before_another_one_is_accepted(self):
        self.new_task("--before", "2", "--paths", "src/n3.py")
        self.assertEqual(self.depends()[3], [1, 2])


class AskedTest(StageCase):
    """The two planning dispatches put the rule in the brief and record that they did."""

    def setUp(self):
        super().setUp()
        (self.d / METRICS_LOG).unlink()
        self.prompts = []

    def session(self, args, *_rest, **_kw):
        self.assertTrue(plan_edges.reasons_asked(self.planned))  # recorded before the planner starts
        self.prompts.append(" ".join(args))
        return {}

    def test_a_plan_run(self):
        self.planned = str(self.d)
        a = SimpleNamespace(dir=str(self.root), feature=STAGE, usage="")
        with mock.patch.object(plan_run, "session", side_effect=lambda _a, _c, _model, prompt, _tag: self.session([prompt]) or "DONE"):
            plan_run._architect_session(a, None, "sonnet", "goal", "")
        self.assertIn(plan_edges.EDGE_RULE, self.prompts[0])

    def test_a_phase_plan(self):
        name = "02-b"
        phase = {"dir": name, "goal": "g", "paths": [], "done_when": "true", "depends": [], "status": "", "name": "b"}
        self.planned = str(self.d / "phases" / name)
        a = SimpleNamespace(dir=str(self.root), feature=STAGE)
        with (
            mock.patch.object(session_mod, "session", side_effect=self.session),
            mock.patch.object(cli_feature, "phase_ctx"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            cli_feature.plan_phase(a, phase)
        self.assertIn(plan_edges.EDGE_RULE, self.prompts[0])
        self.assertFalse(plan_edges.reasons_asked(str(self.d)))


class SharedFilesTest(StageCase):
    def together(self, path, **settings):
        """-> (the plan check wants an order, the tasks that start) for two tasks that share only PATH."""
        self.configure(**settings)
        self.task(1, f"src/a.py, {path}")
        self.task(2, f"src/b.py, {path}")
        ents = plan_files.read_entries(str(self.d))
        warned = [x for x in shared_warnings(str(self.d), ents) if path.split()[0] in x]
        ordered = bool(overlap_problems(str(self.d), ents))
        self.assertEqual(bool(warned), ordered)
        return ordered, self.starts()

    def test_tasks_that_share_only_a_test_or_docs_file_start_together(self):
        for path in (SHARED_TEST, "web/list.test.ts", "pkg/list_test.go", SHARED_DOC):
            with self.subTest(path=path):
                self.assertEqual(self.together(path), (False, ["task-1", "task-2"]))

    def test_tasks_that_share_a_source_file_do_not(self):
        self.assertEqual(self.together("src/c.py"), (True, ["task-1"]))

    def test_a_mass_edit_of_a_test_file_is_ordered(self):
        self.assertEqual(self.together(f"{SHARED_TEST} (mass)"), (True, ["task-1"]))

    def test_the_patterns_of_the_projects_test_commands_say_what_a_test_file_is(self):
        commands = {"tests/*": "run {files}"}
        self.assertEqual(self.together(SHARED_TEST, affected_test_cmd=commands), (False, ["task-1", "task-2"]))
        self.assertEqual(self.together("src/load_test.py", affected_test_cmd=commands), (True, ["task-1"]))

    def test_a_new_task_that_shares_a_test_file_gets_no_edge(self):
        self.task(1, f"src/a.py, {SHARED_TEST}")
        done = f"src/b.py works; {SHARED_TEST} proves it"
        with contextlib.redirect_stdout(io.StringIO()):
            cli_plan.main(["task", "--stage", STAGE, "--dir", str(self.root), "--id", "2", "--title", "t", "--test", "true", "--done", done])
        self.assertIn(SHARED_TEST, plan_files.task_paths(str(self.d), "task-2"))
        self.assertEqual(self.depends()[2], [])


class GoalTest(StageCase):
    def test_a_goal_that_names_a_file_another_task_makes_forces_no_edge(self):
        self.task(1, "src/new.py")
        self.task(2, "src/b.py", goal="work beside `src/new.py`")
        probs = check_stage(str(self.d))[1]
        about = [p for p in probs if "src/new.py" in p and "task-2" in p]
        self.assertEqual(len(about), 1, about)
        self.assertEqual(errors_of(about), [])


if __name__ == "__main__":
    unittest.main()
