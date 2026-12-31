"""Task gates (on by default with gates/each and worktrees): the driver runs the full gate set once per dev DONE; red goes back to the dev, never to pre-review or the reviewer."""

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
from audit import final_check, taskgates
from pipeline import briefs, configuration, gate_record, steps_dispatch, steps_gate, worktree_base, worktree_marks
from pipeline.configuration import ENV_QRUN_NO_RECORD
from pipeline.configuration.layout import SCOPE_WHY
from tests.support.gate_record import make_repo
from tests.support.task_gates import GATE_WHY, TASK, _SeqBase, dev, done, ev, gate, gate_rep


def scope(rid):
    """The scope-list script dispatch (always DONE) that follows the gates."""
    return ev("dispatch", id=rid, agent="script", role="script", model=None, why=SCOPE_WHY)


EXCUSES_ON = {"gate_base_check": True, "gate_collision_reruns": 1}  # both are off by default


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
        self.cfg(gates=[])  # no gates and no each: nothing to run
        self.assertEqual(self.nxt([dev("a1"), done("a1")])["why"], SCOPE_WHY)  # the scope list comes first, then the pre-review
        self.cfg(worktrees=False)  # no job worktree: the dev runs the gates itself
        self.assertNotEqual(self.nxt([dev("a1"), done("a1")]).get("why"), GATE_WHY)
        self.cfg()
        esc = ev("report", id="a1", role="dev", verdict="ESCALATE", file="d.md")
        self.assertEqual(self.who(self.nxt([dev("a1"), esc])), ("dispatch", "dev", "sonnet"))  # E1(b)

    def test_green_gates_go_to_prereview_then_reviewer(self):
        mine = [dev("a1"), done("a1"), gate("a2"), gate_rep("a2", "DONE"), scope("a3"), gate_rep("a3", "DONE")]
        self.assertIn("prereview.py", self.nxt(mine)["prompt"])
        self.cfg(prereview=False)
        self.assertEqual(self.who(self.nxt(mine)), ("dispatch", "reviewer", "haiku"))

    def test_red_goes_back_to_dev_with_output_and_skips_review(self):
        r = self.nxt([dev("a1"), done("a1"), gate("a2"), gate_rep("a2", "FAIL", "g1.md")])
        self.assertEqual((self.who(r), r["free"]), (("dispatch", "dev", "haiku"), True))
        self.assertIn("Rework: fix the findings in g1.md first.", r["prompt"])

    def test_ladder_two_free_rounds_then_sonnet_then_lead(self):
        f1, f2, f3 = (str(Path(self.d, f"g{i}.md")) for i in (1, 2, 3))
        for i, f in enumerate((f1, f2, f3), 1):
            Path(f).write_text(f"VERDICT: FAIL\nred {i}\n", encoding="utf-8")
        m = [dev("a1"), done("a1"), gate("a2"), gate_rep("a2", "FAIL", f1)]
        m += [dev("a3", free=True), done("a3"), gate("a4"), gate_rep("a4", "FAIL", f2)]
        r = self.nxt(m)
        self.assertEqual((self.who(r), r["free"]), (("dispatch", "dev", "sonnet"), True))  # second free round: 2 red gates reach E1(a)
        m += [dev("a5", free=True), done("a5"), gate("a6"), gate_rep("a6", "FAIL", f3)]
        r = self.nxt(m)
        self.assertEqual((self.who(r), r["free"]), (("dispatch", "dev", "sonnet"), False))  # third red: Sonnet, counts as a try
        allf = r["prompt"].split("fix the findings in ")[1].split(" first")[0]
        text = Path(allf).read_text(encoding="utf-8")
        self.assertTrue(all(f"red {i}" in text for i in (1, 2, 3)))
        m += [dev("a9", "sonnet"), done("a9"), gate("a10"), gate_rep("a10", "FAIL", f3)]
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

    def test_a_gate_still_red_after_that_round_goes_to_the_lead(self):
        evs = [*self.review_rework(), dev("b2", "sonnet", free=True), done("b2"), gate("b3"), gate_rep("b3", "FAIL")]
        r = self.nxt(evs)
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("task gates still red after Sonnet", r["message"])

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
        self.cfg(gates=[], each=[{"name": "e", "glob": "*", "cmd": "true"}])  # each alone still means the driver runs them
        self.assertTrue(steps_dispatch.task_gates_on(self.a))
        self.assertEqual(briefs.gates_note(self.a), "")
        self.cfg(worktrees=False, gates=[], each=[{"name": "e", "glob": "*", "cmd": "true"}])  # no worktrees: the driver runs no task gate
        self.assertIn("project check command", briefs.gates_note(self.a))

    def test_dev_done_without_gates_line_is_fine_with_driver_gates(self):
        rep = Path(self.d, "d.md")
        rep.write_text("VERDICT: DONE\n", encoding="utf-8")
        e = ev("report", id="a1", role="dev", verdict="DONE", file=str(rep))
        self.cfg(prereview=False)
        r = self.nxt([dev("a1"), e, gate("a2"), gate_rep("a2", "DONE"), scope("a3"), gate_rep("a3", "DONE")])
        self.assertEqual(r["agent"], "reviewer")


def failing_shell(ids):
    """-> a shell command that prints a `FAILED` line per test id and exits 1, the output of a red pytest run."""
    return "; ".join(f"echo FAILED t.py::t{i}" for i in ids) + "; exit 1"


class TaskGatesScriptTest(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        Path(self.d, "pipeline.json").write_text(
            json.dumps({**EXCUSES_ON, "worktrees": True, "gate_flake_rerun": False, "gates": [{"name": "lint", "cmd": "mylint"}]}), encoding="utf-8"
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

    def test_red_gate_that_is_red_on_the_stage_base_is_not_the_tasks_failure(self):
        self.base_rc = 1
        v, text = self.run_it(rc=1)
        self.assertEqual(v, "DONE", text)
        self.assertIn("red on the stage base too", text)
        self.assertEqual(self.ran, ["/job", self.d])  # the red command ran once more, on the base

    def test_base_red_with_the_same_failing_tests_is_cleared(self):
        self.job_out = self.base_out = "FAILED tests/test_a.py::test_x\n"
        self.base_rc = 1
        v, text = self.run_it(rc=1)
        self.assertEqual(v, "DONE", text)

    def lint_gate(self, job):
        """-> the task gate verdict of a lint command that prints JOB in the job worktree and one finding on the stage base."""
        self.base_rc = 1
        self.job_out, self.base_out = job, "/main/src/a.py:3:1: F401 unused import\nFound 1 error in 0.2s.\n"
        return self.run_it(rc=1)

    def test_a_lint_finding_the_base_has_too_is_cleared_when_it_only_moved(self):
        v, text = self.lint_gate("/job/src/a.py:9:1: F401 unused import\nFound 1 error in 0.4s.\n")
        self.assertEqual(v, "DONE", text)

    def test_a_new_lint_finding_on_a_red_base_stays_the_tasks_failure(self):
        v, text = self.lint_gate("/job/x/src/a.py:9:1: F401 unused import\n/job/x/src/b.py:1:1: E999 bad\nFound 2 errors in 0.4s.\n")
        self.assertNotEqual(v, "DONE", text)

    def test_a_second_finding_of_the_same_rule_and_file_stays_the_tasks_failure(self):
        v, text = self.lint_gate("/job/x/src/a.py:9:1: F401 unused import\n/job/x/src/a.py:12:1: F401 unused import\nFound 2 errors in 0.4s.\n")
        self.assertNotEqual(v, "DONE", text)

    def test_base_red_with_a_new_failing_test_stays_the_tasks_failure(self):
        self.job_out = "FAILED tests/test_a.py::test_x\nFAILED tests/test_a.py::test_new\n"
        self.base_out = "FAILED tests/test_a.py::test_x\n"
        self.base_rc = 1
        v, text = self.run_it(rc=1)
        self.assertEqual(v, "FAIL", text)
        self.assertIn("green on the stage base", text)
        self.assertIn("fails tests the stage base does not pass", text)

    def test_job_naming_test_ids_and_base_naming_none_stays_the_tasks_failure(self):
        self.job_out = "FAILED tests/test_a.py::test_x\n"
        self.base_rc = 1
        v, text = self.run_it(rc=1)
        self.assertEqual(v, "FAIL", text)

    def test_job_naming_no_test_ids_and_base_naming_some_stays_the_tasks_failure(self):
        self.base_out = "FAILED tests/test_a.py::test_x\n"
        self.base_rc = 1
        v, text = self.run_it(rc=1)
        self.assertEqual(v, "FAIL", text)

    def test_red_naming_no_test_ids_on_either_side_is_cleared(self):
        self.base_rc = 1
        v, text = self.run_it(rc=1)
        self.assertEqual(v, "DONE", text)

    def test_report_names_why_a_red_gate_was_not_cleared(self):
        self.base_ok = False
        self.base_rc = 1
        _v, text = self.run_it(rc=1)
        self.assertIn("not cleared against the stage base: the main checkout has uncommitted changes", text)
        self.base_ok = True
        self.base_rc = 0  # green on the base: the failure is the task's
        _v, text = self.run_it(rc=1, sha="s2")
        self.assertIn("green on the stage base", text)
        _v, text = self.run_it(rc=124, sha="s3")
        self.assertIn("exit 124 (timeout or cannot run) is never cleared", text)

    def use_real_qrun(self, job_shell, base_shell):
        """Gate output comes from real qrun runs (--max-lines 8, so long output is cut): JOB_SHELL in the job worktree, BASE_SHELL on the stage base."""
        logs = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, logs, True)
        shells = {"/job": job_shell, self.d: base_shell}

        def runner(cmd, **kw):
            self.ran.append(kw["cwd"])
            log = os.path.join(logs, f"{len(self.ran)}.log")
            r = subprocess.run(
                [sys.executable, "-I", final_check.QRUN, "--log", log, "--max-lines", "8", "--", "sh", "-c", shells[kw["cwd"]]],
                capture_output=True,
                text=True,
                check=False,
                env={**os.environ, ENV_QRUN_NO_RECORD: "1"},
            )
            return SimpleNamespace(returncode=r.returncode, stdout=r.stdout, stderr=r.stderr)

        self.runner = runner

    def test_cut_base_red_is_read_from_the_full_log(self):
        self.use_real_qrun(failing_shell(range(1, 31)), failing_shell(range(1, 30)))  # the job fails t30 too, past the cut
        v, text = self.run_it(rc=1)
        self.assertEqual(v, "FAIL", text)
        self.use_real_qrun(failing_shell(range(1, 30)), failing_shell(range(1, 31)))  # a job failing a subset of the base is cleared
        v, text = self.run_it(rc=1, sha="s2")
        self.assertEqual(v, "DONE", text)

    def test_job_crash_naming_no_id_is_not_cleared_by_a_base_naming_one(self):
        self.use_real_qrun("echo boom; exit 1", failing_shell([1]))
        v, text = self.run_it(rc=1)
        self.assertEqual(v, "FAIL", text)

    def set_cfg(self, **kw):
        Path(self.d, "pipeline.json").write_text(
            json.dumps({**EXCUSES_ON, "worktrees": True, "gates": [{"name": "lint", "cmd": "mylint"}], **kw}), encoding="utf-8"
        )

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
        self.assertIn("base-flake: tests/test_a.py::test_x", text)
        self.assertEqual(self.ran.count("/job"), 2)  # once more, unchanged

    def test_red_on_both_runs_stays_the_tasks_failure_and_the_rerun_is_one(self):
        self.set_cfg()
        v, text = self.run_it(rc=1)
        self.assertEqual(v, "FAIL", text)
        self.assertNotIn("base-flake", text)
        self.assertEqual(self.ran.count("/job"), 2)

    def test_rerun_is_off_by_setting_and_never_for_timeouts(self):
        v, _ = self.run_it(rc=1)  # setUp config: gate_flake_rerun false
        self.assertEqual((v, self.ran.count("/job")), ("FAIL", 1))
        self.set_cfg()
        self.ran.clear()
        v, _ = self.run_it(rc=124, sha="s9")
        self.assertEqual((v, self.ran.count("/job")), ("FAIL", 1))

    def run_collision(self, first, again, **cfg):
        """Fake runner: the gate command (`mylint`) returns `first`, the command with one test file appended returns `again`; the base check is off."""
        self.set_cfg(gate_flake_rerun=False, **cfg)
        seen: list = []

        def runner(cmd, **kw):
            seen.append(cmd[-1])
            rc, out = first if cmd[-1] == "mylint" else again
            return SimpleNamespace(returncode=rc, stdout=out, stderr="")

        with (
            mock.patch.object(taskgates.testrun, "workdir", return_value="/job"),
            mock.patch.object(taskgates, "content_sha", return_value="aaaa"),
            mock.patch.object(taskgates, "no_change", return_value=False),
            mock.patch.object(taskgates, "_base_problem", return_value="the main checkout has uncommitted changes"),
        ):
            v, text = taskgates.run("s", "task-1", self.d, runner=runner, run_id="r9")
        return v, text, seen

    def test_red_gate_naming_one_test_file_reruns_that_file_alone_and_green_is_a_collision(self):
        v, text, seen = self.run_collision((1, "FAILED tests/test_a.py::test_x - boom\n"), (0, "ok\n"))
        self.assertEqual(v, "DONE", text)
        self.assertEqual(seen, ["mylint", "mylint test_a.py"])  # the file alone, once; the default setting is 1
        self.assertIn("collision: test_a.py passed on rerun, first run id r9.1", text)
        self.assertNotIn("not cleared", text)

    def test_collision_rerun_red_stays_the_tasks_failure_with_both_run_ids(self):
        v, text, seen = self.run_collision((1, "FAILED tests/test_a.py::test_x - boom\n"), (1, "boom\n"))
        self.assertEqual(v, "FAIL", text)
        self.assertEqual(seen, ["mylint", "mylint test_a.py"])
        self.assertIn("collision: test_a.py failed on every rerun; run ids r9.1, r9.2", text)

    def test_no_collision_rerun_when_output_names_several_files_or_setting_is_zero(self):
        out = "FAILED tests/test_a.py::x\nFAILED tests/test_b.py::y\n"
        v, text, seen = self.run_collision((1, out), (0, "ok\n"))
        self.assertEqual((v, seen), ("FAIL", ["mylint"]), text)
        self.assertNotIn("collision:", text)
        v, text, seen = self.run_collision((1, "FAILED tests/test_a.py::x\n"), (0, "ok\n"), gate_collision_reruns=0)
        self.assertEqual((v, seen), ("FAIL", ["mylint"]), text)
        self.assertNotIn("collision:", text)

    def test_base_red_line_names_the_failing_tests(self):
        self.set_cfg(gate_flake_rerun=False)
        self.base_rc = 1
        _v, text = self.run_it(rc=1)
        self.assertIn("red on the stage base too", text)
        self.assertIn("base-flake: mylint", text)  # no test id in the output: the command is named

    def test_command_missing_on_the_base_is_named(self):
        with mock.patch.object(taskgates.final_check, "commands", side_effect=lambda cfg, repo, **kw: ["mylint"] if repo == "/job" else []):
            _v, text = self.run_it(rc=1)
        self.assertIn("the stage base has no such command", text)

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

    def test_dirty_or_other_branch_base_clears_nothing(self):
        self.base_ok = False
        self.base_rc = 1
        v, _ = self.run_it(rc=1)
        self.assertEqual((v, self.ran), ("FAIL", ["/job"]))

    def test_timeout_or_cannot_run_is_never_cleared(self):
        for rc in (124, 127):
            self.ran.clear()
            self.base_rc = rc
            v, _ = self.run_it(rc=rc, sha=f"s{rc}")
            self.assertEqual(v, "FAIL", rc)

    def test_command_the_base_does_not_have_is_not_cleared(self):
        with mock.patch.object(taskgates.final_check, "commands", side_effect=lambda cfg, repo, **kw: ["mylint"] if repo == "/job" else []):
            self.base_rc = 1
            v, _ = self.run_it(rc=1)
        self.assertEqual((v, self.ran), ("FAIL", ["/job"]))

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

    def test_green_run_does_not_touch_the_base(self):
        self.run_it(rc=0)
        self.assertEqual(self.ran, ["/job"])

    def test_no_red_gate_is_excused_by_default(self):
        cfg = configuration.PROJECT_DEFAULTS
        self.assertEqual((cfg["gate_base_check"], cfg["gate_collision_reruns"]), (False, 0))

    def test_gate_base_check_off_keeps_every_red(self):
        Path(self.d, "pipeline.json").write_text(
            json.dumps({"worktrees": True, "gate_base_check": False, "gate_flake_rerun": False, "gates": [{"name": "lint", "cmd": "mylint"}]}), encoding="utf-8"
        )
        self.base_rc = 1
        v, _ = self.run_it(rc=1)
        self.assertEqual((v, self.ran), ("FAIL", ["/job"]))

    def test_only_the_gate_that_is_red_on_the_base_is_cleared(self):
        Path(self.d, "pipeline.json").write_text(
            json.dumps({**EXCUSES_ON, "worktrees": True, "gates": [{"name": "lint", "cmd": "mylint"}, {"name": "audit", "cmd": "myaudit"}]}), encoding="utf-8"
        )

        def runner(cmd, **kw):
            self.ran.append((cmd, kw["cwd"]))
            return SimpleNamespace(returncode=1 if (kw["cwd"] == "/job" or "myaudit" in str(cmd)) else 0, stdout="boom\n", stderr="")

        self.rc = 1
        with (
            mock.patch.object(taskgates.testrun, "workdir", return_value="/job"),
            mock.patch.object(taskgates, "content_sha", return_value="cccc"),
            mock.patch.object(taskgates, "no_change", return_value=False),
            mock.patch.object(taskgates, "_base_problem", return_value=""),
        ):
            v, text = taskgates.run("s", "task-1", self.d, runner=runner)
        self.assertEqual(v, "FAIL", text)
        self.assertIn("gate lint: FAILED", text)
        self.assertIn("gate audit: red on the stage base too", text)

    def test_each_gate_command_is_logged_with_seconds_and_the_base_red_flag(self):
        Path(self.d, "pipeline.json").write_text(
            json.dumps({**EXCUSES_ON, "worktrees": True, "gates": [{"name": "lint", "cmd": "mylint"}, {"name": "audit", "cmd": "myaudit"}]}), encoding="utf-8"
        )

        def runner(cmd, **kw):
            return SimpleNamespace(returncode=1 if (kw["cwd"] == "/job" or "myaudit" in str(cmd)) else 0, stdout="x\n", stderr="")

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
            [("gate_cmd", "task", TASK["id"], "lint", 1), ("gate_cmd", "task", TASK["id"], "audit", 0)],  # red on the base too: cleared, rc 0,
        )
        self.assertTrue(all(isinstance(r["seconds"], (int, float)) for r in recs))
        self.assertEqual([bool(r.get("base_red")) for r in recs], [False, True])

    def _reuse_metrics(self, cfg, reused):
        self.rc = 0  # every fresh gate command is green in the job worktree
        Path(self.d, "pipeline.json").write_text(
            json.dumps({**EXCUSES_ON, "worktrees": True, "gates": [{"name": "lint", "cmd": "mylint"}, {"name": "audit", "cmd": "myaudit"}], **cfg}),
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
    """PLAN GAP and the first-run no-edit ESCALATE skip the Haiku retry and the local judge gate."""

    def esc(self, text):
        f = Path(self.d, "esc.md")
        f.write_text(text, encoding="utf-8")
        return ev("report", id="a1", role="dev", verdict="ESCALATE", file=str(f))

    def test_plan_gap_goes_straight_to_sonnet_even_with_judge_on(self):
        self.cfg(gate=True)
        r = self.nxt([dev("a1"), self.esc("VERDICT: ESCALATE\nESCALATE: PLAN GAP: no unit in records, core.js:12\n")])
        self.assertEqual(self.who(r), ("dispatch", "dev", "sonnet"))  # no judge script in between
        self.assertIn("Rework: fix the findings in " + str(Path(self.d, "esc.md")), r["prompt"])

    def test_plan_gap_from_sonnet_asks_the_lead_with_the_text(self):
        e = self.esc("ESCALATE: PLAN GAP: no unit in records, core.js:12\n")
        r = self.nxt([dev("a1", "sonnet"), e])
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("PLAN GAP: no unit in records", r["message"])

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
        return [(c, 0, 0.0, None) for c in fresh], [], {}, {}, []

    def test_reused_green_command_is_not_run_and_reads_as_passed_with_a_note(self):
        gate_record.record(self.repo, gate_record.shell_argv("make check"), 0)
        res, _, _, _, _, reused = taskgates._run_or_reuse({}, self.repo, self.repo, ["make check", "make fresh"], self.gates)
        self.assertEqual(self.ran, ["make fresh"])
        self.assertEqual(reused, {"make check"})
        self.assertEqual([r[0] for r in res], ["make check", "make fresh"])
        self.assertEqual(res[0][1], 0)
        self.assertIn("identical passed tree", res[0][3])

    def test_gate_reuse_false_runs_every_command(self):
        gate_record.record(self.repo, gate_record.shell_argv("make check"), 0)
        _, _, _, _, _, reused = taskgates._run_or_reuse({"gate_reuse": False}, self.repo, self.repo, ["make check", "make fresh"], self.gates)
        self.assertEqual(self.ran, ["make check", "make fresh"])
        self.assertEqual(reused, set())


if __name__ == "__main__":
    unittest.main()
