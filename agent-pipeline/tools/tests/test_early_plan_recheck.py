"""Recheck of the early plan at phase start: a live planner is waited for or killed, a planned record is kept, replanned for the touched
tasks, or discarded; every discard moves the root plan away and leaves no record; no path marks the phase done or blocks it."""

import dataclasses
import itertools
import os
import subprocess
import sys
import types
import unittest
from collections.abc import Callable, Iterator

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import early_plan_children, early_plan_recheck, early_plan_state, plan_run_lock, scratch
from pipeline.configuration import (
    EARLY_PLAN_FAILED,
    EARLY_PLAN_FILE,
    EARLY_PLAN_PLANNED,
    EARLY_PLAN_PLANNING,
    PLAN_BACKUP_DIR,
    TASKS_FILE,
    project,
    repo_dir,
    work_branch,
)
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

ROW = {"goal": "plan the next phase", "done_when": "the tests pass", "depends": ["01-a"], "paths": ["x/a.py"], "status": "todo", "tasks": 3}
TASKS_TEXT = "- task-1 first - review: task\n- task-2 second - review: task\n"
PLANNER = 4242


class FakeSeams:
    """Records what the recheck asked of the outside world; each answer is set by the test."""

    def __init__(self, folder, changed=(), check_errors=(), replan_error=None):
        self.folder = folder
        self.changed_files = list(changed)
        self.check_errors = list(check_errors)
        self.replan_error = replan_error
        self.alive_answers: Iterator[bool] = iter([])  # answers of alive(), then False
        self.ticks: Iterator[float] = iter([0.0])  # clock() values
        self.killed: list[int] = []
        self.probes: list[tuple[str, int]] = []  # ("reap" | "alive", pid) in call order
        self.sessions: list[tuple[list[str], list[str]]] = []  # (ids, files) of each replan
        self.record_during_replan: early_plan_state.EarlyPlanState | None = None
        self.checked = 0
        self.on_sleep: Callable[[], None] | None = None  # called on each wait of a live planner

    def _sleep(self, _seconds):
        if self.on_sleep is not None:
            self.on_sleep()

    def seams(self):
        return early_plan_recheck.Seams(
            alive=self._alive,
            reap=lambda pid: self.probes.append(("reap", pid)),
            kill_group=self.killed.append,
            changed=lambda commit: None if commit == "unknown" else self.changed_files,
            check=self._check,
            replan=self._replan,
            clock=lambda: next(self.ticks),
            sleep=self._sleep,
            timeout=lambda: 100.0,
        )

    def _alive(self, pid):
        self.probes.append(("alive", pid))
        return next(self.alive_answers, False)

    def _check(self, folder):
        self.checked += 1
        return self.check_errors

    def _replan(self, folder, ids, files):
        self.sessions.append((list(ids), list(files)))
        self.record_during_replan = early_plan_state.read_record(folder)
        if self.replan_error is not None:
            raise self.replan_error


class _RecheckCase(unittest.TestCase):
    """The stage folder with a Plan.md-free plan of two tasks; the helpers shared by the test classes below."""

    def setUp(self):
        self.folder = tracked_mkdtemp()
        self.tasks = os.path.join(self.folder, TASKS_FILE)
        self.backup = os.path.join(self.folder, PLAN_BACKUP_DIR, "01")
        with open(self.tasks, "w", encoding="utf-8") as fh:
            fh.write(TASKS_TEXT)
        for tid, path in (("task-1", "x/a.py"), ("task-2", "y/b.py")):
            with open(os.path.join(self.folder, f"{tid}.md"), "w", encoding="utf-8") as fh:
                fh.write(f"Predicted paths: {path}\n")

    def _record(self, status, digest=None, commit="abc"):
        digest = early_plan_state.row_digest(ROW) if digest is None else digest
        early_plan_state.write_record(self.folder, early_plan_state.EarlyPlanState(planned_from=commit, digest=digest, status=status, planner_pid=PLANNER))

    def _run(self, fake):
        early_plan_recheck.recheck(ROW, self.folder, fake.seams())

    def _assert_discarded(self):
        self.assertFalse(early_plan_state.holds_record(self.folder))
        self.assertFalse(os.path.exists(self.tasks))
        self.assertTrue(os.path.isfile(os.path.join(self.backup, TASKS_FILE)))

    def _assert_kept(self):
        self.assertFalse(early_plan_state.holds_record(self.folder))
        self.assertTrue(os.path.isfile(self.tasks))
        self.assertFalse(os.path.exists(self.backup))


class NoRecordTest(_RecheckCase):
    def test_no_record_changes_nothing(self):
        fake = FakeSeams(self.folder)
        self._run(fake)
        self._assert_kept()
        self.assertEqual(fake.sessions, [])
        self.assertEqual(fake.checked, 0)


class LivePlannerTest(_RecheckCase):
    def test_live_planner_that_finishes_in_time_plan_is_used(self):
        self._record(EARLY_PLAN_PLANNING)
        fake = FakeSeams(self.folder)
        fake.alive_answers = iter([True, True])
        fake.ticks = iter([0.0, 0.0, 1.0])
        # the planner writes its planned status while the recheck waits
        fake.on_sleep = lambda: self._record(EARLY_PLAN_PLANNED)
        self._run(fake)
        self._assert_kept()
        self.assertEqual(fake.killed, [])

    def test_planning_record_without_live_planner_is_a_failed_plan(self):
        self._record(EARLY_PLAN_PLANNING)
        fake = FakeSeams(self.folder)
        self._run(fake)
        self._assert_discarded()
        self.assertEqual(fake.killed, [])

    def test_live_planner_past_the_session_limit_is_killed_and_discarded(self):
        self._record(EARLY_PLAN_PLANNING)
        fake = FakeSeams(self.folder)
        fake.alive_answers = itertools.repeat(True)
        fake.ticks = iter([0.0, 0.0, 500.0])
        self._run(fake)
        self.assertEqual(fake.killed, [PLANNER])
        self._assert_discarded()


class ExitedPlannerTest(_RecheckCase):
    def test_every_liveness_probe_follows_a_reap_of_the_same_pid(self):
        self._record(EARLY_PLAN_PLANNING)
        fake = FakeSeams(self.folder)
        fake.alive_answers = iter([True, True])
        fake.ticks = iter([0.0, 0.0, 1.0])
        self._run(fake)
        self.assertEqual(fake.probes, [("reap", PLANNER), ("alive", PLANNER)] * 3)

    def test_planner_that_exited_without_a_record_is_not_waited_for(self):
        child = subprocess.Popen(["true"])
        children = early_plan_children.PlannerChildren()
        self.addCleanup(child.wait)
        children.track(child)
        os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)  # the child exited and stays a zombie: nothing polled it yet
        early_plan_state.write_record(
            self.folder,
            early_plan_state.EarlyPlanState(planned_from="abc", digest=early_plan_state.row_digest(ROW), status=EARLY_PLAN_PLANNING, planner_pid=child.pid),
        )
        fake = FakeSeams(self.folder)
        fake.ticks = iter([0.0, 1000.0])  # past the session limit: a wait that goes on would kill the group
        slept: list[float] = []
        fake.on_sleep = lambda: slept.append(1.0)
        seams = dataclasses.replace(fake.seams(), alive=scratch.pid_alive, reap=children.reap)
        early_plan_recheck.recheck(ROW, self.folder, seams)
        self.assertEqual(slept, [])
        self.assertEqual(fake.killed, [])
        self._assert_discarded()


class DigestTest(_RecheckCase):
    def test_changed_plan_row_discards_the_early_plan_without_a_session(self):
        self._record(EARLY_PLAN_PLANNED, digest="0" * 64)
        fake = FakeSeams(self.folder, changed=["x/a.py"])
        self._run(fake)
        self._assert_discarded()
        self.assertEqual(fake.sessions, [])


class NoOverlapTest(_RecheckCase):
    def test_no_overlap_and_green_checks_keeps_the_plan_without_a_session(self):
        self._record(EARLY_PLAN_PLANNED)
        fake = FakeSeams(self.folder, changed=["other/c.py"])
        self._run(fake)
        self._assert_kept()
        self.assertEqual(fake.sessions, [])

    def test_folder_prefix_of_a_changed_file_counts_as_overlap(self):
        self._record(EARLY_PLAN_PLANNED)
        with open(os.path.join(self.folder, "task-1.md"), "w", encoding="utf-8") as fh:
            fh.write("Predicted paths: x/\n")  # a folder: every file under it overlaps
        fake = FakeSeams(self.folder, changed=["x/deep/a.py"])
        self._run(fake)
        self.assertEqual(fake.sessions, [(["task-1"], ["x/deep/a.py"])])

    def test_no_overlap_with_red_checks_discards(self):
        self._record(EARLY_PLAN_PLANNED)
        fake = FakeSeams(self.folder, changed=["other/c.py"], check_errors=["task-1: broken"])
        self._run(fake)
        self._assert_discarded()
        self.assertEqual(fake.sessions, [])


class OverlapReplanTest(_RecheckCase):
    def test_a_changed_pattern_input_or_test_file_touches_the_task(self):
        for line, changed in (
            ("Pattern: lib/p.py helper", "lib/p.py"),
            ("Inputs: docs/facts.md, after:task-9:data/x.json", "data/x.json"),
            ("Test: python3 -I tools/ptest.py test_n.py 'test_m*.py'", "tools/tests/test_more.py"),
            ("Affected tests: `tools/tests/test_n.py`", "tools/tests/test_n.py"),
        ):
            text = f"Predicted paths: x/a.py\n{line}\nDone: x\n"
            with self.subTest(line=line):
                self.assertTrue(early_plan_recheck._touched(text, [changed]))
                self.assertFalse(early_plan_recheck._touched(text, ["lib/other.py", "tools/tests/test_other.py"]))

    def test_overlap_replans_only_the_touched_task_with_the_record_planning(self):
        self._record(EARLY_PLAN_PLANNED)
        fake = FakeSeams(self.folder, changed=["x/a.py"])
        self._run(fake)
        self.assertEqual(fake.sessions, [(["task-1"], ["x/a.py"])])
        self.assertIsNotNone(fake.record_during_replan)
        self.assertEqual(getattr(fake.record_during_replan, "status", None), EARLY_PLAN_PLANNING)
        self._assert_kept()

    def test_replan_brief_names_no_untouched_task_id(self):
        brief = early_plan_recheck.replan_prompt("feat", "03", ["task-1"], ["x/a.py"])
        self.assertIn("task-1", brief)
        self.assertIn("x/a.py", brief)
        self.assertNotIn("task-2", brief)

    def test_red_checks_after_the_replan_discard(self):
        self._record(EARLY_PLAN_PLANNED)
        fake = FakeSeams(self.folder, changed=["x/a.py"], check_errors=["task-1: broken"])
        self._run(fake)
        self._assert_discarded()

    def test_session_error_during_the_replan_discards(self):
        self._record(EARLY_PLAN_PLANNED)
        fake = FakeSeams(self.folder, changed=["x/a.py"], replan_error=RuntimeError("session died"))
        self._run(fake)
        self._assert_discarded()


class FallbackTest(_RecheckCase):
    def test_failed_record_discards(self):
        self._record(EARLY_PLAN_FAILED)
        fake = FakeSeams(self.folder)
        self._run(fake)
        self._assert_discarded()

    def test_unreadable_record_discards(self):
        with open(os.path.join(self.folder, EARLY_PLAN_FILE), "w", encoding="utf-8") as fh:
            fh.write("{not json")
        fake = FakeSeams(self.folder)
        self._run(fake)
        self._assert_discarded()

    def test_unknown_recorded_commit_discards(self):
        self._record(EARLY_PLAN_PLANNED, commit="unknown")
        fake = FakeSeams(self.folder)
        self._run(fake)
        self._assert_discarded()
        self.assertEqual(fake.sessions, [])


class RealSeamsTest(unittest.TestCase):
    """real_seams on a throwaway git repo: the changed files and the lock pid come from the real repo. Only the checks and the architect
    session are fakes (the session is an agent process, a real boundary)."""

    def setUp(self):
        self.root = tracked_mkdtemp()
        self.a = types.SimpleNamespace(dir=self.root, feature="feat", stage=None)
        cfg = project(self.root)
        self.repo = repo_dir(self.root, cfg)
        self.branch = work_branch(cfg, "feat")
        git(self.repo, "init", "-q")
        git(self.repo, "symbolic-ref", "HEAD", f"refs/heads/{self.branch}")
        self._commit("x/a.py", "one\n")
        self.planned_from = git(self.repo, "rev-parse", "HEAD")
        self._commit("x/a.py", "two\n")
        self.folder = tracked_mkdtemp()
        with open(os.path.join(self.folder, TASKS_FILE), "w", encoding="utf-8") as fh:
            fh.write(TASKS_TEXT)
        for tid, path in (("task-1", "x/a.py"), ("task-2", "y/b.py")):
            with open(os.path.join(self.folder, f"{tid}.md"), "w", encoding="utf-8") as fh:
                fh.write(f"Predicted paths: {path}\n")
        early_plan_state.write_record(
            self.folder,
            early_plan_state.EarlyPlanState(
                planned_from=self.planned_from, digest=early_plan_state.row_digest(ROW), status=EARLY_PLAN_PLANNED, planner_pid=PLANNER
            ),
        )

    def _commit(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", f"edit {rel}")

    def test_foreign_live_plan_lock_does_not_hold_a_dead_planner_record(self):
        dead = subprocess.Popen(["true"])  # the recorded planner: a child that already exited
        dead.wait()
        early_plan_state.write_record(
            self.folder,
            early_plan_state.EarlyPlanState(
                planned_from=self.planned_from, digest=early_plan_state.row_digest(ROW), status=EARLY_PLAN_PLANNING, planner_pid=dead.pid
            ),
        )
        lock = plan_run_lock.lock_path(self.repo)  # another live plan run holds the repo lock: the test process itself
        os.makedirs(os.path.dirname(lock), exist_ok=True)
        with open(lock, "w", encoding="utf-8") as fh:
            fh.write(f"{os.getpid()}\n")
        killed: list[int] = []
        seams = dataclasses.replace(
            early_plan_recheck.real_seams(self.a, lambda _pid: None),
            kill_group=killed.append,
            check=lambda _folder: [],
            timeout=lambda: 0.0,
            sleep=lambda _seconds: None,
        )
        early_plan_recheck.recheck(ROW, self.folder, seams)
        self.assertEqual(killed, [])
        self.assertFalse(early_plan_state.holds_record(self.folder))
        self.assertFalse(os.path.exists(os.path.join(self.folder, TASKS_FILE)))

    def test_real_diff_replans_only_the_task_whose_file_changed(self):
        calls = []
        seams = dataclasses.replace(
            early_plan_recheck.real_seams(self.a, lambda _pid: None),
            check=lambda _folder: [],
            replan=lambda folder, ids, files: calls.append((folder, ids, files)),
        )
        early_plan_recheck.recheck(ROW, self.folder, seams)
        self.assertEqual(calls, [(self.folder, ["task-1"], ["x/a.py"])])
        self.assertFalse(early_plan_state.holds_record(self.folder))
        self.assertTrue(os.path.isfile(os.path.join(self.folder, TASKS_FILE)))
