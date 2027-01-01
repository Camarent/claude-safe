import json
import os
import subprocess
import sys
import unittest
import unittest.mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import merge_wave
from pipeline import util, worktree, worktree_marks, worktree_merge
from pipeline.configuration import DEV, DONE, EV_DISPATCH, EV_REPORT, EV_RETRY, FAIL, ORCH_LOG, SCRIPT, WORK_DIR
from tests.support.tmpdirs import tracked_mkdtemp

T1, T2 = "task-1", "task-2"  # task ids; asserts use these names, not literals (path-dependent check)
STAGE = "s"


def sh(*cmd):
    subprocess.run(["git", *cmd], check=True, capture_output=True)


class SettledJobTest(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(self.m)
        os.makedirs(f"{self.t}/{WORK_DIR}/{STAGE}")
        self.cfg = {"repo": "main", "branch_work": "dev", "worktrees": True, "gates": [{"name": "t", "cmd": "true"}]}
        with open(f"{self.t}/pipeline.local.json", "w") as f:
            json.dump(self.cfg, f)
        sh("-C", self.m, "init", "-q", "-b", "dev")
        with open(f"{self.m}/f", "w") as f:
            f.write("x")
        sh("-C", self.m, "add", "f")
        sh("-C", self.m, "commit", "-qm", "i")
        for n in (T1, T2):
            with open(f"{self.t}/{WORK_DIR}/{STAGE}/{n}.md", "w") as f:
                f.write("Predicted paths: src/x")

    def _log(self, ev):
        util.append_event(os.path.join(self.t, WORK_DIR, STAGE, ORCH_LOG), ev)

    def _job_with_commit(self, task, name):
        r = worktree.create(self.t, STAGE, task)
        with open(f"{r['root']}/{name}", "w") as f:
            f.write(task)
        worktree_merge.commit(self.t, STAGE, task, f"feat(x): add {name}")

    def test_created_job_never_dispatched_is_not_settled(self):
        worktree.create(self.t, STAGE, T1)
        self.assertFalse(worktree_merge.settled_job(self.t, STAGE, T1))

    def test_dispatched_job_without_done_report_is_not_settled(self):
        worktree.create(self.t, STAGE, T1)
        self._log({"ev": EV_DISPATCH, "id": "d1", "task": T1, "role": DEV})
        self.assertFalse(worktree_merge.settled_job(self.t, STAGE, T1))

    def test_failed_dev_report_does_not_settle_empty_job(self):
        worktree.create(self.t, STAGE, T1)
        self._log({"ev": EV_DISPATCH, "id": "d1", "task": T1, "role": DEV})
        self._log({"ev": EV_REPORT, "id": "r1", "task": T1, "role": DEV, "verdict": "FAIL"})
        self.assertFalse(worktree_merge.settled_job(self.t, STAGE, T1))

    def test_script_done_report_does_not_settle_empty_job(self):
        worktree.create(self.t, STAGE, T1)
        self._log({"ev": EV_REPORT, "id": "r1", "task": T1, "role": SCRIPT, "verdict": DONE})
        self.assertFalse(worktree_merge.settled_job(self.t, STAGE, T1))

    def test_dev_done_report_settles_empty_job(self):
        worktree.create(self.t, STAGE, T1)
        self._log({"ev": EV_DISPATCH, "id": "d1", "task": T1, "role": DEV})
        self._log({"ev": EV_REPORT, "id": "r1", "task": T1, "role": DEV, "verdict": DONE})
        self.assertTrue(worktree_merge.settled_job(self.t, STAGE, T1))

    def test_dev_done_then_later_script_fail_does_not_settle_empty_job(self):
        worktree.create(self.t, STAGE, T1)
        self._log({"ev": EV_DISPATCH, "id": "d1", "task": T1, "role": DEV})
        self._log({"ev": EV_REPORT, "id": "r1", "task": T1, "role": DEV, "verdict": DONE})
        self._log({"ev": EV_REPORT, "id": "s1", "task": T1, "role": SCRIPT, "verdict": FAIL})
        self.assertFalse(worktree_merge.settled_job(self.t, STAGE, T1))

    def test_dev_done_then_retry_then_dev_done_settles_empty_job(self):
        worktree.create(self.t, STAGE, T1)
        self._log({"ev": EV_DISPATCH, "id": "d1", "task": T1, "role": DEV})
        self._log({"ev": EV_REPORT, "id": "r1", "task": T1, "role": DEV, "verdict": DONE})
        self._log({"ev": EV_REPORT, "id": "s1", "task": T1, "role": SCRIPT, "verdict": FAIL})
        self._log({"ev": EV_RETRY, "id": "k1", "task": T1})
        self._log({"ev": EV_DISPATCH, "id": "d2", "task": T1, "role": DEV})
        self._log({"ev": EV_REPORT, "id": "r2", "task": T1, "role": DEV, "verdict": DONE})
        self.assertTrue(worktree_merge.settled_job(self.t, STAGE, T1))

    def test_dev_done_then_script_fail_keeps_empty_job_worktree_through_wave_merge(self):
        self._job_with_commit(T1, "a")
        worktree.create(self.t, STAGE, T2)
        with open(f"{self.t}/{WORK_DIR}/{STAGE}/{T2}.md", "w") as f:
            f.write("Predicted paths: src/x\nTest: test -f src/x")
        self._log({"ev": EV_DISPATCH, "id": "d2", "task": T2, "role": DEV})
        self._log({"ev": EV_REPORT, "id": "r2", "task": T2, "role": DEV, "verdict": DONE})
        self._log({"ev": EV_REPORT, "id": "s2", "task": T2, "role": SCRIPT, "verdict": FAIL})
        self.assertFalse(worktree_merge.settled_job(self.t, STAGE, T2))
        t2_root = f"{self.t}/.wt/{STAGE}/{T2}"
        v, text = merge_wave.run(self.t, STAGE, [T1])
        self.assertEqual(v, DONE, text)
        self.assertTrue(os.path.isdir(t2_root))

    def test_content_squashed_into_stage_branch_is_settled_without_log(self):
        self._job_with_commit(T1, "a")
        with open(f"{self.m}/a", "w") as f:
            f.write(T1)
        sh("-C", self.m, "add", "a")
        sh("-C", self.m, "commit", "-qm", "squash a")
        self.assertTrue(worktree_merge.settled_job(self.t, STAGE, T1))

    def test_marked_merged_job_is_settled_without_log(self):
        worktree.create(self.t, STAGE, T1)
        worktree_marks.mark_merged(self.t, STAGE, T1)
        self.assertTrue(worktree_merge.settled_job(self.t, STAGE, T1))

    def test_wave_merge_keeps_undispatched_empty_job_worktree(self):
        self._job_with_commit(T1, "a")
        worktree.create(self.t, STAGE, T2)
        with open(f"{self.t}/{WORK_DIR}/{STAGE}/{T2}.md", "w") as f:
            f.write("Predicted paths: src/x\nTest: test -f src/x")
        t2_root = f"{self.t}/.wt/{STAGE}/{T2}"
        t2_head = subprocess.run(
            ["git", "-C", t2_root, "rev-parse", "--verify", "--quiet", "HEAD"], capture_output=True, text=True, check=False
        ).stdout.strip()  # empty while the job branch is unborn
        v, text = merge_wave.run(self.t, STAGE, [T1])
        self.assertEqual(v, DONE, text)
        self.assertTrue(os.path.isdir(t2_root))
        evs = util.read_jsonl(os.path.join(self.t, WORK_DIR, STAGE, ORCH_LOG))
        self.assertFalse([e for e in evs if e.get("task") == T2])  # T2 has no dispatch, report or gate record: its Test line never ran
        head_now = subprocess.run(
            ["git", "-C", t2_root, "rev-parse", "--verify", "--quiet", "HEAD"], capture_output=True, text=True, check=False
        ).stdout.strip()
        self.assertEqual(head_now, t2_head)  # T2's job branch was never merged or touched


if __name__ == "__main__":
    unittest.main()
