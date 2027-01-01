"""The merge gate records whether a red command is red on the task trees too (task_tree.red_on_tasks), and the red steps without a gate command."""

import argparse
import json
import os
import subprocess
import sys
import unittest
import unittest.mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import merge_wave
from audit import final_check
from pipeline import gate_record, task_tree, worktree, worktree_merge
from pipeline.configuration import FAIL, METRICS_LOG, WORK_DIR
from tests.support.gitrepo import fresh_repo
from tests.support.tmpdirs import tracked_mkdtemp

T1 = "task-1"
BAD_RCS = final_check.WARN_BAD_RC
CI_WORKFLOW = "jobs:\n  b:\n    steps:\n      - run: make build\n"  # `make build` is no gate: ci drift


def sh(*cmd):
    subprocess.run(["git", *cmd], check=True, capture_output=True)


class _Repo(unittest.TestCase):
    """A main checkout on `dev` with one file, and the stage `s` folder; the job worktree of T1 is made by _job."""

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
        with open(f"{self.t}/.work/s/{T1}.md", "w") as f:
            f.write("Predicted paths: src/x")

    def _cfg(self):
        with open(f"{self.t}/pipeline.local.json", "w") as f:
            json.dump(self.cfg, f)

    def _job(self, task=T1, name="a"):
        r = worktree.create(self.t, "s", task)
        with open(f"{r['root']}/{name}", "w") as f:
            f.write(task)
        worktree_merge.commit(self.t, "s", task, f"feat(x): add {name}")
        return r["root"]

    def _ignore_cache(self):
        with open(f"{self.m}/.gitignore", "w", encoding="utf-8") as f:
            f.write("*.cache\n")
        sh("-C", self.m, "add", ".gitignore")
        sh("-C", self.m, "commit", "-qm", "ignore")

    def _records(self):
        path = os.path.join(self.t, WORK_DIR, "s", METRICS_LOG)
        with open(path, encoding="utf-8") as f:
            return [r for r in map(json.loads, f) if r["ev"] == "gate_cmd"]


class TaskTreeMergeTest(_Repo):
    def _gate(self, cmd):
        self.cfg["gates"] = [{"name": "t", "cmd": cmd}]
        self._cfg()

    def test_red_on_the_task_tree_is_recorded_as_task_red(self):
        self._job()
        self._gate('echo "check failed"; exit 1')  # the same failure text in the main checkout and the task tree
        v, _text = merge_wave.run(self.t, "s", [T1])
        self.assertEqual(v, FAIL)
        self.assertEqual([(r["gate"], r["rc"], r.get("task_red")) for r in self._records()], [("t", 1, True)])

    def test_red_only_after_the_merge_is_recorded_as_not_task_red(self):
        self._job()
        self._gate('case "$PWD" in *task-1*) exit 0;; *) exit 1;; esac')  # green in the task tree, red in the main checkout
        v, _text = merge_wave.run(self.t, "s", [T1])
        self.assertEqual(v, FAIL)
        self.assertEqual([(r["gate"], r["rc"], r.get("task_red")) for r in self._records()], [("t", 1, False)])

    def test_a_green_merge_runs_each_gate_once_and_records_no_task_red(self):
        self._job()
        self._gate(f"echo g >> {self.t}/runs.txt")
        v, _text = merge_wave.run(self.t, "s", [T1])
        self.assertEqual(v, "DONE")
        with open(f"{self.t}/runs.txt", encoding="utf-8") as f:
            self.assertEqual(f.read().count("g"), 1)
        self.assertEqual([("task_red" in r) for r in self._records()], [False])

    def test_a_timed_out_task_tree_run_gives_no_task_red_key(self):
        self._job()
        self._gate("false")

        def runner(args, **kw):  # the main checkout is red, the task tree times out
            return subprocess.CompletedProcess(args, 1 if kw["cwd"] == self.m else 124, "", "")

        v, _text = merge_wave.run(self.t, "s", [T1], runner=runner)
        self.assertEqual(v, FAIL)
        self.assertEqual([("task_red" in r) for r in self._records()], [False])

    def test_a_red_gate_that_writes_an_untracked_file_still_removes_the_merged_job(self):
        self._job()
        self._gate("echo x > junk && false")
        v, text = merge_wave.run(self.t, "s", [T1])
        self.assertEqual(v, FAIL, text)
        self.assertIn(f"{T1}: removed (its content is in the stage branch)", text)
        self.assertFalse(os.path.isdir(f"{self.t}/.wt/s/{T1}"))

    def test_a_red_merge_with_an_unreadable_ignored_file_in_the_job_tree_still_answers_fail(self):
        self._ignore_cache()
        root = self._job()
        os.makedirs(f"{root}/data")
        locked = f"{root}/data/locked.cache"
        with open(locked, "w", encoding="utf-8") as f:
            f.write("x")
        os.chmod(locked, 0)  # the merge removes the job worktree with this file in it
        self._gate('echo "check failed"; exit 1')  # the same failure text in both trees: task_red True
        v, text = merge_wave.run(self.t, "s", [T1])
        self.assertEqual(v, FAIL, text)
        self.assertEqual([(r["gate"], r["rc"], r.get("task_red")) for r in self._records()], [("t", 1, True)])
        self.assertFalse(os.path.isdir(f"{self.t}/.wt/s/{T1}"))

    def test_red_test_lines_are_recorded_as_a_red_step(self):  # the merged Test lines run from two merged tasks on
        self._job()
        self._job("task-2", "b")
        with open(f"{self.t}/.work/s/{T1}.md", "w") as f:
            f.write("Predicted paths: a\nTest: false")
        with open(f"{self.t}/.work/s/task-2.md", "w") as f:
            f.write("Predicted paths: b")
        v, _text = merge_wave.run(self.t, "s", [T1, "task-2"])
        self.assertEqual(v, FAIL)
        self.assertEqual([(r["gate"], r["rc"], r["kind"]) for r in self._records() if r["gate"] == "test lines"], [("test lines", 1, "merge")])

    def test_red_ci_drift_is_recorded_as_a_red_step(self):
        os.makedirs(f"{self.m}/.github/workflows", exist_ok=True)
        with open(f"{self.m}/.github/workflows/ci.yml", "w", encoding="utf-8") as f:
            f.write(CI_WORKFLOW)
        sh("-C", self.m, "add", ".github")
        sh("-C", self.m, "commit", "-qm", "ci")
        self._job()
        v, _text = merge_wave.run(self.t, "s", [T1])
        self.assertEqual(v, FAIL)
        self.assertEqual([(r["gate"], r["rc"]) for r in self._records() if r["gate"] == "ci drift"], [("ci drift", 1)])

    def _ignored_in_main(self, name):
        """An ignored file NAME that only the main checkout has."""
        with open(f"{self.m}/.gitignore", "w", encoding="utf-8") as f:
            f.write(f"{name}\n")
        sh("-C", self.m, "add", ".gitignore")
        sh("-C", self.m, "commit", "-qm", "ignore")
        with open(f"{self.m}/{name}", "w", encoding="utf-8") as f:
            f.write("dep")

    def test_the_task_tree_rerun_writes_no_green_record_so_the_next_merge_runs_the_red_gate(self):
        self._ignored_in_main("local.db")
        self._job()
        self._gate("test ! -f local.db")  # red in the main checkout, green in the job worktree
        grown = []
        real_red_on_tasks = task_tree.red_on_tasks

        def counted(*args, **kw):  # the gate-run log lines written while the task trees run
            before = self._gate_run_lines()
            out = real_red_on_tasks(*args, **kw)
            grown.append(self._gate_run_lines() - before)
            return out

        with unittest.mock.patch.object(task_tree, "red_on_tasks", side_effect=counted):
            v, text = merge_wave.run(self.t, "s", [T1])
        self.assertEqual(v, FAIL, text)
        self.assertEqual(grown, [0])
        v, text = merge_wave.run(self.t, "s", [T1])  # nothing changed: a green task-tree record would skip the gate here
        self.assertEqual(v, FAIL, text)
        self.assertNotIn("skipped, identical passed tree", text)

    def test_a_task_tree_red_for_another_reason_than_the_merge_is_not_task_red(self):
        self._ignored_in_main("dep.cache")
        self._job()
        self._gate('if [ -f dep.cache ]; then echo "main: check failed"; else echo "need dep.cache"; fi; exit 1')
        v, text = merge_wave.run(self.t, "s", [T1])
        self.assertEqual(v, FAIL, text)
        self.assertEqual([(r["gate"], r["rc"], r.get("task_red")) for r in self._records()], [("t", 1, False)])

    def test_two_tasks_each_with_its_own_fault_in_one_check_are_task_red(self):
        self._job()
        self._job("task-2", "b")
        self._gate('for f in a b; do [ -f $f ] && echo "$f failed (81$$ms)"; done; exit 1')  # the merge shows both faults, each task tree one
        v, text = merge_wave.run(self.t, "s", [T1, "task-2"])
        self.assertEqual(v, FAIL, text)
        self.assertEqual([r.get("task_red") for r in self._records()], [True])

    def test_a_silent_red_gate_missing_a_dependency_in_the_job_tree_is_not_task_red(self):
        self._ignored_in_main("dep.cache")
        self._job()
        self._gate("test -f dep.cache || exit 1; exit 1")  # red in both trees; in the job tree only because dep.cache is missing
        v, text = merge_wave.run(self.t, "s", [T1])
        self.assertEqual(v, FAIL, text)
        self.assertEqual([(r["gate"], r["rc"], r.get("task_red")) for r in self._records()], [("t", 1, False)])

    def _gate_run_lines(self):
        """The line count of the gate-run log of the main checkout (shared by its worktrees); 0 when nothing is written yet."""
        path = os.path.join(self.m, ".git", gate_record.RECORD_FILE)
        if not os.path.exists(path):
            return 0
        with open(path, encoding="utf-8") as f:
            return len(f.readlines())


class TaskTreeUnitTest(_Repo):
    def test_failure_signature_drops_paths_timings_and_pids(self):
        main = f"FAILED {self.m}/t.py::a in 0.52s\npid 123 killed\ntimed out after 9s\nassert 1 == 2\n"
        tree = f"FAILED {self.t}/.wt/s/task-1/t.py::a in 3.1s\nassert 1 == 2\n"
        self.assertEqual(task_tree.failure_signature(main), task_tree.failure_signature(tree))
        self.assertNotEqual(task_tree.failure_signature(main), task_tree.failure_signature("assert 2 == 1\n"))

    def _run_in(self, calls, rc=1):
        def run_in(root, cmds):
            calls.append(root)
            return [(c, rc, 0, "") for c in cmds]

        return run_in

    def test_a_task_without_a_job_worktree_is_not_run(self):
        calls: list[str] = []
        self.assertEqual(task_tree.red_on_tasks(self.t, "s", ["task-30"], ["false"], self._run_in(calls), BAD_RCS), {})
        self.assertEqual(calls, [])

    def test_a_timed_out_or_unrunnable_task_run_gives_no_key(self):
        self._job()
        for rc in BAD_RCS:
            with self.subTest(rc=rc):
                calls: list[str] = []
                self.assertEqual(task_tree.red_on_tasks(self.t, "s", [T1], ["false"], self._run_in(calls, rc), BAD_RCS), {})

    def test_a_dirty_job_worktree_is_not_run_in_nor_touched(self):
        root = self._job()
        with open(f"{root}/dirty", "w", encoding="utf-8") as f:
            f.write("mine")
        calls: list[str] = []
        self.assertEqual(task_tree.red_on_tasks(self.t, "s", [T1], ["false"], self._run_in(calls), BAD_RCS), {})
        self.assertEqual(calls, [])
        with open(f"{root}/dirty", encoding="utf-8") as f:
            self.assertEqual(f.read(), "mine")

    def test_what_the_run_wrote_is_removed_and_tracked_changes_are_undone(self):
        root = self._job()

        def run_in(r, cmds):
            with open(f"{r}/junk", "w", encoding="utf-8") as f:
                f.write("x")
            with open(f"{r}/a", "w", encoding="utf-8") as f:
                f.write("changed")
            return [(c, 1, 0, "") for c in cmds]

        self.assertEqual(task_tree.red_on_tasks(self.t, "s", [T1], ["false"], run_in, BAD_RCS), {"false": (True, "")})
        self.assertFalse(os.path.exists(f"{root}/junk"))
        with open(f"{root}/a", encoding="utf-8") as f:
            self.assertEqual(f.read(), T1)

    def test_what_the_run_wrote_ignored_is_removed_and_what_was_there_stays(self):
        with open(f"{self.m}/.gitignore", "w", encoding="utf-8") as f:
            f.write("*.cache\n")
        sh("-C", self.m, "add", ".gitignore")
        sh("-C", self.m, "commit", "-qm", "ignore")
        root = self._job()
        with open(f"{root}/old.cache", "w", encoding="utf-8") as f:
            f.write("before")

        def run_in(r, cmds):
            os.makedirs(f"{r}/sub")
            with open(f"{r}/sub/new.cache", "w", encoding="utf-8") as f:
                f.write("x")
            return [(c, 1, 0, "") for c in cmds]

        self.assertEqual(task_tree.red_on_tasks(self.t, "s", [T1], ["false"], run_in, BAD_RCS), {"false": (True, "")})
        self.assertFalse(os.path.exists(f"{root}/sub"))
        with open(f"{root}/old.cache", encoding="utf-8") as f:
            self.assertEqual(f.read(), "before")

    def test_an_ignored_file_the_run_overwrites_gets_its_old_bytes_back(self):
        with open(f"{self.m}/.gitignore", "w", encoding="utf-8") as f:
            f.write("*.cache\n")
        sh("-C", self.m, "add", ".gitignore")
        sh("-C", self.m, "commit", "-qm", "ignore")
        root = self._job()
        with open(f"{root}/old.cache", "w", encoding="utf-8") as f:
            f.write("before")

        def run_in(r, cmds):
            with open(f"{r}/old.cache", "w", encoding="utf-8") as f:
                f.write("after")
            return [(c, 1, 0, "") for c in cmds]

        self.assertEqual(task_tree.red_on_tasks(self.t, "s", [T1], ["false"], run_in, BAD_RCS), {"false": (True, "")})
        with open(f"{root}/old.cache", encoding="utf-8") as f:
            self.assertEqual(f.read(), "before")

    def test_an_ignored_file_the_run_deletes_is_put_back_with_its_old_bytes(self):
        with open(f"{self.m}/.gitignore", "w", encoding="utf-8") as f:
            f.write("*.cache\n")
        sh("-C", self.m, "add", ".gitignore")
        sh("-C", self.m, "commit", "-qm", "ignore")
        root = self._job()
        with open(f"{root}/old.cache", "w", encoding="utf-8") as f:
            f.write("before")

        def run_in(r, cmds):
            os.remove(f"{r}/old.cache")
            return [(c, 1, 0, "") for c in cmds]

        self.assertEqual(task_tree.red_on_tasks(self.t, "s", [T1], ["false"], run_in, BAD_RCS), {"false": (True, "")})
        with open(f"{root}/old.cache", encoding="utf-8") as f:
            self.assertEqual(f.read(), "before")

    def test_a_directory_replacing_an_ignored_file_leaves_the_task_unchecked_and_restores_the_rest(self):
        with open(f"{self.m}/.gitignore", "w", encoding="utf-8") as f:
            f.write("*.cache\n")
        sh("-C", self.m, "add", ".gitignore")
        sh("-C", self.m, "commit", "-qm", "ignore")
        root = self._job()
        for name in ("old.cache", "other.cache"):
            with open(f"{root}/{name}", "w", encoding="utf-8") as f:
                f.write("before")

        def run_in(r, cmds):
            os.remove(f"{r}/old.cache")
            os.mkdir(f"{r}/old.cache")  # an empty directory: git lists no ignored file under it
            with open(f"{r}/other.cache", "w", encoding="utf-8") as f:
                f.write("after")
            return [(c, 1, 0, "") for c in cmds]

        self.assertEqual(task_tree.red_on_tasks(self.t, "s", [T1], ["false"], run_in, BAD_RCS), {})
        with open(f"{root}/other.cache", encoding="utf-8") as f:
            self.assertEqual(f.read(), "before")

    def test_ignored_files_with_non_ascii_names_are_removed_and_restored_exactly(self):
        self._ignore_cache()
        root = self._job()
        with open(f"{root}/naïve.cache", "w", encoding="utf-8") as f:
            f.write("before")

        def run_in(r, cmds):
            with open(f"{r}/naïve.cache", "w", encoding="utf-8") as f:
                f.write("after")
            with open(f"{r}/ñandú.cache", "w", encoding="utf-8") as f:
                f.write("x")
            return [(c, 1, 0, "") for c in cmds]

        self.assertEqual(task_tree.red_on_tasks(self.t, "s", [T1], ["false"], run_in, BAD_RCS), {"false": (True, "")})
        self.assertFalse(os.path.exists(f"{root}/ñandú.cache"))
        with open(f"{root}/naïve.cache", encoding="utf-8") as f:
            self.assertEqual(f.read(), "before")

    def test_an_os_error_in_the_task_tree_run_leaves_that_task_unchecked(self):
        self._job()

        def run_in(r, cmds):
            raise OSError("disk full")

        self.assertEqual(task_tree.red_on_tasks(self.t, "s", [T1], ["false"], run_in, BAD_RCS), {})

    def test_a_task_tree_with_ignored_files_over_the_snapshot_cap_is_not_run(self):
        self._ignore_cache()
        root = self._job()
        with open(f"{root}/big.cache", "w", encoding="utf-8") as f:
            f.write("0123456789")
        calls: list[str] = []
        with unittest.mock.patch.object(task_tree, "SNAPSHOT_MAX_BYTES", 4):
            self.assertEqual(task_tree.red_on_tasks(self.t, "s", [T1], ["false"], self._run_in(calls), BAD_RCS), {})
        self.assertEqual(calls, [])
        with open(f"{root}/big.cache", encoding="utf-8") as f:
            self.assertEqual(f.read(), "0123456789")

    def test_a_task_tree_with_more_ignored_files_than_the_snapshot_cap_is_not_run(self):
        self._ignore_cache()
        root = self._job()
        for name in ("a.cache", "b.cache"):
            with open(f"{root}/{name}", "w", encoding="utf-8") as f:
                f.write("x")
        calls: list[str] = []
        with unittest.mock.patch.object(task_tree, "SNAPSHOT_MAX_FILES", 1):
            self.assertEqual(task_tree.red_on_tasks(self.t, "s", [T1], ["false"], self._run_in(calls), BAD_RCS), {})
        self.assertEqual(calls, [])

    def test_log_gate_cmds_writes_task_red_only_when_given(self):
        path = f"{self.t}/metrics.jsonl"
        final_check.log_gate_cmds(path, "merge", [("c", 1, 0, "")], {}, marks=final_check.marks_of(task_red={"c": True}))
        final_check.log_gate_cmds(path, "merge", [("d", 1, 0, "")], {})
        with open(path, encoding="utf-8") as f:
            first, second = map(json.loads, f)
        self.assertIs(first["task_red"], True)
        self.assertNotIn("task_red", second)


class RedStepFinalTest(_Repo):
    def test_a_ci_fail_with_a_stage_is_recorded_as_a_red_ci_step(self):
        a = argparse.Namespace(ci="pr", dir=self.t, stage="s", gates_only=False, lines_only=False)
        with unittest.mock.patch("pipeline.ci_final.read", return_value=(FAIL, "ci red")):
            self.assertTrue(final_check._verify(a).startswith(f"VERDICT: {FAIL}"))
        with open(os.path.join(self.t, WORK_DIR, "s", METRICS_LOG), encoding="utf-8") as f:
            self.assertEqual([(r["gate"], r["rc"]) for r in map(json.loads, f)], [("ci", 1)])

    def test_red_merged_test_lines_in_the_final_check_are_recorded_as_a_red_step(self):
        a = argparse.Namespace(gates_only=False, dir=self.t, stage="s")
        with unittest.mock.patch("audit.merged_lines.run", return_value=([("c", 1, 0, "")], [])):
            final_check._lines(a, {}, self.m)
        with open(os.path.join(self.t, WORK_DIR, "s", METRICS_LOG), encoding="utf-8") as f:
            self.assertEqual([(r["gate"], r["rc"], r["kind"]) for r in map(json.loads, f)], [("test lines", 1, "full")])
