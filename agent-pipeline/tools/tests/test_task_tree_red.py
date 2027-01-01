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
from pipeline.configuration import CANNOT_RUN_RCS, FAIL, GATE_KIND_TASK, METRICS_LOG, WORK_DIR
from retro import run_numbers
from tests.support.gitrepo import fresh_repo
from tests.support.tmpdirs import tracked_mkdtemp

T1 = "task-1"
NO_ANSWER = (*final_check.WARN_BAD_RC, *CANNOT_RUN_RCS)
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

    def test_a_red_gate_that_changes_the_job_tree_still_removes_the_merged_job(self):
        """Also one that makes a git repo in an ignored folder or outside of one: a worktree with changes would stay and block the driver."""
        self._ignore_cache()
        for name, write in (("file", "echo x > junk; echo x > a"), ("ignored repo", "git init -q dep.cache"), ("repo", "git init -q dep; echo x > dep/x")):
            with self.subTest(name):
                self._job(name="a")
                self._gate(f'case "$PWD" in *{T1}*) {write};; esac; exit 1')
                v, text = merge_wave.run(self.t, "s", [T1])
                self.assertEqual(v, FAIL, text)
                self.assertIn(f"{T1}: removed (its content is in the stage branch)", text)
                self.assertFalse(os.path.isdir(f"{self.t}/.wt/s/{T1}"))
                sh("-C", self.m, "reset", "-q", "--hard", "HEAD~1")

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
        for _ in range(2):  # nothing changed the second time: a green task-tree record would skip the gate there
            v, text = merge_wave.run(self.t, "s", [T1])
            self.assertEqual(v, FAIL, text)
            self.assertNotIn("skipped, identical passed tree", text)
        self.assertEqual([r.get("task_red") for r in self._records()], [False, None])

    def test_the_exit_code_alone_says_that_the_task_tree_was_red(self):
        """The output of a check differs between two trees also for one fault: counts, times, paths, or nothing at all."""
        for command in ('echo "Processed $(ls | wc -l) files ($$ms) in $PWD"; exit 1', "exit 3"):
            with self.subTest(command):
                self._job()
                self._gate(command)
                v, text = merge_wave.run(self.t, "s", [T1])
                self.assertEqual(v, FAIL, text)
                self.assertIs(self._records()[-1].get("task_red"), True)
                sh("-C", self.m, "reset", "-q", "--hard", "HEAD~1")

    def test_a_check_that_cannot_start_is_not_run_and_not_red(self):
        for code in (126, 127):
            with self.subTest(code):
                self._job()
                self._gate(f"echo x >> {self.t}/runs-{code}; exit {code}")
                merge_wave.run(self.t, "s", [T1])
                self.assertNotIn("task_red", self._records()[-1])
                found = run_numbers._red_checks(run_numbers.load(os.path.join(self.t, WORK_DIR, "s")))["merge"]["t"]
                self.assertEqual((found["red"], found["unchecked"]), (0, 0))
                sh("-C", self.m, "reset", "-q", "--hard", "HEAD~1")

    def test_a_job_tree_with_many_and_large_ignored_files_is_checked_in_place(self):
        """The state of a worktree after its setup (.venv, node_modules): nothing of it is copied."""
        self._ignore_cache()
        root = self._job()
        os.mkdir(f"{root}/deps")
        for n in range(10_500):
            open(f"{root}/deps/{n}.cache", "w", encoding="utf-8").close()
        with open(f"{root}/big.cache", "wb") as f:
            f.truncate(3 * 1024**3)  # sparse
        inode = os.stat(f"{root}/big.cache").st_ino
        self._gate(f"[ -f big.cache ] && stat -c %i big.cache > {self.t}/seen; ls deps | wc -l >> {self.t}/seen; exit 1")
        v, text = merge_wave.run(self.t, "s", [T1])
        self.assertEqual(v, FAIL, text)
        self.assertIs(self._records()[0].get("task_red"), True)
        with open(f"{self.t}/seen", encoding="utf-8") as f:
            self.assertEqual(f.read().split(), [str(inode), "10500"])
        self.assertFalse(os.path.isdir(root))

    def test_a_check_the_task_gate_ran_on_the_same_tree_is_not_run_again(self):
        for rc in (0, 1):
            with self.subTest(rc=rc):
                root = self._job()
                command = f"echo $PWD >> {self.t}/runs-{rc}; exit 1"
                self._gate(command)
                gate_record.record(root, gate_record.shell_argv(command), 1 - rc, kind=GATE_KIND_TASK)  # an older run
                gate_record.record(root, gate_record.shell_argv(command), rc, kind=GATE_KIND_TASK)
                gate_record.record(root, gate_record.shell_argv(command), 1, kind="merge")  # a merge run on the same files is no task gate run
                v, text = merge_wave.run(self.t, "s", [T1])
                self.assertEqual(v, FAIL, text)
                self.assertIs(self._records()[-1].get("task_red"), bool(rc))
                with open(f"{self.t}/runs-{rc}", encoding="utf-8") as f:
                    self.assertEqual(set(f.read().split()), {self.m})
                sh("-C", self.m, "reset", "-q", "--hard", "HEAD~1")

    def test_two_tasks_each_with_its_own_fault_in_one_check_are_task_red(self):
        self._job()
        self._job("task-2", "b")
        self._gate('for f in a b; do [ -f $f ] && echo "$f failed (81$$ms)"; done; exit 1')  # the merge shows both faults, each task tree one
        v, text = merge_wave.run(self.t, "s", [T1, "task-2"])
        self.assertEqual(v, FAIL, text)
        self.assertEqual([r.get("task_red") for r in self._records()], [True])


class TaskTreeUnitTest(_Repo):
    def _red(self, tasks, run_in, cmds=("c",)):
        return task_tree.red_on_tasks(self.t, "s", tasks, list(cmds), run_in, NO_ANSWER)

    def _run_in(self, calls, rc=1):
        def run_in(root, cmds):
            calls.append((os.path.basename(os.path.dirname(root)), tuple(cmds)))
            return [(c, rc) for c in cmds]

        return run_in

    def test_a_task_without_a_job_worktree_gives_no_answer(self):
        calls: list[tuple] = []
        self.assertEqual(self._red(["task-30"], self._run_in(calls)), {})
        self.assertEqual(calls, [])

    def test_a_run_that_timed_out_or_could_not_start_gives_no_answer(self):
        self._job()
        for rc in NO_ANSWER:
            with self.subTest(rc=rc):
                self.assertEqual(self._red([T1], self._run_in([], rc)), {})

    def test_green_on_one_task_and_no_answer_from_the_other_is_not_known(self):
        self._job()
        self.assertEqual(self._red([T1, "task-30"], self._run_in([], 0)), {})
        self.assertEqual(self._red(["task-30", T1], self._run_in([], 0)), {})
        self.assertEqual(self._red(["task-30", T1], self._run_in([], 1)), {"c": True})
        self.assertEqual(self._red([T1, "task-30"], self._run_in([], 1)), {"c": True})

    def test_a_command_red_on_one_task_is_not_run_on_the_next(self):
        self._job()
        self._job("task-2", "b")
        calls: list[tuple] = []

        def run_in(root, cmds):
            self._run_in(calls)(root, cmds)
            return [(c, int(c == "red")) for c in cmds]

        self.assertEqual(self._red([T1, "task-2"], run_in, ("red", "green")), {"red": True, "green": False})
        self.assertEqual(calls, [(T1, ("red", "green")), ("task-2", ("green",))])

    def test_a_dirty_job_worktree_is_not_run_in_nor_touched(self):
        root = self._job()
        with open(f"{root}/dirty", "w", encoding="utf-8") as f:
            f.write("mine")
        calls: list[tuple] = []
        self.assertEqual(self._red([T1], self._run_in(calls)), {})
        self.assertEqual(calls, [])
        with open(f"{root}/dirty", encoding="utf-8") as f:
            self.assertEqual(f.read(), "mine")

    def test_an_error_in_the_task_tree_run_gives_no_answer_and_leaves_the_tree_clean(self):
        root = self._job()
        for error in (OSError("disk full"), RuntimeError("git"), subprocess.TimeoutExpired("git", 1)):
            with self.subTest(error):

                def run_in(r, cmds, error=error):
                    with open(f"{r}/junk", "w", encoding="utf-8") as f:
                        f.write("x")
                    raise error

                self.assertEqual(self._red([T1], run_in), {})
                self.assertFalse(os.path.exists(f"{root}/junk"))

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
