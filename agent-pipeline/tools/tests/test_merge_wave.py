import itertools
import json
import os
import subprocess
import sys
import unittest
import unittest.mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import merge_wave
from pipeline import gate_record, gate_slots, overload_wait, util, worktree, worktree_marks, worktree_merge, worktree_refresh
from pipeline.configuration import DEV, DONE, EV_REPORT, FAIL, GATE_REUSE_KEY, ORCH_LOG, TEST_TIMEOUT_EXIT, WORK_DIR
from tests.support.gitrepo import fresh_repo
from tests.support.tmpdirs import tracked_mkdtemp

T1, T2 = "task-1", "task-2"  # task ids; asserts use these names, not literals (path-dependent check)


def sh(*cmd):
    subprocess.run(["git", *cmd], check=True, capture_output=True)


class MergeWaveTest(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(f"{self.t}/.work/s")
        self.cfg = {"repo": "main", "branch_work": "dev", "worktrees": True, "gates": [{"name": "t", "cmd": "true"}]}
        self._cfg()
        fresh_repo(self.m, "dev")
        with open(f"{self.m}/f", "w") as f:
            f.write("x")
        sh("-C", self.m, "add", "f")
        sh("-C", self.m, "commit", "-qm", "i")
        for n in ("task-1", "task-2"):
            with open(f"{self.t}/.work/s/{n}.md", "w") as f:
                f.write("Predicted paths: src/x")

    def _cfg(self):
        with open(f"{self.t}/pipeline.json", "w") as f:
            json.dump(self.cfg, f)

    def _job(self, task, name):
        r = worktree.create(self.t, "s", task)
        with open(f"{r['root']}/{name}", "w") as f:
            f.write(task)
        worktree_merge.commit(self.t, "s", task, f"feat(x): add {name}")

    def test_done_merges_tests_and_removes(self):
        self._job("task-1", "a")
        self._job("task-2", "b")
        v, text = merge_wave.run(self.t, "s", ["task-1", "task-2"])
        self.assertEqual(v, "DONE", text)
        self.assertTrue(os.path.isfile(f"{self.m}/a") and os.path.isfile(f"{self.m}/b"))
        self.assertFalse(os.path.exists(f"{self.t}/.wt/s/task-1"))

    def test_task_without_a_job_worktree_is_nothing_to_merge(self):  # a `Type: webtest` task has no dev and no worktree
        self._job("task-1", "a")
        v, text = merge_wave.run(self.t, "s", ["task-1", "task-30"])
        self.assertEqual(v, "DONE", text)
        self.assertTrue(os.path.isfile(f"{self.m}/a"))

    def test_stale_job_branch_is_rebased_before_merge(self):
        self._job("task-1", "a")
        with open(f"{self.m}/c", "w") as f:
            f.write("c")
        sh("-C", self.m, "add", "c")
        sh("-C", self.m, "commit", "-qm", "backlog")
        v, text = merge_wave.run(self.t, "s", ["task-1"])
        self.assertEqual(v, "DONE", text)
        self.assertIn("rebased onto the stage branch", text)

    def test_job_already_on_stage_branch_is_skipped_not_a_conflict(self):
        r = worktree.create(self.t, "s", T1)
        with open(f"{r['root']}/a", "w") as f:
            f.write("task-1")
        worktree_merge.commit(self.t, "s", T1, "feat(x): add a")
        job_sha = subprocess.run(["git", "-C", r["root"], "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        util.append_event(
            os.path.join(self.t, WORK_DIR, "s", ORCH_LOG), {"ev": EV_REPORT, "id": "r1", "task": T1, "role": DEV, "verdict": DONE}
        )  # a commit-less settled job needs its dev DONE report
        sh("-C", self.m, "merge", "--ff-only", job_sha)  # the job's own commit on the stage branch (a cherry-pick kept the sha only within one second)
        with open(f"{self.m}/a", "w") as f:
            f.write("backlog")
        sh("-C", self.m, "add", "a")
        sh("-C", self.m, "commit", "-qm", "later, touches the same file")
        v, text = merge_wave.run(self.t, "s", [T1])
        self.assertEqual(v, "DONE", text)
        self.assertIn("skipped, already on the stage branch", text)
        self.assertNotIn("conflict", text)

    def test_hand_merged_job_is_skipped_not_rebased_into_a_conflict(self):  # settled, but not on the stage branch: only the filter keeps it out of the rebase
        self._job("task-1", "a")
        with open(f"{self.m}/a", "w") as f:
            f.write("backlog")
        sh("-C", self.m, "add", "a")
        sh("-C", self.m, "commit", "-qm", "later, touches the same file")
        worktree_marks.mark_merged(self.t, "s", "task-1")
        v, text = merge_wave.run(self.t, "s", ["task-1"])
        self.assertEqual(v, "DONE", text)
        self.assertIn("skipped, already on the stage branch", text)
        self.assertNotIn("conflict", text)

    def test_real_new_commit_with_a_conflict_still_reports_the_conflict(self):  # decoy: the skip must not hide real conflicts
        self._job("task-1", "a")
        with open(f"{self.m}/a", "w") as f:
            f.write("backlog")
        sh("-C", self.m, "add", "a")
        sh("-C", self.m, "commit", "-qm", "later, touches the same file")
        _, text = merge_wave.run(self.t, "s", ["task-1"])
        self.assertIn("rebase conflicts", text)
        self.assertNotIn("skipped, already on the stage branch", text)

    def test_each_groups_reach_run_all(self):
        os.makedirs(f"{self.m}/w/c1")
        with open(f"{self.m}/w/c1/course.json", "w") as f:
            f.write("{}")
        self.cfg["each"] = [{"glob": "w/*/course.json", "cmd": "true {dir}", "parallel": "js"}]
        self._cfg()
        sh("-C", self.m, "add", "w")
        sh("-C", self.m, "commit", "-qm", "course")
        self._job("task-1", "a")
        seen = []
        real = merge_wave.final_check.run_all
        with unittest.mock.patch.object(merge_wave.final_check, "run_all", side_effect=lambda *a, **kw: seen.append(kw.get("groups")) or real(*a, **kw)):
            v, text = merge_wave.run(self.t, "s", ["task-1"])
        self.assertEqual(v, "DONE", text)
        self.assertEqual(seen, [{"true w/c1": "js"}])

    def test_refresh_stale_reports_nothing_when_current(self):
        self._job("task-1", "a")
        self.assertEqual(worktree_refresh.refresh_stale(self.t, "s", [T1]), ([], {}))

    def test_the_merge_gates_are_logged_per_command(self):
        self._job("task-1", "a")
        self._job("task-2", "b")
        self.cfg["gates"] = [{"name": "t", "cmd": "true"}, {"name": "u", "cmd": "false"}]
        self._cfg()
        merge_wave.run(self.t, "s", ["task-1", "task-2"])
        recs = [r for r in map(json.loads, open(f"{self.t}/.work/s/metrics.jsonl", encoding="utf-8")) if r["ev"] == "gate_cmd"]
        self.assertEqual(
            [(r["ev"], r["kind"], r["task"], r["gate"], r["rc"]) for r in recs],
            [("gate_cmd", "merge", f"{T1},{T2}", "t", 0), ("gate_cmd", "merge", f"{T1},{T2}", "u", 1)],
        )

    def test_the_merge_report_times_each_step_on_green(self):
        self._job("task-1", "a")
        with unittest.mock.patch.object(merge_wave, "CLOCK", side_effect=itertools.count(0, 2)):
            v, text = merge_wave.run(self.t, "s", [T1])
        self.assertEqual(v, "DONE", text)
        self.assertRegex(text, r"(?m)^squash merges: 2\.0s$")
        self.assertRegex(text, r"(?m)^gate slot wait: 2\.0s$")
        self.assertRegex(text, r"(?m)^gate t: \d+\.\d+s$")
        self.assertRegex(text, r"(?m)^ci drift check: 2\.0s$")

    def test_the_merge_report_times_each_step_on_red(self):
        self._job("task-1", "a")
        self.cfg["gates"] = [{"name": "t", "cmd": "false"}]
        self._cfg()
        with unittest.mock.patch.object(merge_wave, "CLOCK", side_effect=itertools.count(0, 2)):
            v, text = merge_wave.run(self.t, "s", [T1])
        self.assertEqual(v, "FAIL", text)
        self.assertRegex(text, r"(?m)^squash merges: 2\.0s$")
        self.assertRegex(text, r"(?m)^gate slot wait: 2\.0s$")
        self.assertRegex(text, r"(?m)^gate t: \d+\.\d+s$")

    def test_red_tests_remove_merged_branches_and_rerun_is_idempotent(self):
        self._job("task-1", "a")
        self.cfg["gates"] = [{"name": "t", "cmd": "false"}]
        self._cfg()
        v, text = merge_wave.run(self.t, "s", ["task-1"])
        self.assertEqual(v, "FAIL", text)
        self.assertIn(f"{T1}: removed (its content is in the stage branch)", text)
        self.assertFalse(os.path.isdir(f"{self.t}/.wt/s/task-1"))  # the work is on the stage branch: nothing left to block the driver
        self.assertTrue(os.path.isfile(f"{self.m}/a"))
        self.cfg["gates"] = [{"name": "t", "cmd": "true"}]
        self._cfg()
        self.assertEqual(merge_wave.run(self.t, "s", [T1])[0], "DONE")

    def _one_slot(self):
        """Gate slots: one slot in a temp folder of this test (the default folder is not touched); -> the folder."""
        d = f"{self.t}/slots"
        os.makedirs(d)
        self.cfg["gate_slots"] = 1
        self._cfg()
        p = unittest.mock.patch.object(gate_slots, "slot_dir", return_value=d)
        p.start()
        self.addCleanup(p.stop)
        return d

    def _assert_slot_free(self, d):
        fd = gate_slots._try_slot(f"{d}/slot-0")
        if fd is None:
            self.fail("the merge gate still holds the slot")
        os.close(fd)

    def test_the_merge_gate_holds_a_slot_while_it_runs(self):
        d = self._one_slot()
        self._job(T1, "a")
        seen = []

        def runner(argv, **_):
            fd = gate_slots._try_slot(f"{d}/slot-0")  # the only slot is held by the gate: no second holder
            seen.append(fd is None)
            if fd is not None:
                os.close(fd)
            return subprocess.CompletedProcess(argv, 0, "", "")

        self.assertEqual(merge_wave.run(self.t, "s", [T1], runner=runner)[0], DONE)
        self.assertEqual(seen, [True])
        self._assert_slot_free(d)

    def test_a_red_gate_releases_the_slot(self):
        d = self._one_slot()
        self._job(T1, "a")
        self.cfg["gates"] = [{"name": "t", "cmd": "false"}]
        self._cfg()
        self.assertEqual(merge_wave.run(self.t, "s", [T1])[0], "FAIL")
        self._assert_slot_free(d)

    def test_an_exception_in_the_merge_gate_releases_the_slot(self):
        d = self._one_slot()
        self._job(T1, "a")

        def runner(argv, **_):
            raise RuntimeError(f"gate runner broke: {argv[0]}")

        with self.assertRaises(RuntimeError):
            merge_wave.run(self.t, "s", [T1], runner=runner)
        self._assert_slot_free(d)

    def test_a_gate_run_never_waits_on_the_slot_it_holds(self):
        self._one_slot()
        self._job(T1, "a")
        takes = []
        real_take = gate_slots._take

        def take(paths):
            fd = real_take(paths)
            takes.append(fd is not None)
            if fd is None:  # the one slot is ours: a nested acquire would wait forever, so fail instead
                raise AssertionError("a gate waited on the slot it holds")
            return fd

        with unittest.mock.patch.object(gate_slots, "_take", side_effect=take):
            v, text = merge_wave.run(self.t, "s", [T1], runner=self._gate_runner([], False))
        self.assertEqual(v, DONE, text)
        self.assertEqual(takes, [True])

    def _gate_runner(self, calls, record):
        """Fake gate runner: logs each argv; with RECORD it also writes a green qrun record (as qrun would) for `true`."""

        def runner(argv, **_):
            calls.append(argv)
            if record:
                gate_record.record(self.m, ["true"], 0)
            return subprocess.CompletedProcess(argv, 0, "", "")

        return runner

    def _merge_then_rerun(self, after=None):
        """Merge task-1 with a recording runner, then rerun the gates (no task left) after AFTER(); -> (calls of the rerun, text)."""
        self._job("task-1", "a")
        self.assertEqual(merge_wave.run(self.t, "s", [T1], runner=self._gate_runner([], True))[0], "DONE")
        if after:
            after()
        calls: list[list[str]] = []
        v, text = merge_wave.run(self.t, "s", ["task-1"], runner=self._gate_runner(calls, False))
        self.assertEqual(v, "DONE", text)
        return calls, text

    def test_a_passed_gate_on_the_same_tree_and_base_is_skipped(self):
        calls, text = self._merge_then_rerun()
        self.assertEqual(calls, [])
        self.assertRegex(text, r"gate t: skipped, identical passed tree [0-9a-f]{40}, record \S+gate-runs\.jsonl passed at \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ")
        recs = [r for r in map(json.loads, open(f"{self.t}/.work/s/metrics.jsonl", encoding="utf-8")) if r["ev"] == "gate_cmd"]
        self.assertEqual([(r["kind"], r["gate"], r["rc"], r["seconds"], r["skipped"]) for r in recs][-1], ("merge", "t", 0, 0, True))

    def test_a_different_tree_runs_the_gate_again(self):
        def dirty():
            with open(f"{self.m}/z", "w") as f:
                f.write("z")

        calls, text = self._merge_then_rerun(dirty)
        self.assertEqual(len(calls), 1)
        self.assertNotIn("skipped, identical passed tree", text)

    def test_a_different_base_with_the_same_tree_skips_the_gate(self):
        # the base is not compared: a new HEAD on an identical tree was already tested
        calls, text = self._merge_then_rerun(lambda: sh("-C", self.m, "commit", "--allow-empty", "-qm", "empty"))
        self.assertEqual(len(calls), 0)
        self.assertIn("skipped, identical passed tree", text)

    def test_gate_reuse_off_reruns_a_passed_gate(self):
        def reuse_off():
            self.cfg[GATE_REUSE_KEY] = False
            self._cfg()

        calls, text = self._merge_then_rerun(reuse_off)
        self.assertEqual(len(calls), 1)
        self.assertNotIn("skipped, identical passed tree", text)

    def _warn_run(self, cmd, ok):
        self._job("task-1", "a")
        self.cfg["gates"] = [{"name": "val", "cmd": cmd}]
        self.cfg["gate_warn_ok"] = ok
        self._cfg()
        return merge_wave.run(self.t, "s", ["task-1"])

    def test_gate_warn_ok_accepts_a_warning_gate_of_that_stage_only(self):
        cmd = "echo 'WARNING: x'; exit 1"
        self.assertEqual(self._warn_run(cmd, {"other": ["val"]})[0], "FAIL")
        self.cfg["gate_warn_ok"] = {"s": ["val"]}
        self._cfg()
        v, text = merge_wave.run(self.t, "s", ["task-1"])
        self.assertEqual(v, "DONE", text)
        self.assertIn("gate val: red, accepted", text)
        self.assertIn("WARNING: x", text)

    def test_gate_warn_ok_refuses_plain_failure_star_and_bad_exit(self):
        self.assertEqual(self._warn_run("false", {"s": ["val"]})[0], "FAIL")
        self.cfg["gate_warn_ok"] = {"*": ["val"]}
        self.cfg["gates"] = [{"name": "val", "cmd": "echo warning; exit 1"}]
        self._cfg()
        v, text = merge_wave.run(self.t, "s", ["task-1"])
        self.assertEqual(v, "FAIL", text)
        self.assertIn("ignored", text)
        self.cfg["gates"] = [{"name": "val", "cmd": "echo warning; exit 127"}]
        self.cfg["gate_warn_ok"] = {"s": ["val"]}
        self._cfg()
        self.assertEqual(merge_wave.run(self.t, "s", [T1])[0], "FAIL")

    def test_gate_warn_ok_explicit_exit_code_and_same_cmd_gates(self):
        self._job("task-1", "a")
        self.cfg["gates"] = [{"name": "a", "cmd": "exit 3"}, {"name": "b", "cmd": "exit 3"}]
        self.cfg["gate_warn_ok"] = {"s": [{"name": "a", "exit": [3]}]}
        self._cfg()
        v, text = merge_wave.run(self.t, "s", ["task-1"])
        self.assertEqual(v, "FAIL", text)
        self.assertIn("gate a: red, accepted", text)
        self.assertNotIn("gate b: red, accepted", text)

    def test_is_merged_needs_the_tree_in_the_work_branch(self):
        self._job("task-1", "g")
        self.assertFalse(worktree_marks.is_merged(self.t, "s", "task-1"))
        worktree_marks.mark_merged(self.t, "s", "task-1")
        self.assertFalse(worktree_marks.is_merged(self.t, "s", "task-1"))  # a marker alone is not trusted
        os.remove(os.path.join(f"{self.t}/.wt/s/task-1", ".merged"))  # merge skips a marked task
        worktree_merge.merge(self.t, "s", "task-1")
        self.assertTrue(worktree_marks.is_merged(self.t, "s", "task-1"))

    def test_conflict_fails_and_dirty_main_blocks(self):
        self._job("task-1", "f")
        with open(f"{self.m}/f", "w") as f:
            f.write("main")
        sh("-C", self.m, "commit", "-qam", "main side")
        self.assertEqual(merge_wave.run(self.t, "s", [T1])[0], "FAIL")
        with open(f"{self.m}/f", "w") as f:
            f.write("dirty")
        self.assertEqual(merge_wave.run(self.t, "s", [T1])[0], "BLOCKED")

    def test_rerun_after_a_timed_out_merge_gate_is_done(self):
        self._job("task-1", "a")
        self._job("task-2", "b")
        self.cfg["gates"] = [{"name": "t", "cmd": f"sh -c 'exit {TEST_TIMEOUT_EXIT}'"}]
        self._cfg()
        v, text = merge_wave.run(self.t, "s", ["task-1", "task-2"])
        self.assertTrue(v == FAIL and overload_wait.only_timeouts(f"VERDICT: {v}\n{text}"), text)
        self.cfg["gates"] = [{"name": "t", "cmd": "true"}]
        self._cfg()
        v, text = merge_wave.run(self.t, "s", ["task-1", "task-2"])
        self.assertEqual(v, DONE, text)


if __name__ == "__main__":
    unittest.main()
