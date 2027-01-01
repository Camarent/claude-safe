import json
import os
import subprocess
import sys
import unittest
import unittest.mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import merge_wave
from pipeline import worktree, worktree_marks, worktree_merge
from pipeline.configuration import MERGE_RED_MARK
from tests.support.tmpdirs import tracked_mkdtemp

T1, T2 = "task-1", "task-2"


def sh(*cmd):
    subprocess.run(["git", *cmd], check=True, capture_output=True)


class MergedTestsRerunTest(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(self.m)
        os.makedirs(f"{self.t}/.work/s")
        with open(f"{self.t}/pipeline.local.json", "w") as f:
            json.dump({"repo": "main", "branch_work": "dev", "worktrees": True, "gates": [{"name": "t", "cmd": "true"}]}, f)
        sh("-C", self.m, "init", "-q", "-b", "dev")
        with open(f"{self.m}/f", "w") as f:
            f.write("x")
        sh("-C", self.m, "add", "f")
        sh("-C", self.m, "commit", "-qm", "i")

    def _briefs(self, lines1, lines2):
        for task, lines in ((T1, lines1), (T2, lines2)):
            with open(f"{self.t}/.work/s/{task}.md", "w") as f:
                f.write("Predicted paths: src/x\n" + "".join(f"Test: {c}\n" for c in lines))

    def _job(self, task, name):
        r = worktree.create(self.t, "s", task)
        with open(f"{r['root']}/{name}", "w") as f:
            f.write(task)
        worktree_merge.commit(self.t, "s", task, f"feat(x): add {name}")

    def _runner(self, calls, red=()):
        """Fake runner: logs the program name of each call; the programs in RED exit 1, the rest 0."""

        def runner(argv, **_):
            calls.append(argv[0])
            return subprocess.CompletedProcess(argv, 1 if argv[0] in red else 0, "out", "")

        return runner

    def test_two_merged_tasks_run_their_test_lines_once_each_in_brief_order(self):
        self._briefs(["check-one", "check-both"], ["check-both", "check-two"])
        self._job(T1, "a")
        self._job(T2, "b")
        calls: list[str] = []
        v, text = merge_wave.run(self.t, "s", [T1, T2], runner=self._runner(calls))
        self.assertEqual(v, "DONE", text)
        self.assertEqual([c for c in calls if c.startswith("check-")], ["check-one", "check-both", "check-two"])

    def test_red_merged_test_line_fails_and_removes_the_merged_branches(self):
        self._briefs(["check-one"], ["check-two"])
        self._job(T1, "a")
        self._job(T2, "b")
        v, text = merge_wave.run(self.t, "s", [T1, T2], runner=self._runner([], red={"check-two"}))
        self.assertEqual(v, "FAIL", text)
        self.assertIn(MERGE_RED_MARK, text)
        self.assertIn("check-two", text)
        self.assertIn(f"{T1}: removed", text)
        self.assertIn(f"{T2}: removed", text)
        self.assertFalse(os.path.exists(f"{self.t}/.wt/s/task-1"))
        self.assertFalse(os.path.exists(f"{self.t}/.wt/s/task-2"))

    def test_rerun_after_a_settled_task_still_runs_every_merged_test_line(self):
        self._briefs(["check-one"], ["check-two"])
        self._job(T1, "a")
        first = merge_wave.run(self.t, "s", [T1], runner=self._runner([]))  # T1 alone: merged and settled, no extra line
        self.assertEqual(first[0], "DONE", first[1])
        self._job(T2, "b")
        calls: list[str] = []
        v, text = merge_wave.run(self.t, "s", [T1, T2], runner=self._runner(calls, red={"check-two"}))
        self.assertEqual(v, "FAIL", text)
        self.assertIn(MERGE_RED_MARK, text)
        self.assertIn("check-one", calls)  # the settled task's line runs on the merged tree too

    def test_backlog_call_with_one_task_runs_the_line_of_the_task_merged_earlier(self):
        self._briefs(["check-one"], ["check-two"])
        self._job(T1, "a")
        first = merge_wave.run(self.t, "s", [T1], runner=self._runner([]))  # T1 alone: merged, its worktree is removed
        self.assertEqual(first[0], "DONE", first[1])
        self._job(T2, "a")  # the file of T1
        calls: list[str] = []
        v, text = merge_wave.run(self.t, "s", [T2], runner=self._runner(calls, red={"check-two"}))
        self.assertEqual(v, "FAIL", text)
        self.assertIn(MERGE_RED_MARK, text)
        self.assertIn("check-one", calls)  # T1 is no longer on the stage, but its merge is recorded: the pair check still runs

    def test_corrupt_merged_task_record_blocks_with_a_verdict(self):
        self._briefs(["check-one"], ["check-two"])
        self._job(T1, "a")
        with open(worktree_marks.merged_log(self.t, "s"), "w") as f:
            f.write("{")  # not JSON: the merge cannot record its task
        v, text = merge_wave.run(self.t, "s", [T1], runner=self._runner([]))
        self.assertEqual(v, "BLOCKED", text)
        self.assertIn("unreadable", text)

    def test_valid_json_that_is_not_a_list_of_names_blocks_with_a_verdict(self):
        self._briefs(["check-one"], ["check-two"])
        self._job(T1, "a")
        for record in ("{}", '"x"'):
            with self.subTest(record=record):
                with open(worktree_marks.merged_log(self.t, "s"), "w") as f:
                    f.write(record)  # parses, but is not a list of task names
                v, text = merge_wave.run(self.t, "s", [T1], runner=self._runner([]))
                self.assertEqual(v, "BLOCKED", text)
                self.assertIn("unreadable", text)

    def test_test_line_that_times_out_blocks_and_keeps_the_worktrees(self):
        self._briefs(["check-one"], ["check-two"])
        self._job(T1, "a")
        self._job(T2, "b")

        def runner(argv, **_):
            if argv[0] == "check-two":
                raise subprocess.TimeoutExpired(argv, 1)
            return subprocess.CompletedProcess(argv, 0, "out", "")

        v, text = merge_wave.run(self.t, "s", [T1, T2], runner=runner)
        self.assertEqual(v, "BLOCKED", text)
        self.assertNotIn(MERGE_RED_MARK, text)
        self.assertIn("check-two", text)
        self.assertTrue(os.path.exists(f"{self.t}/.wt/s/task-1"))
        self.assertTrue(os.path.exists(f"{self.t}/.wt/s/task-2"))

    def test_single_merged_task_runs_no_extra_test_line(self):
        self._briefs(["check-one"], ["check-two"])
        self._job(T1, "a")
        calls: list[str] = []
        v, text = merge_wave.run(self.t, "s", [T1], runner=self._runner(calls))
        self.assertEqual(v, "DONE", text)
        self.assertNotIn("check-one", calls)

    def test_no_test_lines_runs_nothing_extra(self):
        self._briefs([], [])
        self._job(T1, "a")
        self._job(T2, "b")
        real = merge_wave.testrun.run_merged_lines
        with unittest.mock.patch.object(merge_wave.testrun, "run_merged_lines", side_effect=real) as spy:
            v, text = merge_wave.run(self.t, "s", [T1, T2], runner=self._runner([]))
        self.assertEqual(v, "DONE", text)
        self.assertEqual(spy.call_count, 0)
