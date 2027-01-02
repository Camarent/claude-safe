"""Order between tasks, through the real `cs-plan check` and the real scheduler: a `depends` edge needs a reason a script can see, and two tasks that share
only test files or docs files are not ordered (synthetic data only)."""

import contextlib
import io
import json
import os
import re
import shlex
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pipeline import (
    claude,
    cli_feature,
    cli_plan,
    early_plan_recheck,
    early_plan_state,
    graph,
    graph_merge_steps,
    plan_edges,
    plan_files,
    plan_run,
    plan_start_gate,
)
from pipeline import session as session_mod
from pipeline.configuration import EARLY_PLAN_PLANNED, EDGE_COMMON_MIN_FILES, ENV_EDGE_REASONS, METRICS_LOG
from pipeline.ctx import Ctx
from pipeline.plan_check import errors_of
from pipeline.plan_check_publish import overlap_problems, shared_warnings
from pipeline.plan_check_stage import check_stage
from pipeline.run import Run
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

STAGE = "s"
REPLAYS = (
    Path(__file__).parent / "fixtures" / "plan_edge_replays.json"
)  # two real plans, every file renamed: what each task writes and names, and what the files import
PATTERNS = {"*": "run {files}"}  # a map with patterns: the test file name then decides
TASK_ARGS = ("--title", "t", "--test", "echo ok", "--done", "ok")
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
        (self.root / "pipeline.local.json").write_text(json.dumps({"gate": False, "testrun": False, "qualityrun": False, **settings}), encoding="utf-8")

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
        found = [x.split(plan_edges.NEEDLESS_PREFIX)[1].split(". ")[0] for x in self.check() if x.startswith(f"[error] {plan_edges.NEEDLESS_PREFIX}")]
        return [(x.split(":")[0], dep) for x in found for dep in re.findall(r"to (task-\d+)", x)]

    def cs_plan(self, command, *args):
        """Run the real `cs-plan COMMAND` on the stage. -> (exit code, its output)."""
        with contextlib.redirect_stdout(io.StringIO()) as out, contextlib.redirect_stderr(out):
            rc = cli_plan.main([command, "--stage", STAGE, "--dir", str(self.root), *args])
        return rc, out.getvalue()

    def follow(self, field):
        """Run every printed command of the needless-edge errors that sets FIELD (inputs or drop-depends)."""
        for line in self.check():
            if plan_edges.NEEDLESS_PREFIX in line:
                for command in re.findall(r"`(cs-plan edit-task [^`]*)`", line):
                    if field in command:
                        self.assertEqual(self.cs_plan(*shlex.split(command)[1:])[0], 0)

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
        self.assertLess(line.index('--field inputs --value "src/a.py"'), line.index("--drop-depends 1"))  # the need first
        self.assertNotIn("--fix", line)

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

    def test_a_source_file_the_earlier_task_only_changes_is_a_reason_on_any_line(self):
        self.task(1, "src/a.py")
        for fields in ({"inputs": "src/a.py"}, {"pattern": "src/a.py old_name"}, {"uses": "old_name of src/a.py"}, {"goal": "call src/a.py"}):
            with self.subTest(fields=fields):
                self.assert_kept(**fields)

    def test_a_line_that_only_lists_files_is_no_reason(self):
        self.task(1, "src/a.py")
        self.task(2, "src/b.py", [1], scope="src/a.py", affected="x")
        path = self.d / "task-2.md"
        path.write_text(path.read_text(encoding="utf-8") + "Affected tests: src/a.py\n", encoding="utf-8")
        self.assertEqual(self.needless(), [("task-2", "task-1")])

    def test_tests_and_docs_wait_for_the_source_and_not_for_each_other(self):
        self.task(1, "src/a.py")
        self.task(2, SHARED_TEST, [1])
        self.task(3, SHARED_DOC, [2])
        self.assertEqual(self.needless(), [("task-3", "task-2")])
        self.follow("drop-depends")
        self.assertEqual(self.depends(), {1: [], 2: [1], 3: [1]})

    def mentions(self, path, text):
        """-> whether task-2, which edits src/b.py with TEXT, has a reason to wait for task-1, which writes PATH."""
        (self.root / "src/b.py").write_text(text, encoding="utf-8")
        self.task(1, path)
        self.task(2, "src/b.py", [1])
        return self.needless() == []

    def test_code_that_mentions_a_file_of_the_earlier_task_is_a_reason(self):
        for path, text, want in (
            ("src/loader.py", "import { x } from './loader.js'\n", True),
            ("src/loader.py", "from src.loader import x\n", True),
            ("src/loader.rs", "use crate::loader::Row;\n", True),
            ("src/loader.py", "the loader, a preloader and './loader-kit'\n", False),
            ("src/panel/index.ts", "import { x } from './panel'\n", True),
            ("src/panel/index.ts", "import { x } from './index'\n", False),
            ("src/panel/__init__.py", "from src.panel import x\n", True),
            ("src/store/rows.go", 'import "example.org/app/src/store"\n', True),
            ("src/api.py", "from src.api import x\n", False),  # too short to say something
        ):
            with self.subTest(path=path, text=text):
                self.assertEqual(self.mentions(path, text), want)

    def test_a_name_that_many_source_files_mention_is_no_reason(self):
        text = "from src.loader import x\n"
        for n in range(EDGE_COMMON_MIN_FILES):  # src/b.py is one more
            self.assertTrue(self.mentions("src/loader.py", text))
            (self.root / f"src/user{n}.py").write_text(text, encoding="utf-8")
            (self.root / f"tests/test_user{n}.md").write_text(text, encoding="utf-8")  # no source file: it does not count
            git(self.root, "add", "src", "tests")
        self.assertFalse(self.mentions("src/loader.py", text))

    def test_a_shared_list_orders_nothing_unless_it_is_an_input(self):
        """With and without the edge the check says the same: no dead end between `needless-edge:` and `add it to Depends`."""
        made = ".ruff-baseline/NEW.txt"
        self.task(1, f"src/a.py, {made}")
        for deps, want in (((), []), ((1,), [("task-2", "task-1")])):
            self.task(2, "src/b.py", deps, done=f"{made} has no row of src/b.py")
            self.assertEqual(self.needless(), want)
            self.assertEqual([x for x in self.check() if "add it to Depends" in x], [])
        self.assert_kept(inputs=made)
        self.assert_kept(needs=f"{made} :: E501")

    def test_a_named_symbol_the_earlier_task_makes_is_a_reason(self):
        self.task(1, "src/a.py", done="`Loader` and read_rows replace old_name")
        self.assert_kept(done="calls read_rows")
        self.assert_kept(done="builds a Loader")

    def test_a_symbol_the_repo_has_already_is_no_reason(self):
        self.task(1, "src/a.py", done="old_name is faster")
        self.task(2, "src/b.py", [1], done="calls old_name")
        self.assertEqual(self.needless(), [("task-2", "task-1")])

    def test_a_shared_test_or_docs_file_is_no_reason(self):
        self.configure(affected_test_cmd=PATTERNS)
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


class ResolveTest(StageCase):
    """The planner resolves a needless edge with the printed commands; no script removes one."""

    def test_neither_fix_nor_a_plan_run_removes_an_edge(self):
        self.task(1, "src/a.py")
        self.task(2, "src/b.py", [1])
        self.check("--fix")
        _, probs = plan_run.check_now(SimpleNamespace(feature=STAGE, dir=str(self.root)))
        self.assertEqual(len([p for p in errors_of(probs) if p.startswith(plan_edges.NEEDLESS_PREFIX)]), 1)
        self.assertEqual(self.depends(), {1: [], 2: [1]})

    def test_one_command_states_all_needs_and_keeps_the_inputs_there_are(self):
        for n, name in enumerate("abc", 1):
            self.task(n, f"src/{name}.py")
        self.task(4, "src/d.py", [1, 2, 3], inputs="docs/guide.md")
        self.assertEqual(len(self.needless()), 3)
        self.follow("inputs")
        self.assertIn("Inputs: docs/guide.md, src/a.py, src/b.py, src/c.py\n", (self.d / "task-4.md").read_text(encoding="utf-8"))
        self.assertEqual(self.needless(), [])
        self.assertEqual(self.depends()[4], [1, 2, 3])

    def test_a_removed_edge_leaves_the_orders_with_a_reason_that_went_through_it(self):
        self.task(1, "src/a.py")
        self.task(2, "src/b.py", [1])
        self.task(3, "src/a.py", [2])
        self.task(4, "src/a.py", [3])
        self.follow("drop-depends")
        self.assertEqual(self.depends(), {1: [], 2: [], 3: [1], 4: [3]})
        self.assertEqual(overlap_problems(str(self.d), plan_files.read_entries(str(self.d))), [])

    def test_a_task_after_the_edited_one_keeps_its_order(self):
        self.task(1, "src/a.py")
        self.task(2, "src/b.py", [1])
        self.task(3, "src/c.py", [2], inputs="src/a.py, src/b.py")
        self.follow("drop-depends")
        self.assertEqual(self.depends(), {1: [], 2: [], 3: [2, 1]})

    def test_an_input_that_an_unordered_task_writes_is_an_error(self):
        self.task(1, "src/a.py")
        self.task(2, "src/b.py", inputs="src/a.py")
        found = [x for x in self.check() if plan_edges.INPUT_ORDER_PREFIX in x]
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0].startswith("[error] input-order: task-2: its `Inputs:` line names src/a.py, which task-1 writes"), found)
        self.assertEqual(self.cs_plan("edit-task", "--id", "2", "--depends", "1")[0], 0)
        self.assertEqual([x for x in self.check() if plan_edges.INPUT_ORDER_PREFIX in x], [])
        self.task(1, "src/a.py", [2])  # the other way round is an order too
        self.task(2, "src/b.py", inputs="src/a.py")
        self.assertEqual([x for x in self.check() if plan_edges.INPUT_ORDER_PREFIX in x], [])
        self.task(1, "src/a.py")
        (self.d / METRICS_LOG).unlink()  # an older plan
        self.assertEqual([x for x in self.check() if plan_edges.INPUT_ORDER_PREFIX in x], [])

    def test_a_stated_need_survives_the_removal_commands_of_the_same_message(self):
        for n, name in enumerate("abc", 1):
            self.task(n, f"src/{name}.py")
        self.task(4, "src/d.py", [1, 2, 3])
        line = next(x for x in self.check() if plan_edges.NEEDLESS_PREFIX in x)
        self.assertIn("then run the check again", line)
        self.assertEqual(self.cs_plan("edit-task", "--id", "4", "--field", "inputs", "--value", "src/a.py")[0], 0)
        drops = [shlex.split(c)[1:] for c in re.findall(r"`(cs-plan edit-task [^`]*--drop-depends [^`]*)`", line)]
        self.assertEqual([self.cs_plan(*c)[0] for c in drops], [2, 0, 0])
        self.assertEqual(self.depends()[4], [1])
        self.assertEqual(self.needless(), [])

    def test_a_removal_takes_what_can_go_and_names_the_rest(self):
        for n, name in enumerate("abcd", 1):
            self.task(n, f"src/{name}.py", [1, 2] if n == 4 else [], inputs="src/a.py" if n == 4 else "")
        rc, out = self.cs_plan("edit-task", "--id", "4", "--drop-depends", "1,2,3")
        self.assertEqual(rc, 0, out)
        for line in ("task-4 no longer depends on task-2", "note: task-4 does not depend on task-3", "note: task-4 has a reason to wait for task-1"):
            self.assertIn(line, out)
        self.assertEqual(self.depends()[4], [1])

    def test_a_removal_of_which_nothing_can_go_writes_nothing(self):
        self.task(1, "src/a.py")
        self.task(2, "src/b.py")
        self.task(3, "src/c.py", [1, 2], inputs="src/a.py")
        for ids, why in (("1", "has a reason to wait for task-1"), ("9", "does not depend on task-9")):
            rc, out = self.cs_plan("edit-task", "--id", "3", "--drop-depends", ids)
            self.assertEqual(rc, 2)
            self.assertIn(why, out)
            self.assertEqual(self.depends()[3], [1, 2])

    def test_a_manual_step_before_a_removed_edge_still_comes_first(self):
        self.task(1, "src/a.py")
        self.task(2, "src/b.py", [1])
        tasks = self.d / "TASKS.md"
        rows = tasks.read_text(encoding="utf-8").replace(
            "- task-1 work 1 - review: task", "- ops-1 manual: ask\n- task-1 work 1 - review: task - depends: ops-1"
        )
        tasks.write_text(rows, encoding="utf-8")
        rc, out = self.cs_plan("edit-task", "--id", "2", "--drop-depends", "1")
        self.assertEqual(rc, 0, out)
        self.assertIn("task-2 now depends on ops-1", out)

    def test_a_chain_by_habit_becomes_wide(self):
        for n in range(1, 7):
            self.task(n, f"src/m{n}.py", [n - 1] if n > 1 else [])
        self.assertEqual(self.starts(), ["task-1"])
        self.assertEqual(len(self.needless()), 5)
        self.follow("drop-depends")
        self.assertEqual(self.starts(), [f"task-{n}" for n in range(1, 7)])


class ReplayTest(StageCase):
    def replay(self, name):
        """Write the plan NAME of REPLAYS and the files it starts from. -> its longest chain."""
        plan = json.loads(REPLAYS.read_text(encoding="utf-8"))[name]
        self.configure(affected_test_cmd=PATTERNS)
        for path, mentions in plan["base"].items():
            (self.root / path).write_text("".join(f"from pkg.{Path(x).stem} import x\n" for x in mentions), encoding="utf-8")
        for n, task in enumerate(plan["tasks"], 1):
            self.task(n, ", ".join(task["paths"]), task["depends"], done=" ".join(["ok", *task["done"]]), uses=" ".join(task["uses"]))
        return self.chain()

    def chain(self):
        return max(plan_files.depth_of(plan_files.read_entries(str(self.d))).values())

    def test_a_chain_of_14_keeps_every_real_edge(self):
        self.assertEqual(self.replay("chain"), 14)
        self.assertEqual(self.needless(), [(f"task-{n}", f"task-{n - 1}") for n in (4, 8, 10, 11, 12, 13, 14)])  # 4 and 8 use nothing of 3 and 7
        self.follow("drop-depends")
        self.assertEqual(self.needless(), [])
        got = {n: set(deps) for n, deps in self.depends().items()}
        self.assertEqual({n: got[n] for n in range(1, 9)}, {1: set(), 2: {1}, 3: {2}, 4: set(), 5: {3, 4}, 6: {5}, 7: {6}, 8: set()})
        self.assertEqual([got[n] for n in range(9, 15)], [{7, 8}] * 6)  # the browser tests and the docs wait for all code
        self.assertEqual(self.chain(), 7)

    def test_a_graph_with_stated_needs_has_no_needless_edge(self):
        self.replay("graph")
        self.assertEqual(sum(map(len, self.depends().values())), 30)
        self.assertEqual(self.needless(), [])


class InsertTest(StageCase):
    def setUp(self):
        super().setUp()
        self.cs_plan("stage-init", "--goal", "g", "--flags", "no-merge no-test no-audit no-retro no-index no-push no-clean")
        for n in ("1", "2"):
            self.cs_plan("task", "--id", n, "--paths", f"src/n{n}.py", *TASK_ARGS)

    def test_the_task_that_waits_states_the_need(self):
        rc, out = self.cs_plan("task", "--before", "2", "--paths", "src/n3.py", *TASK_ARGS)
        self.assertEqual(rc, 0, out)
        self.assertIn("inserted task-2; task-3 waits for it and names its files on `Inputs:`", out)
        self.assertEqual(self.depends(), {1: [], 2: [], 3: [2]})
        self.assertEqual(self.needless(), [])

    def test_a_red_plan_check_still_says_the_task_is_inserted(self):
        rc, out = self.cs_plan("task", "--before", "2", "--paths", "p/f.py", *TASK_ARGS, "--test", "bash -c 'a && b'")
        self.assertEqual(rc, 2)
        self.assertIn("inserted task-2", out)


class OlderPlanTest(StageCase):
    """A plan written before the rule: no record that its planner was asked for reasons."""

    def setUp(self):
        super().setUp()
        (self.d / METRICS_LOG).unlink()
        self.cs_plan("stage-init", "--goal", "g", "--flags", "no-merge no-test no-audit no-retro no-index no-push no-clean")
        self.cs_plan("task", "--id", "1", "--paths", "src/n1.py", *TASK_ARGS)
        self.cs_plan("task", "--id", "2", "--paths", "src/n2.py", "--depends", "1", *TASK_ARGS)

    def test_the_finding_is_a_warning_and_fix_drops_nothing(self):
        for args in ((), ("--fix",)):
            with self.subTest(args=args):
                out = self.check(*args)
                found = [x for x in out if plan_edges.OLD_PREFIX in x]
                self.assertEqual(len(found), 1, out)
                self.assertTrue(found[0].startswith(f"[advisory] {plan_edges.OLD_PREFIX}"), found)
                self.assertEqual(self.depends(), {1: [], 2: [1]})
        self.assertEqual(errors_of(check_stage(str(self.d))[1]), [])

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
        rc, out = self.cs_plan("task", "--before", "2", "--paths", "src/n3.py", *TASK_ARGS)
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.depends()[3], [1, 2])


class AskedTest(StageCase):
    """The two planning dispatches put the rule in the brief, tell the session's own plan checks, and record it once the planner has reported."""

    def setUp(self):
        super().setUp()
        (self.d / METRICS_LOG).unlink()
        self.prompts = []

    def session(self, result, tasks=None):
        """-> a fake session that checks what a planner sees, writes the file TASKS and gives RESULT."""

        def run(args, *_rest, env_extra=None, **_kw):
            self.assertFalse(plan_edges.reasons_asked(self.planned))
            with mock.patch.dict("os.environ", env_extra):
                self.assertTrue(plan_edges.reasons_asked(self.planned))
            self.prompts.append(" ".join(args))
            if tasks:
                tasks.parent.mkdir(parents=True, exist_ok=True)  # the phase's scratch folder is made before the session
                tasks.write_text("", encoding="utf-8")
            return result

        return run

    def test_a_plan_run(self):
        self.planned = str(self.d)
        a = SimpleNamespace(dir=str(self.root), feature=STAGE, usage="")
        sums = {**dict.fromkeys(claude.SUMS, 0), "seconds": 0}
        for result, asked in (({"error": True, "result": ""}, False), ({"error": False, "result": "VERDICT: DONE"}, True)):
            with self.subTest(result=result), mock.patch.object(session_mod, "session", side_effect=self.session({**sums, **result})):
                plan_run._architect_session(a, Ctx(Run(stage=STAGE, dir=str(self.root))), "sonnet", "goal", "")
                self.assertEqual(plan_edges.reasons_asked(self.planned), asked)
        self.assertIn(plan_edges.EDGE_RULE, self.prompts[0])
        self.assertNotIn(ENV_EDGE_REASONS, os.environ)

    def test_a_phase_plan(self):
        for name, result, asked in (("02-b", {"error": True}, False), ("03-c", {}, True)):
            phase = {"dir": name, "goal": "g", "paths": [], "done_when": "true", "depends": [], "status": "", "name": "b"}
            folder = self.d / "phases" / name
            self.planned = str(folder)
            a = SimpleNamespace(dir=str(self.root), feature=STAGE)
            with (
                self.subTest(result=result),
                mock.patch.object(session_mod, "session", side_effect=self.session(result, folder / "TASKS.md")),
                mock.patch.object(cli_feature, "phase_ctx"),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                cli_feature.plan_phase(a, phase)
                self.assertEqual(plan_edges.reasons_asked(self.planned), asked)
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
                self.assertEqual(self.together(path, affected_test_cmd=PATTERNS), (False, ["task-1", "task-2"]))

    def test_tasks_that_share_a_source_file_do_not(self):
        self.assertEqual(self.together("src/c.py"), (True, ["task-1"]))

    def test_a_mass_edit_of_a_test_file_is_ordered(self):
        self.assertEqual(self.together(f"{SHARED_TEST} (mass)", affected_test_cmd=PATTERNS), (True, ["task-1"]))

    def test_the_patterns_of_the_projects_test_commands_say_what_a_test_file_is(self):
        commands = {"tests/*": "run {files}"}
        self.assertEqual(self.together(SHARED_TEST, affected_test_cmd=commands), (False, ["task-1", "task-2"]))
        self.assertEqual(self.together("src/load_test.py", affected_test_cmd=commands), (True, ["task-1"]))

    def test_without_patterns_a_test_like_name_orders_like_any_file(self):
        for commands in ({}, {"affected_test_cmd": "run {files}"}):
            for path in ("api/openapi.spec.yaml", "tsconfig.test.json", "src/load_test.py", SHARED_TEST):
                with self.subTest(path=path, commands=commands):
                    self.assertEqual(self.together(path, **commands), (True, ["task-1"]))

    def test_a_new_task_that_shares_a_test_file_gets_no_edge(self):
        self.configure(affected_test_cmd=PATTERNS)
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
