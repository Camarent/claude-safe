"""Task gates (on by default with gates and worktrees): the driver runs the full gate set once per dev DONE; red goes back to the dev, never to the reviewer."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import taskgates
from pipeline import briefs, gate_record, steps_gate, worktree_base, worktree_marks
from pipeline.configuration.layout import SCOPE_WHY
from tests.support.gate_record import make_repo
from tests.support.task_gates import GATE_WHY, TASK, _SeqBase, dev, done, ev, gate, gate_rep


def scope(rid):
    """The scope-list script dispatch (always DONE) that follows the gates."""
    return ev("dispatch", id=rid, agent="script", role="script", model=None, why=SCOPE_WHY)


class RedGateEnvironmentTest(unittest.TestCase):
    def test_a_red_gate_names_the_process_environment_and_a_green_one_does_not(self):
        env = {"TZ": "UTC", "GIT_DIR": "x", "APP_DB": "db", "OTHER": "no"}
        text = taskgates._extra(False, env, "/w", lambda *a: "hooks\n", ["APP_DB"])
        for line in ("cwd: /w", "git core.hooksPath: hooks", "TZ=UTC", "GIT_DIR=x", "APP_DB=db"):
            self.assertIn(line, text)
        self.assertNotIn("OTHER", text)
        self.assertEqual(taskgates._extra(True, env, "/w", lambda *a: ""), "")


class GateSequenceTest(_SeqBase):
    def test_gate_step_follows_done_and_green_test_run(self):
        r = self.nxt([dev("a1"), done("a1")])
        self.assertEqual((r["role"], r["why"]), ("script", GATE_WHY))
        self.assertIn(f"audit/taskgates.py --stage s --task {TASK['id']}", r["prompt"])
        self.cfg(testrun=True)
        r = self.nxt([dev("a1"), done("a1")])
        self.assertIn("testrun.py", r["prompt"])  # the Test lines first
        test = ev("dispatch", id="a2", agent="script", role="script", model=None, why="test run (x)")
        r = self.nxt([dev("a1"), done("a1"), test, gate_rep("a2", "DONE")])
        self.assertEqual(r["why"], GATE_WHY)

    def test_no_gate_step_without_gates_or_worktrees_or_after_escalate(self):
        self.cfg(gates=[])  # no gates: nothing to run
        self.assertEqual(self.nxt([dev("a1"), done("a1")])["why"], SCOPE_WHY)  # the scope list comes first, then the review
        self.cfg(worktrees=False)  # no job worktree: the dev runs the gates itself
        self.assertNotEqual(self.nxt([dev("a1"), done("a1")]).get("why"), GATE_WHY)
        self.cfg()
        esc = ev("report", id="a1", role="dev", verdict="ESCALATE", file="d.md")
        self.assertEqual(self.who(self.nxt([dev("a1"), esc])), ("dispatch", "dev", "sonnet"))  # E1(b)

    def test_green_gates_go_to_the_reviewer(self):
        mine = [dev("a1"), done("a1"), gate("a2"), gate_rep("a2", "DONE"), scope("a3"), gate_rep("a3", "DONE")]
        self.assertEqual(self.who(self.nxt(mine)), ("dispatch", "reviewer", "haiku"))

    def test_red_goes_back_to_dev_with_output_and_skips_review(self):
        r = self.nxt([dev("a1"), done("a1"), gate("a2"), gate_rep("a2", "FAIL", "g1.md")])
        self.assertEqual((self.who(r), r["free"]), (("dispatch", "dev", "haiku"), True))
        self.assertIn("Rework: fix the findings in g1.md first.", r["prompt"])

    def test_ladder_two_free_rounds_then_sonnet_then_the_top_model_then_lead(self):
        f1, f2, f3 = (str(Path(self.d, f"g{i}.md")) for i in (1, 2, 3))
        for i, f in enumerate((f1, f2, f3), 1):
            Path(f).write_text(f"VERDICT: FAIL\ngate lint: FAILED (1s) lint\n  error {i}\n", encoding="utf-8")
        m = [dev("a1"), done("a1"), gate("a2"), gate_rep("a2", "FAIL", f1)]
        m += [dev("a3", free=True), done("a3"), gate("a4"), gate_rep("a4", "FAIL", f2)]
        r = self.nxt(m)
        self.assertEqual((self.who(r), r["free"]), (("dispatch", "dev", "sonnet"), True))  # second free round: 2 red gates reach E1(a)
        m += [dev("a5", free=True), done("a5"), gate("a6"), gate_rep("a6", "FAIL", f3)]
        r = self.nxt(m)
        self.assertEqual((self.who(r), r["free"]), (("dispatch", "dev", "sonnet"), False))  # third red: Sonnet, counts as a try
        allf = r["prompt"].split("fix the findings in ")[1].split(" first")[0]
        text = Path(allf).read_text(encoding="utf-8")
        self.assertIn("error 3", text)
        self.assertTrue(f1 in text and f2 in text)  # the reds before it by their files
        m += [dev("a9", "sonnet"), done("a9"), gate("a10"), gate_rep("a10", "FAIL", f3)]
        self.assertEqual(self.who(self.nxt(m)), ("dispatch", "dev", "opus"))
        m += [dev("b1", "opus", free=True), done("b1"), gate("b2"), gate_rep("b2", "FAIL", f3)]
        self.assertEqual(self.nxt(m)["action"], "ask_main")

    def review_rework(self, model="sonnet"):
        """-> the events up to the red gates of a dev rework that answers a review FAIL, after two gate reds the dev had fixed before."""
        reds = [dev("a1"), done("a1"), gate("a2"), gate_rep("a2", "FAIL"), dev("a3", free=True), done("a3"), gate("a4"), gate_rep("a4", "FAIL")]
        green = [dev("a5", model, free=True), done("a5"), gate("a6"), gate_rep("a6", "DONE")]
        review = [
            ev("dispatch", id="a7", agent="reviewer", role="reviewer", model="haiku"),
            ev("report", id="a7", role="reviewer", verdict="FAIL", file="r.md"),
            ev("dispatch", id="a8", agent="script", role="script", model=None, why="escalation gate (lp judge)"),
            ev("report", id="a8", role="script", verdict="DONE", file="j.md"),
        ]
        return [*reds, *green, *review, dev("a9", model), done("a9"), gate("b1"), gate_rep("b1", "FAIL", "mypy.md")]

    def test_a_gate_the_rework_of_a_review_broke_goes_back_to_the_dev(self):
        """The reds before the review are fixed: a new one, such as a type error of the rework, is the dev's to fix, also when that dev is Sonnet."""
        for model in ("haiku", "sonnet"):
            r = self.nxt(self.review_rework(model))
            self.assertEqual(self.who(r)[:2], ("dispatch", "dev"), model)
            self.assertTrue(r["free"])
            self.assertIn("mypy.md", r["prompt"])

    def test_a_gate_still_red_after_that_round_goes_to_the_top_model_then_the_lead(self):
        evs = [*self.review_rework(), dev("b2", "sonnet", free=True), done("b2"), gate("b3"), gate_rep("b3", "FAIL")]
        self.assertEqual(self.who(self.nxt(evs)), ("dispatch", "dev", "opus"))
        evs += [dev("b4", "opus", free=True), done("b4"), gate("b5"), gate_rep("b5", "FAIL")]
        r = self.nxt(evs)
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("task gates still red after the whole dev ladder", r["message"])

    def test_a_rework_without_new_dev_done_does_not_rerun_gates(self):
        mine = [dev("a1"), done("a1"), gate("a2"), gate_rep("a2", "DONE")]
        self.assertNotEqual(self.nxt(mine).get("why"), GATE_WHY)

    def test_blocked_gates_ask_the_lead(self):
        self.assertEqual(self.nxt([dev("a1"), done("a1"), gate("a2"), gate_rep("a2", "BLOCKED")])["action"], "ask_main")

    def test_brief_sentence_depends_on_gates_and_worktrees(self):
        self.assertIn("The driver runs these gates after you report, not you", briefs.gates_note(self.a))
        self.assertNotIn("Gates:", briefs.gates_note(self.a))
        self.assertIn("run only the build part of that gate before any test that loads the artifact", briefs.gates_note(self.a))
        self.assertIn("lint: `true`", briefs.gates_note(self.a))  # the gate name and command are named
        self.cfg(worktrees=False)
        self.assertIn("one `Gates:` line", briefs.gates_note(self.a))
        self.cfg(gates=[])
        self.assertIn("the project check command (TEAM.md, CLAUDE.md or README names it) must be green before DONE", briefs.gates_note(self.a))

    def test_dev_done_without_gates_line_is_fine_with_driver_gates(self):
        rep = Path(self.d, "d.md")
        rep.write_text("VERDICT: DONE\n", encoding="utf-8")
        e = ev("report", id="a1", role="dev", verdict="DONE", file=str(rep))
        r = self.nxt([dev("a1"), e, gate("a2"), gate_rep("a2", "DONE"), scope("a3"), gate_rep("a3", "DONE")])
        self.assertEqual(r["agent"], "reviewer")


class TaskGatesScriptTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        Path(self.d, "pipeline.local.json").write_text(
            json.dumps({"worktrees": True, "gate_flake_rerun": False, "gates": [{"name": "lint", "cmd": "mylint"}]}), encoding="utf-8"
        )
        self.ran: list = []
        self.base_rc = 0  # result on the stage base (the main checkout, self.d)
        self.base_ok = True  # the main checkout is a fair base (clean, on the stage branch)
        self.job_out = self.base_out = "boom\n"  # gate output of the job run and of the stage base run

    def runner(self, cmd, **kw):
        self.ran.append(kw["cwd"])
        if kw["cwd"] == "/job":
            return SimpleNamespace(returncode=self.rc, stdout=self.job_out, stderr="")
        return SimpleNamespace(returncode=self.base_rc, stdout=self.base_out, stderr="")

    def run_it(self, rc=0, sha="aaaa"):
        self.rc = rc
        patches = [
            mock.patch.object(taskgates.testrun, "workdir", return_value="/job"),
            mock.patch.object(taskgates, "content_sha", return_value=sha),
            mock.patch.object(taskgates, "no_change", return_value=False),
            mock.patch.object(taskgates, "_base_problem", side_effect=lambda *a, **k: "" if self.base_ok else "the main checkout has uncommitted changes"),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return taskgates.run("s", "task-1", self.d, runner=self.runner)

    def test_runs_in_job_worktree_and_skips_unchanged_content(self):
        v, text = self.run_it()
        self.assertEqual((v, self.ran), ("DONE", ["/job"]))
        v, text = self.run_it()
        self.assertIn("unchanged", text)
        self.assertEqual(len(self.ran), 1)  # not run again
        v, _ = self.run_it(sha="bbbb")
        self.assertEqual((v, len(self.ran)), ("DONE", 2))  # changed content runs again

    def test_red_run_reports_gate_and_is_not_remembered(self):
        v, text = self.run_it(rc=1)
        self.assertEqual(v, "FAIL")
        self.assertIn("gate lint: FAILED", text)
        v, _ = self.run_it(rc=1)
        self.assertEqual(self.ran.count("/job"), 2)

    def set_cfg(self, **kw):
        Path(self.d, "pipeline.local.json").write_text(json.dumps({"worktrees": True, "gates": [{"name": "lint", "cmd": "mylint"}], **kw}), encoding="utf-8")

    def test_red_that_is_green_on_an_unchanged_rerun_is_a_flake_not_the_tasks_failure(self):
        self.set_cfg()
        outputs = iter([(1, "FAILED tests/test_a.py::test_x - boom\n"), (0, "ok\n")])

        def runner(cmd, **kw):
            self.ran.append(kw["cwd"])
            rc, out = next(outputs) if kw["cwd"] == "/job" else (0, "ok")
            return SimpleNamespace(returncode=rc, stdout=out, stderr="")

        self.rc = 1
        with (
            mock.patch.object(taskgates.testrun, "workdir", return_value="/job"),
            mock.patch.object(taskgates, "content_sha", return_value="aaaa"),
            mock.patch.object(taskgates, "no_change", return_value=False),
            mock.patch.object(taskgates, "_base_problem", return_value=""),
        ):
            v, text = taskgates.run("s", "task-1", self.d, runner=runner)
        self.assertEqual(v, "DONE", text)
        self.assertIn("gate lint: flaky, red once and green on an unchanged rerun, not counted: mylint", text)
        self.assertEqual(self.ran.count("/job"), 2)  # once more, unchanged

    def test_red_on_both_runs_stays_the_tasks_failure_and_the_rerun_is_one(self):
        self.set_cfg()
        v, text = self.run_it(rc=1)
        self.assertEqual(v, "FAIL", text)
        self.assertNotIn("flaky", text)
        self.assertEqual(self.ran.count("/job"), 2)

    def test_rerun_is_off_by_setting_and_never_for_timeouts(self):
        v, _ = self.run_it(rc=1)  # setUp config: gate_flake_rerun false
        self.assertEqual((v, self.ran.count("/job")), ("FAIL", 1))
        self.set_cfg()
        self.ran.clear()
        v, _ = self.run_it(rc=124, sha="s9")
        self.assertEqual((v, self.ran.count("/job")), ("FAIL", 1))

    def test_a_write_through_a_nested_repo_link_fails_before_any_gate_runs(self):
        self.rc = 0
        with (
            mock.patch.object(taskgates.testrun, "workdir", return_value="/job"),
            mock.patch.object(taskgates.testrun, "outside_writes", return_value="FAIL: path outside this task's worktree: x"),
        ):
            v, text = taskgates.run("s", "task-1", self.d, runner=self.runner)
        self.assertEqual((v, getattr(self, "ran", [])), ("FAIL", []))
        self.assertIn("path outside", text)

    def test_unchanged_job_worktree_skips_the_gates(self):
        self.rc = 1
        with (
            mock.patch.object(taskgates.testrun, "workdir", return_value="/job"),
            mock.patch.object(taskgates, "no_change", return_value=True),
        ):
            v, text = taskgates.run("s", "task-1", self.d, runner=self.runner)
        self.assertEqual((v, getattr(self, "ran", [])), ("DONE", []))
        self.assertIn("no change against its base", text)

    def test_no_change_needs_base_commit_and_a_clean_tree_in_every_repo(self):
        parts = [("", self.d, "/job"), ("workspace/c", "/main-c", "/job/c")]
        heads = {"/job": "aa", "/main": "aa", self.d: "aa", "/job/c": "bb", "/main-c": "bb"}

        def git(w, *a):
            return heads.get(w, "")

        dirty: list = []
        with (
            mock.patch.object(worktree_base, "live_job", return_value={"base": "stage/s"}),
            mock.patch.object(worktree_marks, "task_parts", return_value=({}, "job", parts)),
            mock.patch.object(worktree_marks, "dirty_tree", side_effect=lambda w, r: dirty),
        ):
            self.assertTrue(taskgates.no_change(self.d, "s", "task-1", git))
            heads["/job/c"] = "cc"  # the nested worktree has a commit
            self.assertFalse(taskgates.no_change(self.d, "s", "task-1", git))
            heads["/job/c"] = "bb"
            dirty.append(" M f")
            self.assertFalse(taskgates.no_change(self.d, "s", "task-1", git))
        with mock.patch.object(worktree_base, "live_job", return_value=None):
            self.assertFalse(taskgates.no_change(self.d, "s", "task-1", git))
        with mock.patch.object(worktree_base, "live_job", side_effect=RuntimeError("git timed out")):  # a git that cannot answer: run the gates
            self.assertFalse(taskgates.no_change(self.d, "s", "task-1", git))
        heads["/job/c"] = "bb"
        dirty.clear()
        with (
            mock.patch.object(worktree_base, "live_job", return_value={"base": "stage/s"}),
            mock.patch.object(worktree_marks, "task_parts", return_value=({}, "job", parts)),
            mock.patch.object(worktree_marks, "dirty_tree", return_value=[]),
        ):
            self.assertFalse(
                taskgates.no_change(self.d, "s", "task-1", lambda w, *a: None if a[0] == "status" else heads.get(w, ""))
            )  # git cannot say: not clean

    def test_base_problem_needs_the_stage_branch_and_a_clean_tree(self):
        calls = {"branch": "dev", "status": ""}

        def git(root, *a):
            return calls[a[0] if a[0] != "branch" else "branch"]

        cfg = {"branch_work": "dev"}
        self.assertEqual(taskgates._base_problem(cfg, self.d, "s", git=git), "")
        calls["status"] = " M f"
        self.assertTrue(taskgates._base_problem(cfg, self.d, "s", git=git))
        calls.update(status="", branch="stage/s")
        self.assertTrue(taskgates._base_problem(cfg, self.d, "s", git=git))

    def test_base_problem_with_real_git(self):  # gitx output keeps its trailing newline: the branch name must still match
        repo = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, repo, True)

        def sh(*a):
            subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)

        sh("init", "-q", "-b", "dev")
        Path(repo, "f").write_text("x", encoding="utf-8")
        sh("add", "f")
        sh("commit", "-qm", "i")
        cfg = {"branch_work": "dev"}
        self.assertEqual(taskgates._base_problem(cfg, repo, "s"), "")
        Path(repo, "f").write_text("y", encoding="utf-8")
        self.assertTrue(taskgates._base_problem(cfg, repo, "s"))  # dirty
        sh("checkout", "-q", "--", "f")
        sh("checkout", "-q", "-b", "other")
        self.assertTrue(taskgates._base_problem(cfg, repo, "s"))  # not the work branch

    def test_a_gate_red_on_the_base_too_stays_red_and_the_base_is_not_asked(self):
        self.base_rc = 1
        self.set_cfg(gate_base_check=True, gate_collision_reruns=1)  # a project may still set the removed settings: they excuse nothing
        self.job_out = self.base_out = "FAILED tests/test_a.py::test_x\n"
        v, text = self.run_it(rc=1)
        self.assertEqual((v, self.ran), ("FAIL", ["/job", "/job"]), text)

    def test_green_run_does_not_touch_the_base(self):
        self.run_it(rc=0)
        self.assertEqual(self.ran, ["/job"])

    def test_each_gate_command_is_logged_with_seconds_and_the_flaky_flag(self):
        Path(self.d, "pipeline.local.json").write_text(
            json.dumps({"worktrees": True, "gates": [{"name": "lint", "cmd": "mylint"}, {"name": "audit", "cmd": "myaudit"}]}), encoding="utf-8"
        )

        def runner(cmd, **kw):
            self.ran.append(cmd[-1])
            flaked = cmd[-1] == "myaudit" and self.ran.count("myaudit") > 1
            return SimpleNamespace(returncode=0 if flaked else 1, stdout="x\n", stderr="")

        os.makedirs(f"{self.d}/.work/s")
        with (
            mock.patch.object(taskgates.testrun, "workdir", return_value="/job"),
            mock.patch.object(taskgates, "content_sha", return_value="dddd"),
            mock.patch.object(taskgates, "no_change", return_value=False),
            mock.patch.object(taskgates, "_base_problem", return_value=""),
        ):
            taskgates.run("s", "task-1", self.d, runner=runner)
        recs = [json.loads(x) for x in open(f"{self.d}/.work/s/metrics.jsonl", encoding="utf-8")]
        self.assertEqual(
            [(r["ev"], r["kind"], r["task"], r["gate"], r["rc"]) for r in recs],
            [("gate_cmd", "task", TASK["id"], "lint", 1), ("gate_cmd", "task", TASK["id"], "audit", 0)],  # green on its rerun: rc 0
        )
        self.assertTrue(all(isinstance(r["seconds"], (int, float)) for r in recs))
        self.assertEqual([bool(r.get("flaky")) for r in recs], [False, True])

    def _reuse_metrics(self, cfg, reused):
        self.rc = 0  # every fresh gate command is green in the job worktree
        Path(self.d, "pipeline.local.json").write_text(
            json.dumps({"worktrees": True, "gates": [{"name": "lint", "cmd": "mylint"}, {"name": "audit", "cmd": "myaudit"}], **cfg}),
            encoding="utf-8",
        )
        os.makedirs(f"{self.d}/.work/s")
        with (
            mock.patch.object(taskgates.testrun, "workdir", return_value="/job"),
            mock.patch.object(taskgates, "content_sha", return_value="eeee"),
            mock.patch.object(taskgates, "no_change", return_value=False),
            mock.patch.object(taskgates, "_base_problem", return_value=""),
            mock.patch.object(taskgates.gate_record, "passed_gates", return_value=reused),  # the green-record lookup is the boundary
        ):
            v, text = taskgates.run("s", "task-1", self.d, runner=self.runner)
        recs = [json.loads(x) for x in open(f"{self.d}/.work/s/metrics.jsonl", encoding="utf-8")]
        return v, text, sorted((r["gate"], r["skipped"]) for r in recs)

    def test_reused_gate_is_logged_skipped_and_fresh_gate_is_not(self):
        rec = {"ts": 0, "tree": "t" * 40}
        v, text, logged = self._reuse_metrics({}, {"mylint": rec})
        self.assertEqual((v, logged), ("DONE", [("audit", False), ("lint", True)]))
        self.assertIn("2 of 2 commands passed", text)  # the verdict text of a reused command is unchanged

    def test_gate_reuse_off_logs_every_command_as_run(self):
        rec = {"ts": 0, "tree": "t" * 40}
        v, _text, logged = self._reuse_metrics({"gate_reuse": False}, {"mylint": rec})
        self.assertEqual((v, logged), ("DONE", [("audit", False), ("lint", False)]))

    def test_a_metrics_write_failure_does_not_stop_the_gates(self):
        os.makedirs(f"{self.d}/.work/s")
        os.makedirs(f"{self.d}/.work/s/metrics.jsonl")  # a directory: the append fails
        v, _ = self.run_it()
        self.assertEqual(v, "DONE")

    def test_no_job_worktree_is_blocked(self):
        with mock.patch.object(taskgates.testrun, "workdir", return_value=None):
            self.assertEqual(taskgates.run("s", TASK["id"], self.d)[0], "BLOCKED")


class StraightToSonnetTest(_SeqBase):
    """A first-run no-edit ESCALATE skips the Haiku retry and the local judge gate; a PLAN GAP goes to no dev at all."""

    def esc(self, text):
        f = Path(self.d, "esc.md")
        f.write_text(text, encoding="utf-8")
        return ev("report", id="a1", role="dev", verdict="ESCALATE", file=str(f))

    def test_plan_gap_goes_to_the_plan_fix_even_with_judge_on(self):
        self.cfg(gate=True)
        r = self.nxt([dev("a1"), self.esc("VERDICT: ESCALATE\nESCALATE: PLAN GAP: no unit in records, core.js:12\n")])
        self.assertEqual(self.who(r), ("dispatch", "architect", None))  # no judge script in between
        self.assertIn("no unit in records, core.js:12", r["prompt"])

    def test_plan_gap_after_the_plan_fix_asks_the_lead_with_the_text(self):
        e = self.esc("ESCALATE: PLAN GAP: no unit in records, core.js:12\n")
        fixed = ev("report", id="a0", role="architect", verdict="DONE", file="p.md")
        r = self.nxt([fixed, dev("a1"), e])
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("PLAN GAP again after the architect fix: no unit in records", r["message"])

    def test_escalate_with_reason_goes_to_sonnet_once(self):
        # E1(b): a dev ESCALATE naming a reason moves the step to Sonnet
        r = self.nxt([dev("a1"), self.esc("ESCALATE: tests fail\n")])
        self.assertEqual(self.who(r), ("dispatch", "dev", "sonnet"))

    def test_first_run_no_edit_goes_to_sonnet_without_judge(self):
        self.cfg(gate=True)
        e = self.esc("ESCALATE: too big\n")
        with (
            mock.patch.object(steps_gate, "job_heads", return_value="=abc"),
            mock.patch.object(steps_gate, "job_diff", return_value=""),
            mock.patch.object(steps_gate, "job_dirty", return_value=[]),
        ):
            self.assertEqual(self.who(self.nxt([dev("a1"), e])), ("dispatch", "dev", "sonnet"))
            second = [dev("a1"), e, dev("a2"), self.esc("ESCALATE: again\n")]
            self.assertEqual(self.nxt(second)["action"], "ask_main")  # E4: a second ESCALATE blocks to the lead
        with mock.patch.object(steps_gate, "job_heads", return_value="=abc"), mock.patch.object(steps_gate, "job_diff", return_value="diff"):
            # something was edited: E1(b) sends the step to Sonnet, and the judge gate reads the escalation first
            self.assertEqual(self.who(self.nxt([dev("a1"), e])), ("dispatch", "script", None))


class RunOrReuseTest(unittest.TestCase):
    """_run_or_reuse: a command green on the identical tree is not run again; gate_reuse false runs every command."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = make_repo(os.path.join(tmp.name, "repo"), {"x.txt": "1"})
        self.ran = []

    def gates(self, fresh):
        self.ran.extend(fresh)
        return [(c, 0, 0.0, None) for c in fresh], []

    def test_reused_green_command_is_not_run_and_reads_as_passed_with_a_note(self):
        gate_record.record(self.repo, gate_record.shell_argv("make check"), 0)
        res, _, reused = taskgates._run_or_reuse({}, self.repo, self.repo, ["make check", "make fresh"], self.gates)
        self.assertEqual(self.ran, ["make fresh"])
        self.assertEqual(reused, {"make check"})
        self.assertEqual([r[0] for r in res], ["make check", "make fresh"])
        self.assertEqual(res[0][1], 0)
        self.assertIn("identical passed tree", res[0][3])

    def test_gate_reuse_false_runs_every_command(self):
        gate_record.record(self.repo, gate_record.shell_argv("make check"), 0)
        _, _, reused = taskgates._run_or_reuse({"gate_reuse": False}, self.repo, self.repo, ["make check", "make fresh"], self.gates)
        self.assertEqual(self.ran, ["make check", "make fresh"])
        self.assertEqual(reused, set())


if __name__ == "__main__":
    unittest.main()
