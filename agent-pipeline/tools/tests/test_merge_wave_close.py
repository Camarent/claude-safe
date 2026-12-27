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
from pipeline.configuration import DONE, MERGE_STEP_PREFIX
from pipeline.graph_merge_steps import step_satisfied
from pipeline.util import append_event, read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp

T1, T2 = "task-1", "task-2"
SUBJ = "fix(pipeline): repair the merge"


def sh(*cmd):
    subprocess.run(["git", *cmd], check=True, capture_output=True)


def git_out(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True).stdout.strip()


class CloseWaveTest(unittest.TestCase):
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
        with open(f"{self.t}/pipeline.json", "w") as f:
            json.dump({"repo": "main", "branch_work": "dev", "worktrees": True, "gates": [{"name": "t", "cmd": "true"}]}, f)
        with open(f"{self.t}/.work/s/TASKS.md", "w") as f:
            f.write(f"- {T1} first\n- {T2} second\n\n## Graph\nwave 1: {T1} {T2}\n")
        sh("-C", self.m, "init", "-q", "-b", "dev")
        with open(f"{self.m}/f", "w") as f:
            f.write("x")
        sh("-C", self.m, "add", "f")
        sh("-C", self.m, "commit", "-qm", "i")
        self._record(T1, T2)
        self._ladder("FAIL")

    def _record(self, *tasks):
        for t in tasks:
            merge_wave._record_merged(self.t, "s", t)

    def _ladder(self, verdict):
        rep = f"{self.t}/.work/s/merge-w1-2.md"
        with open(rep, "w") as f:
            f.write("tests are red after the merge\n")
        append_event(self.log, {"ev": "report", "id": "m1", "task": "merge-w1-2", "role": "script", "verdict": verdict, "file": rep})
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
        return merge_wave.close_wave(self.t, "s", 1, subject, list(files), runner=self._runner(calls if calls is not None else [], red))

    def _head(self):
        return git_out(self.m, "log", "-1", "--format=%s")

    def _done_events(self):
        return [e for e in read_jsonl(self.log) if e["ev"] == "report" and e.get("task") == f"{MERGE_STEP_PREFIX}1" and e.get("verdict") == DONE]

    def test_commits_only_the_files_with_subject(self):
        self._repair()
        v, text = self._close()
        self.assertEqual(v, DONE, text)
        self.assertEqual(self._head(), SUBJ)
        self.assertEqual(git_out(self.m, "show", "--name-only", "--format=", "HEAD"), "repair.txt")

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

    def test_unmerged_wave_member_is_blocked_and_named(self):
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

    def test_green_gates_record_the_wave_merge_done(self):
        self._repair()
        rep = f"{self.t}/.work/s/merge-w1-2.md"
        v, text = self._close()
        self.assertEqual(v, DONE, text)
        ev = self._done_events()
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["role"], "script")
        self.assertEqual(ev[0]["why"], "repair")
        self.assertTrue(ev[0]["id"].startswith("close-merge-w1-"))
        self.assertEqual(ev[0]["file"], rep)
        self.assertTrue(step_satisfied(read_jsonl(self.log), f"{MERGE_STEP_PREFIX}1"))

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

    def _late_red(self):
        """The wave merge DONE, then a late batch whose merge ladder is red."""
        append_event(self.log, {"ev": "report", "id": "m0", "task": f"{MERGE_STEP_PREFIX}1", "role": "script", "verdict": DONE, "file": ""})
        append_event(self.log, {"ev": "dispatch", "id": "d1", "task": f"{MERGE_STEP_PREFIX}1-late", "tasks": [T2]})
        rep = f"{self.t}/.work/s/merge-w1-late.md"
        with open(rep, "w") as f:
            f.write("tests are red after the merge\n")
        append_event(self.log, {"ev": "report", "id": "m2", "task": f"{MERGE_STEP_PREFIX}1-late", "role": "script", "verdict": "FAIL", "file": rep})
        return rep

    def test_late_red_ladder_is_closed_under_its_own_step(self):
        rep = self._late_red()
        self._repair()
        v, text = self._close()
        self.assertEqual(v, DONE, text)
        self.assertEqual(self._head(), SUBJ)
        ev = [e for e in read_jsonl(self.log) if e["ev"] == "report" and e.get("task") == f"{MERGE_STEP_PREFIX}1-late" and e.get("verdict") == DONE]
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["file"], rep)
        self.assertTrue(step_satisfied(read_jsonl(self.log), f"{MERGE_STEP_PREFIX}1-late"))

    def test_second_call_after_late_close_is_done_without_change(self):
        self._late_red()
        self._repair()
        self._close()
        events, head = len(read_jsonl(self.log)), self._head()
        v, text = self._close(files=())
        self.assertEqual(v, DONE, text)
        self.assertEqual(len(read_jsonl(self.log)), events)
        self.assertEqual(self._head(), head)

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

    def _fresh_log(self):
        """Empty stage log: no wave merge ever ran, so only the ladders the test appends exist."""
        os.remove(self.log)

    def _partial_red(self, tag="-p1"):
        """A partial merge ladder `merge-w1<tag>` whose merge is red."""
        step = f"{MERGE_STEP_PREFIX}1{tag}"
        append_event(self.log, {"ev": "dispatch", "id": f"d{tag}", "task": step, "tasks": [T1]})
        rep = f"{self.t}/.work/s/{step}.md"
        with open(rep, "w") as f:
            f.write("tests are red after the merge\n")
        append_event(self.log, {"ev": "report", "id": f"r{tag}", "task": step, "role": "script", "verdict": "FAIL", "file": rep})
        return rep

    def _done_for(self, step):
        return [e for e in read_jsonl(self.log) if e["ev"] == "report" and e.get("task") == step and e.get("verdict") == DONE]

    def test_red_partial_ladder_is_closed_under_its_own_step(self):
        self._fresh_log()
        rep = self._partial_red()
        self._repair()
        v, text = self._close()
        self.assertEqual(v, DONE, text)
        self.assertEqual(self._head(), SUBJ)
        ev = self._done_for(f"{MERGE_STEP_PREFIX}1-p1")
        self.assertEqual(len(ev), 1)
        self.assertEqual(ev[0]["file"], rep)
        self.assertTrue(step_satisfied(read_jsonl(self.log), f"{MERGE_STEP_PREFIX}1-p1"))

    def test_wave_member_the_partial_did_not_take_neither_blocks_nor_gets_recorded(self):
        self._fresh_log()
        os.remove(worktree_marks.merged_log(self.t, "s"))
        self._record(T1)  # the partial took task-1 only; task-2 has no job and is not merged
        self._partial_red()
        self._repair()
        v, text = self._close()
        self.assertEqual(v, DONE, text)
        self.assertEqual(worktree_marks.recorded_merged(self.t, "s"), [T1])

    def test_newest_open_ladder_wins_when_partial_is_older_than_late(self):
        self._fresh_log()
        self._partial_red()
        self._late_red()
        self._repair()
        v, text = self._close()
        self.assertEqual(v, DONE, text)
        self.assertEqual(len(self._done_for(f"{MERGE_STEP_PREFIX}1-late")), 1)
        self.assertEqual(self._done_for(f"{MERGE_STEP_PREFIX}1-p1"), [])

    def test_newest_open_ladder_wins_when_partial_is_newer_than_late(self):
        self._fresh_log()
        self._late_red()
        self._partial_red()
        self._repair()
        v, text = self._close()
        self.assertEqual(v, DONE, text)
        self.assertEqual(len(self._done_for(f"{MERGE_STEP_PREFIX}1-p1")), 1)
        self.assertEqual(self._done_for(f"{MERGE_STEP_PREFIX}1-late"), [])

    def test_second_call_after_partial_close_is_done_without_change(self):
        self._fresh_log()
        self._partial_red()
        self._repair()
        self._close()
        events, head = len(read_jsonl(self.log)), self._head()
        v, text = self._close(files=())
        self.assertEqual(v, DONE, text)
        self.assertEqual(len(read_jsonl(self.log)), events)
        self.assertEqual(self._head(), head)

    def test_change_outside_files_blocks_partial_close_and_nothing_is_committed(self):
        self._fresh_log()
        self._partial_red()
        self._repair()
        self._repair("stray.txt")
        before = self._head()
        v, text = self._close()
        self.assertEqual(v, "BLOCKED", text)
        self.assertIn("stray.txt", text)
        self.assertEqual(self._head(), before)
        self.assertEqual(self._done_for(f"{MERGE_STEP_PREFIX}1-p1"), [])


if __name__ == "__main__":
    unittest.main()
