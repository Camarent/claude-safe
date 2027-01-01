import argparse
import json
import os
import subprocess
import sys
import types
import unittest
import unittest.mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import merge_wave
from pipeline import cli_orch_cmds, cli_wave_status, fixer_hook, steps_fields, worktree, worktree_marks, worktree_merge
from pipeline.configuration import DONE, KIND_MERGE, MERGE_BATCH_STEP_PREFIX, MERGE_KEY_STEP_PREFIX, TASK_STATE_DONE
from pipeline.graph_merge_steps import step_satisfied
from pipeline.util import append_event, read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp

T1, T2 = "task-1", "task-2"
SUBJ = "fix(pipeline): repair the merge"


def sh(*cmd):
    subprocess.run(["git", *cmd], check=True, capture_output=True)


def git_out(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True).stdout.strip()


class CloseBatchTest(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(self.m)
        os.makedirs(f"{self.t}/.work/s")
        self.log = f"{self.t}/.work/s/orch.jsonl"
        with open(f"{self.t}/pipeline.local.json", "w") as f:
            json.dump({"repo": "main", "branch_work": "dev", "worktrees": True, "gates": [{"name": "t", "cmd": "true"}]}, f)
        with open(f"{self.t}/.work/s/TASKS.md", "w") as f:
            f.write(f"- {T1} first\n- {T2} second\n\n## Graph\nGraph: depends\n")
        sh("-C", self.m, "init", "-q", "-b", "dev")
        with open(f"{self.m}/f", "w") as f:
            f.write("x")
        sh("-C", self.m, "add", "f")
        sh("-C", self.m, "commit", "-qm", "i")
        self._record(T1, T2)
        append_event(self.log, {"ev": "dispatch", "id": "m0", "task": "merge-b1", "tasks": [T1, T2]})
        self._ladder("FAIL")

    def _record(self, *tasks):
        for t in tasks:
            merge_wave._record_merged(self.t, "s", t)

    def _ladder(self, verdict):
        rep = f"{self.t}/.work/s/merge-b1-2.md"
        with open(rep, "w") as f:
            f.write("tests are red after the merge\n")
        append_event(self.log, {"ev": "report", "id": "m1", "task": "merge-b1-2", "role": "script", "verdict": verdict, "file": rep})
        return rep

    def _repair(self, name="repair.txt"):
        with open(f"{self.m}/{name}", "w") as f:
            f.write("fixed\n")

    def _runner(self, calls, red=()):
        """Fake runner: logs each argv token of each call; a call with a token in RED exits 1, the rest 0."""

        def runner(argv, **_):
            calls.extend(argv)
            return subprocess.CompletedProcess(argv, 1 if any(r in argv for r in red) else 0, "out", "")

        return runner

    def _close(self, files=("repair.txt",), subject=SUBJ, calls=None, red=()):
        return merge_wave.close_batch(self.t, "s", "b1", subject, list(files), runner=self._runner(calls if calls is not None else [], red))

    def _head(self):
        return git_out(self.m, "log", "-1", "--format=%s")

    def _done_events(self):
        return [e for e in read_jsonl(self.log) if e["ev"] == "report" and e.get("task") == f"{MERGE_BATCH_STEP_PREFIX}1" and e.get("verdict") == DONE]

    def test_commits_only_the_files_with_subject(self):
        self._repair()
        v, text = self._close()
        self.assertEqual(v, DONE, text)
        self.assertEqual(self._head(), SUBJ)
        self.assertEqual(git_out(self.m, "show", "--name-only", "--format=", "HEAD"), "repair.txt")
        for part in ("commit", "merged tests", "whole merge"):
            self.assertRegex(text, rf"(?m)^{part}: \d+\.\ds$")

    def test_nested_repo_path_is_committed_in_the_nested_repo(self):
        sub = f"{self.m}/sub"
        os.makedirs(sub)
        sh("-C", sub, "init", "-q", "-b", "dev")
        with open(f"{sub}/a", "w") as f:
            f.write("a")
        sh("-C", sub, "add", "a")
        sh("-C", sub, "commit", "-qm", "i")
        main_head = git_out(self.m, "rev-parse", "HEAD")
        with open(f"{sub}/a", "w") as f:
            f.write("b")
        v, text = self._close(files=("sub/a",))
        self.assertEqual(v, DONE, text)
        self.assertEqual(git_out(sub, "log", "-1", "--format=%s"), SUBJ)
        self.assertEqual(git_out(self.m, "rev-parse", "HEAD"), main_head)

    def test_git_failure_in_a_later_repo_names_the_repos_already_committed(self):
        sub = f"{self.m}/sub"
        os.makedirs(sub)
        sh("-C", sub, "init", "-q", "-b", "dev")
        with open(f"{sub}/a", "w") as f:
            f.write("a")
        sh("-C", sub, "add", "a")
        sh("-C", sub, "commit", "-qm", "i")
        with open(f"{sub}/a", "w") as f:
            f.write("b")
        self._repair()
        with open(f"{sub}/.git/index.lock", "w") as f:  # the nested repo cannot take its commit: the main repo commits first
            f.write("")
        self.addCleanup(os.remove, f"{sub}/.git/index.lock")
        v, text = self._close(files=("repair.txt", "sub/a"))
        self.assertEqual(v, "BLOCKED", text)
        self.assertIn("Commits made before the failure: .", text)
        self.assertEqual(self._head(), SUBJ)
        self.assertEqual(self._done_events(), [])

    def test_bad_subject_with_a_change_is_blocked(self):
        self._repair()
        before = self._head()
        v, text = self._close(subject="bad subject")
        self.assertEqual(v, "BLOCKED", text)
        self.assertEqual(self._head(), before)
        self.assertIn("repair.txt", git_out(self.m, "status", "--porcelain"))

    def test_missing_subject_with_a_change_is_blocked(self):
        self._repair()
        before = self._head()
        v, text = self._close(subject="")
        self.assertEqual(v, "BLOCKED", text)
        self.assertEqual(self._head(), before)

    def test_main_checkout_on_another_branch_is_blocked_without_switch(self):
        self._repair()
        sh("-C", self.m, "checkout", "-qb", "other")
        v, text = self._close()
        self.assertEqual(v, "BLOCKED", text)
        self.assertEqual(git_out(self.m, "branch", "--show-current"), "other")
        self.assertEqual(self._done_events(), [])

    def test_change_outside_files_is_blocked_and_nothing_committed(self):
        self._repair()
        self._repair("stray.txt")
        before = self._head()
        v, text = self._close()
        self.assertEqual(v, "BLOCKED", text)
        self.assertIn("stray.txt", text)
        self.assertEqual(self._head(), before)
        self.assertEqual(self._done_events(), [])

    def test_file_in_new_folder_is_committed_by_its_file_name(self):
        os.makedirs(f"{self.m}/newpkg")
        self._repair("newpkg/a.py")
        v, text = self._close(files=("newpkg/a.py",))
        self.assertEqual(v, DONE, text)
        self.assertEqual(git_out(self.m, "show", "--name-only", "--format=", "HEAD"), "newpkg/a.py")

    def test_staged_rename_is_committed_with_both_names(self):
        sh("-C", self.m, "mv", "f", "g")
        v, text = self._close(files=("f", "g"))
        self.assertEqual(v, DONE, text)
        self.assertEqual(set(git_out(self.m, "show", "--name-only", "--no-renames", "--format=", "HEAD").split()), {"f", "g"})

    def test_staged_deletion_is_committed(self):
        sh("-C", self.m, "rm", "-q", "f")
        v, text = self._close(files=("f",))
        self.assertEqual(v, DONE, text)
        self.assertEqual(git_out(self.m, "show", "--name-only", "--format=", "HEAD"), "f")

    def test_path_with_space_matches_its_files_entry(self):
        self._repair("my file.txt")
        v, text = self._close(files=("my file.txt",))
        self.assertEqual(v, DONE, text)
        self.assertEqual(git_out(self.m, "show", "--name-only", "--format=", "HEAD"), "my file.txt")

    def test_unmerged_member_is_blocked_and_named(self):
        os.remove(worktree_marks.merged_log(self.t, "s"))  # task-2 stays out of the merged-task record
        self._record(T1)
        root = worktree.create(self.t, "s", T2)["root"]
        with open(f"{root}/x", "w") as f:  # a job commit, not merged: task-2 is unsettled
            f.write(T2)
        worktree_merge.commit(self.t, "s", T2, "feat(x): add x")
        self._repair()
        v, text = self._close()
        self.assertEqual(v, "BLOCKED")
        self.assertIn(T2, text)
        self.assertEqual(self._done_events(), [])

    def test_no_ladder_report_is_blocked(self):
        os.remove(self.log)
        self._repair()
        v, text = self._close()
        self.assertEqual(v, "BLOCKED", text)
        self.assertIn("never ran", text)

    def test_red_gate_fails_keeps_the_commit_and_records_nothing(self):
        self._repair()
        calls: list[str] = []
        v, text = self._close(calls=calls, red=("true",))
        self.assertEqual(v, "FAIL", text)
        self.assertEqual(self._head(), SUBJ)
        self.assertEqual(self._done_events(), [])

    def test_green_gates_record_the_batch_merge_done(self):
        self._repair()
        rep = f"{self.t}/.work/s/merge-b1-2.md"
        v, text = self._close()
        self.assertEqual(v, DONE, text)
        ev = self._done_events()
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["role"], "script")
        self.assertEqual(ev[0]["why"], "repair")
        self.assertTrue(ev[0]["id"].startswith("close-merge-b1-"))
        self.assertEqual(ev[0]["file"], rep)
        self.assertTrue(step_satisfied(read_jsonl(self.log), f"{MERGE_BATCH_STEP_PREFIX}1"))

    def test_second_call_is_done_without_event_or_commit(self):
        self._repair()
        self._close()
        events, head = len(read_jsonl(self.log)), self._head()
        v, text = self._close(files=())
        self.assertEqual(v, DONE, text)
        self.assertEqual(len(read_jsonl(self.log)), events)
        self.assertEqual(self._head(), head)

    def test_nothing_to_commit_still_runs_gates_and_records_done(self):
        self._repair()
        sh("-C", self.m, "add", "repair.txt")
        sh("-C", self.m, "commit", "-qm", SUBJ)
        calls: list[str] = []
        v, text = self._close(calls=calls)
        self.assertEqual(v, DONE, text)
        self.assertIn("true", calls)
        self.assertEqual(len(self._done_events()), 1)

    def test_already_closed_with_a_pending_file_is_blocked_and_nothing_committed(self):
        self._repair()
        self._close()
        with open(f"{self.m}/repair.txt", "w") as f:  # a second edit of the same file after the close
            f.write("again\n")
        before = self._head()
        v, text = self._close()
        self.assertEqual(v, "BLOCKED", text)
        self.assertIn("orch.py retry", text)
        self.assertEqual(self._head(), before)

    def _done_for(self, step):
        return [e for e in read_jsonl(self.log) if e["ev"] == "report" and e.get("task") == step and e.get("verdict") == DONE]

    def _batch_red(self, key="b1", tasks=(T2,)):
        """A batch ladder `merge-<key>` covering TASKS whose merge is red."""
        step = f"{MERGE_KEY_STEP_PREFIX}{key}"
        append_event(self.log, {"ev": "dispatch", "id": f"d-{key}", "task": step, "tasks": list(tasks)})
        rep = f"{self.t}/.work/s/{step}.md"
        with open(rep, "w") as f:
            f.write("tests are red after the merge\n")
        append_event(self.log, {"ev": "report", "id": f"r-{key}", "task": step, "role": "script", "verdict": "FAIL", "file": rep})
        return rep

    def _close_batch(self, key="b1", files=("repair.txt",), calls=None, red=()):
        return merge_wave.close_batch(self.t, "s", key, SUBJ, list(files), runner=self._runner(calls if calls is not None else [], red))

    def test_red_batch_ladder_is_closed_under_its_own_step(self):
        rep = self._batch_red()
        self._repair()
        v, text = self._close_batch()
        self.assertEqual(v, DONE, text)
        self.assertEqual(self._head(), SUBJ)
        done = self._done_for(f"{MERGE_KEY_STEP_PREFIX}b1")
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0]["file"], rep)
        self.assertTrue(step_satisfied(read_jsonl(self.log), f"{MERGE_KEY_STEP_PREFIX}b1"))

    def test_second_batch_call_is_done_without_change(self):
        self._batch_red()
        self._repair()
        self._close_batch()
        events, head = len(read_jsonl(self.log)), self._head()
        v, text = self._close_batch(files=())
        self.assertEqual(v, DONE, text)
        self.assertEqual(len(read_jsonl(self.log)), events)
        self.assertEqual(self._head(), head)

    def test_batch_key_b1_never_closes_the_ladder_of_b11(self):
        os.remove(self.log)  # no ladder of b1 in the log
        self._batch_red("b11")
        self._repair()
        v, text = self._close_batch("b1")
        self.assertEqual(v, "BLOCKED", text)
        self.assertIn(f"{MERGE_KEY_STEP_PREFIX}b1", text)
        self.assertEqual(self._done_for(f"{MERGE_KEY_STEP_PREFIX}b1"), [])
        self.assertEqual(self._done_for(f"{MERGE_KEY_STEP_PREFIX}b11"), [])

    def test_unmerged_batch_member_is_blocked_and_named(self):
        self._batch_red(tasks=("task-3",))
        self._repair()
        v, text = self._close_batch()
        self.assertEqual(v, "BLOCKED")
        self.assertIn("task-3", text)
        self.assertEqual(self._done_for(f"{MERGE_KEY_STEP_PREFIX}b1"), [])

    def test_batch_key_argument_accepts_only_b_keys(self):
        self.assertEqual(merge_wave._batch_key("b1"), "b1")
        for bad in ("1", "w1", "b"):
            with self.assertRaises(argparse.ArgumentTypeError):
                merge_wave._batch_key(bad)


class BatchKeyReadersTest(unittest.TestCase):
    """The step readers accept batch ids (merge-b<k>, fix-gate-b<k>) as merge steps."""

    def setUp(self):
        self.log = os.path.join(tracked_mkdtemp(), "orch.jsonl")

    def test_reset_fix_chain_resets_the_batch_ladder(self):
        ids = cli_orch_cmds.reset_fix_chain(self.log, types.SimpleNamespace(step=f"{MERGE_KEY_STEP_PREFIX}b1"))
        self.assertEqual(ids, ["fix-gate-b1", "fix-gate-b1-2", "merge-b1-g1", "merge-b1-g2"])
        self.assertEqual(len(read_jsonl(self.log)), len(ids))

    def test_reset_fix_chain_of_b11_never_touches_b1(self):
        ids = cli_orch_cmds.reset_fix_chain(self.log, types.SimpleNamespace(step=f"{MERGE_KEY_STEP_PREFIX}b11"))
        self.assertTrue(ids)
        self.assertTrue(all("b11" in i for i in ids), ids)

    def test_close_covers_matches_fix_gate_batch_to_its_merge(self):
        self.assertTrue(fixer_hook._close_covers("fix-gate-b1", {"merge-b1"}))
        self.assertTrue(fixer_hook._close_covers("merge-b1", {"merge-b1"}))
        self.assertFalse(fixer_hook._close_covers("fix-gate-b1", {"merge-b11"}))
        self.assertFalse(fixer_hook._close_covers("merge-b1", {"merge-b11"}))

    def test_step_kind_of_batch_ids_is_merge(self):
        self.assertEqual(steps_fields.step_kind({"ev": "dispatch", "task": "merge-b1"}), KIND_MERGE)
        self.assertEqual(steps_fields.step_kind({"ev": "dispatch", "task": "merge-b1-late"}), KIND_MERGE)

    def test_task_states_treats_batch_ids_as_merge_steps(self):
        evs = [
            {"ev": "dispatch", "task": "merge-b1"},
            {"ev": "dispatch", "task": "merge-b1-2"},
            {"ev": "report", "task": "merge-b1-2", "verdict": DONE},
        ]
        self.assertIsNotNone(cli_wave_status._MERGE_STEP.fullmatch("merge-b1"))
        self.assertEqual(cli_wave_status._task_states(evs)["merge-b1"], TASK_STATE_DONE)


if __name__ == "__main__":
    unittest.main()
