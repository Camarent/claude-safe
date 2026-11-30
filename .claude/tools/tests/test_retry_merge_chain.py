"""retry of merge-w{N} also resets the fix-gate devs and the g-merges of that wave."""

import argparse
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import cli_orch, graph, graph_merge_fix, graph_merge_steps  # noqa: E402 sys.path set above
from pipeline.configuration import DONE  # noqa: E402 sys.path set above
from pipeline.steps import history  # noqa: E402 sys.path set above
from tests import test_graph_merge_units as gmu  # noqa: E402 sys.path set above

IDS = ("merge-w2", "fix-gate-w2", "merge-w2-g1", "fix-gate-w2-2", "merge-w2-g2")


class RetryMergeChain(unittest.TestCase):
    def test_fix_chain_reset(self):
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, True)
        os.makedirs(f"{t}/.work/s")
        ev = [{"ev": "report", "task": x, "id": x, "role": "script", "verdict": "FAIL", "file": "old.md"} for x in IDS]
        with open(f"{t}/.work/s/orch.jsonl", "w") as f:
            f.write("".join(json.dumps(e) + "\n" for e in ev))
        a = argparse.Namespace(cmd="retry", stage="s", dir=t, step="merge-w2", note="", from_step="")
        with contextlib.redirect_stdout(io.StringIO()):
            cli_orch.cmd_reset(a)
        with open(f"{t}/.work/s/orch.jsonl") as f:
            evs = [json.loads(x) for x in f if x.strip()]
        for sid in IDS:
            self.assertEqual([e for e in history(evs, sid) if e["ev"] == "report"], [], sid)


class SupersetFix(unittest.TestCase):
    def _fix(self, report):
        """Stage dir with a merge-fix-w2 report holding `report` lines; returns the args of graph_merge_fix._superset."""
        t = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, t, True)
        os.makedirs(f"{t}/.work/s")
        rep = f"{t}/fix.md"
        with open(rep, "w") as f:
            f.write(report)
        ev = [{"ev": "report", "task": "merge-fix-w2", "id": "merge-fix-w2", "role": "merger", "verdict": "DONE", "file": rep}]
        with open(f"{t}/.work/s/orch.jsonl", "w") as f:
            f.write("".join(json.dumps(e) + "\n" for e in ev))
        return argparse.Namespace(cmd="next", stage="s", dir=t)

    def test_superset_report_ends_fix(self):
        a = self._fix("VERDICT: DONE\nRESOLVED: docs/x.md: target: superset\n")
        with mock.patch.object(graph_merge_fix, "_stage_holds_jobs", return_value=True):
            self.assertTrue(graph_merge_fix._superset(a, 2))

    def test_superset_line_git_refutes_re_merges(self):
        a = self._fix("VERDICT: DONE\nRESOLVED: docs/x.md: target: superset\n")
        with mock.patch.object(graph_merge_fix, "_stage_holds_jobs", return_value=False):
            self.assertFalse(graph_merge_fix._superset(a, 2))

    def test_mixed_report_still_re_merges(self):
        a = self._fix("VERDICT: DONE\nRESOLVED: a.md: target: superset\nRESOLVED: b.md: both: merged\n")
        with mock.patch.object(graph_merge_fix, "_stage_holds_jobs", return_value=True):
            self.assertFalse(graph_merge_fix._superset(a, 2))

    def test_real_conflict_still_re_merges(self):
        a = self._fix("VERDICT: DONE\nRESOLVED: docs/x.md: both: merged both sides\n")
        self.assertFalse(graph_merge_fix._superset(a, 2))

    def test_word_superset_in_path_is_not_a_superset_line(self):
        a = self._fix("VERDICT: DONE\nRESOLVED: docs/superset-notes.md: both: merged\n")
        with mock.patch.object(graph_merge_fix, "_stage_holds_jobs", return_value=True):
            self.assertFalse(graph_merge_fix._superset(a, 2))


class GitScenario(gmu.Base):
    """Temp git repo helpers for the superset tests (no tests of its own)."""

    def one(self):
        (d,) = graph.decide(self.a)["dispatches"]
        return d

    def git(self, *args):
        return subprocess.run(["git", "-C", self.d, "-c", "user.name=t", "-c", "user.email=t@t", *args], capture_output=True, check=False)

    def scenario(self, stage_has_job):
        """Repo on the stage branch with docs/x.md; job/t changes it to v2. The stage holds v2 when stage_has_job, else v1."""
        self.git("init", "-q")
        Path(self.d, "docs").mkdir()
        Path(self.d, "docs", "x.md").write_text("v1\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.git("checkout", "-q", "-b", "job/t")
        Path(self.d, "docs", "x.md").write_text("v2\n", encoding="utf-8")
        self.git("commit", "-q", "-am", "job")
        self.git("checkout", "-q", "-")
        if stage_has_job:
            Path(self.d, "docs", "x.md").write_text("v2\n", encoding="utf-8")
            self.git("commit", "-q", "-am", "stage holds job")
        self.git("merge", "--squash", "job/t")
        return self.git("diff", "--cached", "--quiet").returncode  # 0: the job squash is empty on the stage


class SupersetMerge(GitScenario):
    """Haiku merge path (no worktrees): a real temp git repo holds the job change or not; the merge-fix report decides whether the wave re-merges."""

    def setUp(self):
        super().setUp()
        self.cfg(worktrees=False)
        self.tasks(gmu.NOFLAGS + " no-index")
        self.patch(graph_merge_steps, "_has_job_branches", return_value=True)
        self.patch(graph_merge_steps, "job_info", return_value={"branch": "job/t", "repos": {"main": self.d}})
        self.patch(graph_merge_fix, "job_info", return_value={"branch": "job/t", "repos": {"main": self.d}})
        self.patch(graph_merge_fix, "job_info", return_value={"branch": "job/t", "repos": {"main": self.d}})  # the superset check reads it here
        self.patch(graph, "_unmerged_done", return_value=[])
        self.patch(graph_merge_steps, "run_index", return_value=0)

    def merge_fix_report(self, line):
        """Haiku merge FAILs, Sonnet merge-fix DONE with `line`: -> the next decide() dispatches."""
        rep = self.w / "m1.md"
        rep.write_text("VERDICT: FAIL\n", encoding="utf-8")
        self.log(*gmu.passed("task-1", "a1"), *gmu.done("merge-w1", "a3", "merger", "FAIL", str(rep)))
        d = self.one()
        self.assertEqual((d["task"], d["model"]), ("merge-fix-w1", "sonnet"))
        self.assertIn("superset", d["prompt"])
        fix = self.w / "fix.md"
        fix.write_text(f"VERDICT: DONE\n{line}\n", encoding="utf-8")
        self.log(*gmu.done("merge-fix-w1", "a4", "merger", "DONE", str(fix)))
        return [x["task"] for x in graph.decide(self.a).get("dispatches", [])]

    def test_superset_on_stage_ends_wave_without_re_merge(self):
        self.assertEqual(self.scenario(stage_has_job=True), 0)
        self.assertNotIn("merge-w1-2", self.merge_fix_report("RESOLVED: docs/x.md: target: superset"))
        self.assertEqual(self.wave_verdict(), DONE)  # the wave's merge step is recorded DONE, not left on the FAIL

    def wave_verdict(self):
        return graph.last_verdict(graph.read_jsonl(str(self.w / "orch.jsonl")), "merge-w1")

    def test_job_change_not_on_stage_still_re_merges(self):
        self.assertNotEqual(self.scenario(stage_has_job=False), 0)
        self.assertIn("merge-w1-2", self.merge_fix_report("RESOLVED: docs/x.md: both: merged both sides"))

    def test_superset_line_without_job_on_stage_re_merges(self):
        """The merger's word alone does not end the fix: git sees the job change missing from the stage, so the re-merge runs."""
        self.assertNotEqual(self.scenario(stage_has_job=False), 0)
        self.assertIn("merge-w1-2", self.merge_fix_report("RESOLVED: docs/x.md: target: superset"))

    def test_unrelated_unmerged_branch_does_not_block(self):
        """A branch of no member of the wave, unmerged on the stage, does not stop the superset route: only the wave's job branches are checked."""
        self.assertEqual(self.scenario(stage_has_job=True), 0)
        self.git("reset", "-q", "--hard")
        self.git("checkout", "-q", "-b", "job/other", "HEAD~1")
        Path(self.d, "other.md").write_text("x\n", encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "other")
        self.git("checkout", "-q", "-")
        self.assertNotIn("merge-w1-2", self.merge_fix_report("RESOLVED: docs/x.md: target: superset"))


class SupersetScript(GitScenario):
    """Worktree mode (Base default): a script merge FAILs, the Sonnet fix says superset and git confirms it: the script step still runs, it removes the job worktrees."""

    def setUp(self):
        super().setUp()
        self.tasks(gmu.NOFLAGS + " no-index")
        self.patch(graph_merge_steps, "_has_job_branches", return_value=True)
        self.patch(graph_merge_steps, "job_info", return_value={"branch": "job/t", "repos": {"main": self.d}})
        self.patch(graph_merge_fix, "job_info", return_value={"branch": "job/t", "repos": {"main": self.d}})
        self.patch(graph_merge_fix, "job_info", return_value={"branch": "job/t", "repos": {"main": self.d}})  # the superset check reads it here
        self.patch(graph, "_unmerged_done", return_value=[])
        self.patch(graph_merge_steps, "_already_merged", return_value=False)
        self.patch(graph_merge_steps, "run_index", return_value=0)

    def test_superset_on_stage_runs_script_step_to_remove_worktrees(self):
        self.assertEqual(self.scenario(stage_has_job=True), 0)
        self.log(*gmu.passed("task-1", "a1"))
        self.assertEqual(self.one()["task"], "merge-w1")
        rep = self.w / "m1.md"
        rep.write_text("VERDICT: FAIL\n", encoding="utf-8")
        self.log(*gmu.done("merge-w1", "a3", "script", "FAIL", str(rep)))
        d = self.one()
        self.assertEqual(d["task"], "merge-fix-w1")
        self.assertIn("no cleanup", d["prompt"])
        fix = self.w / "fix.md"
        fix.write_text("VERDICT: DONE\nRESOLVED: docs/x.md: target: superset\n", encoding="utf-8")
        self.log(*gmu.done("merge-fix-w1", "a4", "merger", "DONE", str(fix)))
        d = self.one()
        self.assertEqual((d["task"], d["agent"], d["why"]), ("merge-w1-2", "script", "merge by script, the stage holds the job"))


if __name__ == "__main__":
    unittest.main()
