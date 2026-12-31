"""C1/C2: after a merger DONE report, merger_path accepts it only when every job branch of the wave is an ancestor of the stage branch (_all_ancestors); a missing one turns the DONE into a FAIL-like continue (merge-b<N>-2 runs again)."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import graph, graph_merge_fix, graph_merge_steps
from pipeline.configuration import DONE, FAIL, MERGE_CONFLICT_MARK, MERGE_RED_MARK
from tests.support import graph_units as gmu

TASKS = """| task | what | owner | price | review |
|---|---|---|---|---|
| task-1 | a | dev | 1 | task |
| task-2 | b | dev | 1 | task |

## Graph
Graph: depends
flags: {flags}
PRE-APPROVED: master merge
"""


class AncestorCheck(gmu.Base):
    """Worktree mode, real temp git repo: job/task-1 and job/task-2 both edit docs/x.md; the stage merges job/task-1 (a real merge, so an ancestor) and job/task-2 only in the all-ancestors test."""

    def setUp(self):
        super().setUp()
        (self.w / "TASKS.md").write_text(TASKS.format(flags=gmu.NOFLAGS + " no-index"), encoding="utf-8")
        self.patch(graph_merge_steps, "_has_job_branches", return_value=True)
        self.patch(graph_merge_steps, "job_info", side_effect=self.info)
        self.patch(graph_merge_fix, "job_info", side_effect=self.info)  # _job_branches reads it here
        self.patch(graph_merge_fix, "already_merged", return_value=False)
        self.patch(graph_merge_fix, "already_merged", return_value=False)
        self.patch(graph, "_unmerged_done", return_value=[])
        self.patch(graph_merge_steps, "run_index", return_value=0)

    def info(self, a, tid, create=False):
        return {"branch": f"job/{tid}", "repos": {"main": self.d}} if tid in ("task-1", "task-2") else None

    def git(self, *args):
        return subprocess.run(["git", "-C", self.d, "-c", "user.name=t", "-c", "user.email=t@t", *args], capture_output=True, check=False)

    def scenario(self, merge_second):
        """Repo on the stage branch; both job branches edit docs/x.md. job/task-1 is merged into the stage; job/task-2 only when merge_second (conflict resolved by hand)."""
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
        if merge_second:
            self.git("merge", "--no-ff", "job/task-2", "-m", "m2")  # conflicts on docs/x.md
            Path(self.d, "docs", "x.md").write_text("t1+t2\n", encoding="utf-8")
            self.git("add", "-A")
            self.git("commit", "-q", "-m", "m2")
        return stage

    def merger_done(self, line):
        """merge-b1 FAILs on a conflict, the Sonnet merger reports DONE with `line`: -> the next decide()."""
        rep = self.w / "m1.md"
        rep.write_text(f"VERDICT: FAIL\ntask-1: {MERGE_CONFLICT_MARK}\n", encoding="utf-8")
        self.log(*gmu.passed("task-1", "a1"), *gmu.passed("task-2", "a2"), *gmu.done("merge-b1", "a3", "script", "FAIL", str(rep), ["task-1", "task-2"]))
        d = graph.decide(self.a)["dispatches"][0]
        self.assertEqual((d["task"], d["agent"]), ("merge-fix-b1", "merger"))
        fix = self.w / "fix.md"
        fix.write_text(f"VERDICT: DONE\n{line}\n", encoding="utf-8")
        self.log(*gmu.done("merge-fix-b1", "a4", "merger", "DONE", str(fix)))
        return graph.decide(self.a)

    def wave_verdict(self):
        return graph_merge_steps.last_verdict(graph.read_jsonl(str(self.w / "orch.jsonl")), "merge-b1")

    def test_unmerged_job_branch_turns_the_done_into_a_remerge(self):
        """C2: two jobs edited one file, the merger reports DONE, but job/task-2 is not in the stage: the check catches it, merge-b1-2 runs again instead of trusting the report."""
        self.scenario(merge_second=False)
        r = self.merger_done("RESOLVED: docs/x.md: both: merged both sides")
        (d,) = r["dispatches"]
        self.assertEqual((d["task"], d["agent"], d["why"]), ("merge-b1-2", "script", "merge by script, after the fix"))
        rep = self.w / "m2.md"
        rep.write_text("VERDICT: DONE\n", encoding="utf-8")
        self.log(*gmu.done("merge-b1-2", "a5", "script", "DONE", str(rep)))  # the re-merge ends DONE, but job/task-2 is not in the stage
        graph.decide(self.a)
        self.assertNotIn("ancestors", [e.get("why") for e in graph.read_jsonl(str(self.w / "orch.jsonl"))])
        self.assertEqual(self.wave_verdict(), FAIL)  # the merger's DONE was not accepted

    def test_all_job_branches_ancestors_trusts_the_done(self):
        """Every job branch is an ancestor of the stage: the re-merge merge-b1-2 still runs (it re-runs the gates), and the DONE is recorded only after it ends DONE."""
        self.scenario(merge_second=True)
        r = self.merger_done("RESOLVED: docs/x.md: both: merged both sides")
        (d,) = r["dispatches"]
        self.assertEqual((d["task"], d["agent"], d["why"]), ("merge-b1-2", "script", "merge by script, after the fix"))
        self.log(*gmu.done("merge-b1-2", "a5", "script", "DONE", str(self.w / "m2.md")))
        r = graph.decide(self.a)
        self.assertNotIn("merge-b1-2", [x["task"] for x in r.get("dispatches", [])])
        self.assertEqual(self.wave_verdict(), DONE)
        (rec,) = [e for e in graph.read_jsonl(str(self.w / "orch.jsonl")) if e.get("why") == "ancestors"]
        self.assertEqual((rec["task"], rec["verdict"]), ("merge-b1", DONE))

    def test_all_ancestors_with_red_gate_dispatches_fix_gate(self):
        """Every job branch is an ancestor but the re-merge leaves the gate red (MERGE_RED_MARK): no DONE is trusted, a fix-gate dev runs instead."""
        self.scenario(merge_second=True)
        r = self.merger_done("RESOLVED: docs/x.md: both: merged both sides")
        (d,) = r["dispatches"]
        self.assertEqual(d["task"], "merge-b1-2")
        rep = self.w / "m2.md"
        rep.write_text(f"VERDICT: FAIL\n{MERGE_RED_MARK} (branches kept)\n", encoding="utf-8")
        self.log(*gmu.done("merge-b1-2", "a5", "script", "FAIL", str(rep), ["task-1", "task-2"]))
        r = graph.decide(self.a)
        (d,) = r["dispatches"]
        self.assertEqual((d["task"], d["agent"]), ("fix-gate-b1", "dev"))
        self.assertEqual(self.wave_verdict(), FAIL)  # the ancestors DONE record was not written
        self.assertNotIn("ancestors", [e.get("why") for e in graph.read_jsonl(str(self.w / "orch.jsonl"))])

    def test_second_round_ancestor_record_id_carries_the_round_tag(self):
        """C2, round 2: the first re-merge FAILs on a conflict, merger round 2 reports DONE, its re-merge merge-b1-2-2 ends DONE. The ancestor record id uses the round tag (ancestor-merge-b1-2-<n>), not the plain wave tag; its task stays the wave step merge-b1, which wave_verdict reads, so the wave still ends DONE."""
        self.scenario(merge_second=True)
        r = self.merger_done("RESOLVED: docs/x.md: both: merged both sides")
        self.assertEqual(r["dispatches"][0]["task"], "merge-b1-2")
        rep = self.w / "m2.md"
        rep.write_text(f"VERDICT: FAIL\ntask-2: {MERGE_CONFLICT_MARK}\n", encoding="utf-8")
        self.log(*gmu.done("merge-b1-2", "a5", "script", "FAIL", str(rep), ["task-1", "task-2"]))
        r = graph.decide(self.a)
        self.assertEqual((r["dispatches"][0]["task"], r["dispatches"][0]["agent"]), ("merge-fix-b1-2", "merger"))
        fix2 = self.w / "fix2.md"
        fix2.write_text("VERDICT: DONE\nRESOLVED: docs/x.md: both: merged both sides\n", encoding="utf-8")
        self.log(*gmu.done("merge-fix-b1-2", "a6", "merger", "DONE", str(fix2)))
        r = graph.decide(self.a)
        self.assertEqual(r["dispatches"][0]["task"], "merge-b1-2-2")
        self.log(*gmu.done("merge-b1-2-2", "a7", "script", "DONE", str(self.w / "m3.md")))
        graph.decide(self.a)
        self.assertEqual(self.wave_verdict(), DONE)
        recs = [e for e in graph.read_jsonl(str(self.w / "orch.jsonl")) if e.get("why") == "ancestors"]
        self.assertEqual(len(recs), 1, recs)
        rec = recs[0]
        self.assertEqual(rec["task"], "merge-b1")
        self.assertTrue(rec["id"].startswith("ancestor-merge-b1-2-"), rec["id"])

    def test_no_git_repo_is_not_trusted(self):
        self.assertFalse(graph_merge_fix._all_ancestors(self.a, [{"id": "task-1"}, {"id": "task-2"}]))


if __name__ == "__main__":
    unittest.main()
