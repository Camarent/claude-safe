"""C1/C2/C3: a merge FAIL after a merger round gets up to merge_fix_tries merger rounds: round 2 is merge-fix-w<N>-2 with its re-merge merge-w<N>-2-2; the round limit then goes to the lead (ask_main). merge_fix_tries 1 keeps one round."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

os.environ["PIPELINE_NO_LEADS"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import graph, graph_merge_fix, graph_merge_steps
from pipeline.configuration import DONE, FAIL, MERGE_CONFLICT_MARK
from tests import test_graph_merge_units as gmu

TASKS = """| task | what | owner | price | review |
|---|---|---|---|---|
| task-1 | a | dev | 1 | wave W1, haiku |
| task-2 | b | dev | 1 | wave W1, haiku |

## Graph
wave 1: task-1, task-2
flags: {flags}
PRE-APPROVED: master merge
"""


class MergeFixRounds(gmu.Base):
    """Worktree mode, real temp git repo: job/task-1 and job/task-2 both edit docs/x.md and both sit in the stage, so every job branch is an ancestor and the script re-merge FAILs on a conflict each round."""

    def setUp(self):
        super().setUp()
        (self.w / "TASKS.md").write_text(TASKS.format(flags=gmu.NOFLAGS + " no-index"), encoding="utf-8")
        self.patch(graph_merge_steps, "_has_job_branches", return_value=True)
        self.patch(graph_merge_steps, "job_info", side_effect=self.info)
        self.patch(graph_merge_fix, "job_info", side_effect=self.info)  # _job_branches reads it here
        self.patch(graph_merge_fix, "_already_merged", return_value=False)
        self.patch(graph_merge_steps, "_already_merged", return_value=False)
        self.patch(graph, "_unmerged_done", return_value=[])
        self.patch(graph_merge_steps, "run_index", return_value=0)
        self.dispatched = []

    def info(self, a, tid, create=False):
        return {"branch": f"job/{tid}", "repos": {"main": self.d}} if tid in ("task-1", "task-2") else None

    def git(self, *args):
        return subprocess.run(["git", "-C", self.d, "-c", "user.name=t", "-c", "user.email=t@t", *args], capture_output=True, check=False)

    def scenario(self):
        """Repo on the stage branch with both job branches merged in (the second by hand, conflict resolved): every job is an ancestor of the stage."""
        self.git("init", "-q")
        Path(self.d, "docs").mkdir()
        Path(self.d, "docs", "x.md").write_text("v1\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        stage = self.git("branch", "--show-current").stdout.strip()
        self.git("checkout", "-q", "-b", "job/task-1")
        Path(self.d, "docs", "x.md").write_text("t1\n", encoding="utf-8")
        self.git("commit", "-q", "-am", "t1")
        self.git("checkout", "-q", "-b", "job/task-2", stage)
        Path(self.d, "docs", "x.md").write_text("t2\n", encoding="utf-8")
        self.git("commit", "-q", "-am", "t2")
        self.git("checkout", "-q", stage)
        self.git("merge", "-q", "--no-ff", "job/task-1", "-m", "m1")
        self.git("merge", "--no-ff", "job/task-2", "-m", "m2")  # conflicts on docs/x.md
        Path(self.d, "docs", "x.md").write_text("t1+t2\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "m2")

    def report(self, name, text):
        rep = self.w / name
        rep.write_text(text, encoding="utf-8")
        return str(rep)

    def decide(self):
        """One graph.decide(); records every dispatched step id so the test can check they are unique."""
        r = graph.decide(self.a)
        self.dispatched += [d["task"] for d in r.get("dispatches", [])]
        return r

    def wave_verdict(self):
        return graph.last_verdict(graph.read_jsonl(str(self.w / "orch.jsonl")), "merge-w1")

    def start_with_first_round(self):
        """The script merge FAILs on a conflict, merger round 1 reports DONE, the re-merge merge-w1-2 is dispatched next."""
        self.scenario()
        self.log(
            *gmu.passed("task-1", "a1"),
            *gmu.passed("task-2", "a2"),
            *gmu.done("merge-w1", "a3", "script", "FAIL", self.report("m1.md", f"VERDICT: FAIL\ntask-1: {MERGE_CONFLICT_MARK}\n")),
        )
        self.assertEqual(self.decide()["dispatches"][0]["task"], "merge-fix-w1")
        self.log(*gmu.done("merge-fix-w1", "a4", "merger", "DONE", self.report("fix1.md", "VERDICT: DONE\nRESOLVED: docs/x.md: both: merged both sides\n")))
        self.assertEqual(self.decide()["dispatches"][0]["task"], "merge-w1-2")

    def re_merge_fails(self, step_id, event_id):
        """The re-merge `step_id` FAILs on a conflict (no red gate): the next decide() decides the next round."""
        self.log(*gmu.done(step_id, event_id, "script", "FAIL", self.report(f"{step_id}.md", f"VERDICT: FAIL\ntask-2: {MERGE_CONFLICT_MARK}\n")))

    def merger_done(self, step_id, event_id):
        self.log(*gmu.done(step_id, event_id, "merger", "DONE", self.report(f"{step_id}.md", "VERDICT: DONE\nRESOLVED: docs/x.md: both: merged both sides\n")))

    def test_second_round_after_a_failed_remerge_ends_done(self):
        """C1/C3, the kata shape: FAIL, fix, FAIL again, second fix, DONE. Round 2 is merge-fix-w1-2 with re-merge merge-w1-2-2, the step ids stay unique and the wave ends DONE."""
        self.start_with_first_round()
        self.re_merge_fails("merge-w1-2", "a5")
        self.assertEqual(self.decide()["dispatches"][0]["task"], "merge-fix-w1-2")
        self.merger_done("merge-fix-w1-2", "a6")
        self.assertEqual(self.decide()["dispatches"][0]["task"], "merge-w1-2-2")
        self.log(*gmu.done("merge-w1-2-2", "a7", "script", "DONE", self.report("m3.md", "VERDICT: DONE\n")))
        r = self.decide()
        self.assertNotIn("merge-w1", [d["task"] for d in r.get("dispatches", [])])
        self.assertEqual(self.wave_verdict(), DONE)
        merges = [t for t in self.dispatched if t.startswith("merge")]
        self.assertEqual(merges, ["merge-fix-w1", "merge-w1-2", "merge-fix-w1-2", "merge-w1-2-2"])
        self.assertEqual(len(merges), len(set(merges)))

    def test_second_round_fail_goes_to_the_lead(self):
        """C3, blocked after the limit: round 2 is also FAIL (no red gate) with merge_fix_tries 2 -> ask_main, no third merger."""
        self.start_with_first_round()
        self.re_merge_fails("merge-w1-2", "a5")
        self.assertEqual(self.decide()["dispatches"][0]["task"], "merge-fix-w1-2")
        self.merger_done("merge-fix-w1-2", "a6")
        self.assertEqual(self.decide()["dispatches"][0]["task"], "merge-w1-2-2")
        self.re_merge_fails("merge-w1-2-2", "a7")
        r = self.decide()
        self.assertEqual(r["action"], "ask_main")
        self.assertNotIn("merge-fix-w1-3", self.dispatched)
        self.assertEqual(self.dispatched.count("merge-fix-w1-2"), 1)
        self.assertEqual(self.wave_verdict(), FAIL)
        self.assertIn("merge-w1-2-2", r["message"])

    def test_one_round_limit_asks_the_lead_after_the_first_fail(self):
        """C2: merge_fix_tries 1 keeps one round: the first re-merge FAIL goes to the lead, no second merger."""
        self.cfg(worktrees=True, merge_fix_tries=1)
        self.start_with_first_round()
        self.re_merge_fails("merge-w1-2", "a5")
        r = self.decide()
        self.assertEqual(r["action"], "ask_main")
        self.assertNotIn("merge-fix-w1-2", self.dispatched)


if __name__ == "__main__":
    unittest.main()
