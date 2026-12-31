"""`final_gates` (pipeline.json): "local" runs the final gates on this host, "ci" reads them from the repo's CI at every phase end. CI that proves nothing is never green: the gates then run here."""

import contextlib
import io
import json
import os
import subprocess
import sys
import unittest
import unittest.mock as mock
from types import SimpleNamespace
from typing import Any

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from audit import final_check, taskgates
from pipeline import ci_final, phases_test, pr_base, pr_checks, pr_mode, pr_ops, pr_ready
from pipeline.configuration import BLOCKED, CI_EMPTY_POLLS, DONE, FAIL, PROJECT_DEFAULTS, ConfigError, project
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

BR = "stage/x"
OK = ("completed", "success")
RED = ("completed", "failure")
SKIP = ("completed", "skipped")
CANCELLED = ("completed", "cancelled")
RUNNING = ("in_progress", "")
SETTLED_READS = CI_EMPTY_POLLS + 1  # the equal reads in a row that settle the runs of a head


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


class FakeGh:
    """The `gh` of a repo whose PR of BR is open: RUNS are the answers of `gh run list` in order (the last one repeats), CHECKS the check runs of other apps. Other commands run as they are."""

    def __init__(self, repo, *runs, checks=(), state="OPEN", unreadable=False, heads=(), forbidden=False, app="app", job_url=None):
        self.job_url = job_url  # the details_url of CHECKS; the runs of RUNS have the id 7
        self.app = app  # the app slug of CHECKS
        self.repo, self.runs, self.checks, self.state, self.unreadable = repo, list(runs), checks, state, unreadable
        self.heads = list(heads)  # the first answers for the PR head; then the tip of BR
        self.forbidden = forbidden  # the token may not read check runs
        self.calls = []
        self.real = pr_base.run

    def __call__(self, args, cwd=None, timeout=120, **kw):
        if args[0] != "gh":
            return self.real(args, cwd, timeout, **kw)
        self.calls.append(" ".join(args[1:]))
        rc, text = self.answer(self.calls[-1])
        return subprocess.CompletedProcess(args, rc, text, "")

    def run_list(self):
        if self.unreadable:
            return 1, "HTTP 500"
        rows = self.runs.pop(0) if len(self.runs) > 1 else self.runs[0]
        return 0, json.dumps([{"name": n, "status": st, "conclusion": c, "startedAt": "t", "databaseId": 7} for n, (st, c) in rows.items()])

    def answer(self, line):
        if line.startswith("run list"):
            return self.run_list()
        if line.startswith("api") and self.forbidden:
            return 1, "HTTP 403: Resource not accessible by personal access token"
        table = {
            "pr view": lambda: json.dumps(
                {
                    "state": self.state,
                    "headRefOid": self.heads.pop(0) if self.heads and "headRefOid" in line else git(self.repo, "rev-parse", BR),
                    "isDraft": True,
                }
            ),
            "api": lambda: json.dumps(
                {
                    "check_runs": [
                        {"name": n, "status": st, "conclusion": c, "app": {"slug": self.app}, "details_url": self.job_url} for n, (st, c) in self.checks
                    ]
                }
            ),
            "repo view": lambda: json.dumps({"nameWithOwner": "o/r"}),
            "pr list": lambda: json.dumps([{"number": 1, "url": "u"}] if self.state == "OPEN" else []),
            "run view": lambda: "FAILED tests/test_a.py::test_b",
        }
        return 0, next((text() for key, text in table.items() if line.startswith(key)), "")


class RepoCase(unittest.TestCase):
    """A repo with a bare `origin`, a workflow folder and the stage branch one commit ahead."""

    def setUp(self):
        self.t = tracked_mkdtemp()
        self.d = os.path.join(self.t, "repo")
        self.origin = os.path.join(self.t, "origin.git")
        git(self.t, "init", "-q", "--bare", self.origin)
        git(self.t, "init", "-q", "-b", "master", self.d)
        git(self.d, "remote", "add", "origin", self.origin)
        self.marker = os.path.join(self.t, "hits")
        self.cfg: dict[str, Any] = {
            "final_gates": "ci",
            "branch_release": "master",
            "gates": [{"name": "quick", "cmd": f"echo quick >> {self.marker}"}],
            "gates_final": [{"name": "heavy", "cmd": f"echo heavy >> {self.marker}"}],
        }
        self.write_cfg()
        self.write(".github/workflows/ci.yml", "jobs: {}\n")
        self.commit("base")
        git(self.d, "push", "-q", "origin", "master")
        git(self.d, "checkout", "-q", "-b", BR)
        self.write("a.txt", "a\n")
        self.commit("work")

    def write(self, rel, text):
        path = os.path.join(self.d, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def write_cfg(self, **change):
        self.cfg.update(change)
        self.write("pipeline.json", json.dumps(self.cfg))

    def commit(self, subject):
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "-m", subject)

    def hits(self):
        if not os.path.exists(self.marker):
            return []
        with open(self.marker, encoding="utf-8") as f:
            return f.read().split()

    def gh(self, *runs, **kw):
        fake = FakeGh(self.d, *runs, **kw)
        p = mock.patch.object(pr_base, "run", fake)
        p.start()
        self.addCleanup(p.stop)
        return fake

    def read(self):
        return ci_final.read(self.d, "x", "x", FakeClock())


class Setting(RepoCase):
    def test_the_default_is_local(self):
        self.assertEqual(PROJECT_DEFAULTS["final_gates"], "local")

    def test_another_word_is_a_config_error(self):
        self.write_cfg(final_gates="github")
        with self.assertRaisesRegex(ConfigError, "`final_gates` must be one of"):
            project(self.d)


class ReadCi(RepoCase):
    def test_green_is_done_on_the_pushed_head_and_names_the_gates_left_to_ci(self):
        self.gh({"ci": OK})
        verdict, text = self.read()
        self.assertEqual(verdict, DONE, text)
        self.assertIn(git(self.d, "rev-parse", BR), text)
        self.assertIn("left to CI: heavy", text)
        self.assertEqual(git(self.origin, "rev-parse", BR), git(self.d, "rev-parse", BR))

    def test_running_checks_are_waited_for(self):
        self.gh({"ci": RUNNING}, {"ci": RUNNING}, {"ci": OK})
        self.assertEqual(self.read()[0], DONE)

    def test_red_fails_and_names_the_failed_test(self):
        self.gh({"ci": RED})
        verdict, text = self.read()
        self.assertEqual(verdict, FAIL)
        self.assertIn("tests/test_a.py::test_b", text)

    def test_a_cancelled_run_blocks_and_is_no_red(self):
        self.gh({"ci": CANCELLED, "lint": OK})
        verdict, text = self.read()
        self.assertEqual(verdict, BLOCKED)
        self.assertIn("ci", text)

    def test_a_failure_that_cancelled_other_jobs_is_red(self):
        self.gh({"ci": RED}, checks=[("shard 1", RED), ("shard 2", CANCELLED)])
        self.assertEqual(self.read()[0], FAIL)

    def test_a_head_that_moved_during_the_wait_blocks(self):
        for conclusion in (OK, RED, CANCELLED):
            with self.subTest(conclusion):
                fake = self.gh({"ci": conclusion})
                tip = git(self.d, "rev-parse", BR)
                fake.heads = [tip, "0" * 40, "0" * 40]
                verdict, text = self.read()
                self.assertEqual(verdict, BLOCKED)
                self.assertIn("moved", text)

    def test_a_second_workflow_that_registers_late_is_waited_for(self):
        self.gh({"lint": OK}, {"lint": OK}, {"lint": OK, "ci": RUNNING}, {"lint": OK, "ci": RED})
        self.assertEqual(self.read()[0], FAIL)

    def test_a_run_that_never_ends_blocks(self):
        self.write_cfg(pr_checks_timeout=60)
        self.gh({"ci": RUNNING})
        self.assertEqual(self.read()[0], BLOCKED)

    def test_an_unreadable_ci_blocks(self):
        self.gh({}, unreadable=True)
        self.assertEqual(self.read()[0], BLOCKED)

    def test_ci_that_proves_nothing_gives_no_verdict(self):
        for name, runs, checks in (
            ("no run", {}, ()),
            ("a skipped run (a workflow that leaves drafts out)", {"ci": SKIP}, ()),
            ("one workflow skipped, another green", {"lint": OK, "ci": SKIP}, ()),
            ("a skipped job in a green workflow", {"ci": OK}, [("test", SKIP), ("lint", OK)]),
            ("only another app's check, while the repo has workflows", {}, [("scan", OK)]),
        ):
            with self.subTest(name):
                self.gh(runs, checks=checks)
                self.assertEqual(self.read()[0], "")

    def test_check_runs_that_cannot_be_read_give_no_verdict(self):
        self.gh({"ci": OK}, forbidden=True)
        self.assertEqual(self.read()[0], "", "a skipped job would not show")

    def test_an_optional_check_may_be_skipped(self):
        self.write_cfg(checks_optional=["deploy"])
        self.gh({"ci": OK}, checks=[("deploy", SKIP)])
        self.assertEqual(self.read()[0], DONE)

    def test_a_check_of_another_app_does_not_hide_a_workflow_that_registers_late(self):
        self.gh({}, {"ci": RED}, checks=[("scan", OK)])
        self.assertEqual(self.read()[0], FAIL)

    def test_a_ci_that_is_no_workflow_counts(self):
        git(self.d, "rm", "-q", "-r", ".github")
        git(self.d, "commit", "-q", "-m", "no workflows")
        self.gh({}, checks=[("other-ci", OK)])
        self.assertEqual(self.read()[0], DONE)

    def test_no_open_pr_gives_no_verdict(self):
        self.gh({"ci": OK}, state="CLOSED")
        self.assertEqual(self.read()[0], "")

    def test_a_nested_local_repo_gives_no_verdict(self):
        self.gh({"ci": OK})
        git(self.d, "init", "-q", "nested")
        self.assertEqual(self.read()[0], "")

    def test_a_worktree_of_the_project_itself_leaves_ci_the_judge(self):
        self.gh({"ci": OK})
        git(self.d, "worktree", "add", "-q", "-b", "agent", os.path.join(self.d, ".claude", "worktrees", "agent"))
        self.assertTrue(pr_checks.ci_judges(self.d, project(self.d)))
        self.assertEqual(self.read()[0], DONE)

    def test_no_origin_gives_no_verdict(self):
        self.gh({"ci": OK})
        git(self.d, "remote", "remove", "origin")
        self.assertEqual(self.read()[0], "")


class FinalCheckStep(RepoCase):
    def final(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            final_check.main(["--dir", self.d, *args])
        return out.getvalue()

    def test_an_answer_of_ci_runs_no_local_gate(self):
        for word in (DONE, FAIL, BLOCKED):
            with self.subTest(word), mock.patch.object(ci_final, "read", return_value=(word, "ci text")):
                self.assertEqual(self.final("--ci", "x"), f"VERDICT: {word}\nci text\n")
        self.assertEqual(self.hits(), [])

    def test_no_answer_runs_every_gate_here_and_says_why(self):
        with mock.patch.object(ci_final, "read", return_value=("", "no checks")):
            out = self.final("--ci", "x")
        self.assertTrue(out.startswith("VERDICT: DONE"), out)
        self.assertIn("no checks", out)
        self.assertEqual(self.hits(), ["quick", "heavy"])

    def test_no_answer_and_no_gates_blocks(self):
        self.cfg = {}
        self.write_cfg(final_gates="ci")
        with mock.patch.object(ci_final, "read", return_value=("", "no checks")):
            self.assertTrue(self.final("--ci", "x").startswith("VERDICT: BLOCKED"))

    def test_without_the_flag_ci_is_not_asked(self):
        with mock.patch.object(ci_final, "read", side_effect=AssertionError):
            self.final()
        self.assertEqual(self.hits(), ["quick", "heavy"])


class PhaseEnd(RepoCase):
    def steps(self, evs=(), active=True):
        a = SimpleNamespace(stage="x/phases/01-a", dir=self.d, feature="x")
        with mock.patch.object(pr_mode, "pr_active", return_value=active):
            return [s for batch in phases_test.test_phases(a, project(self.d), {"ui": False}, [{"id": "task-1"}], list(evs)) for s in batch]

    def test_every_phase_reads_ci_in_the_final_test_step(self):
        (st,) = self.steps()
        self.assertEqual(st["id"], "final-test")
        self.assertTrue(st["prompt"].endswith("--ci x"), st["prompt"])

    def test_a_project_without_gates_reads_ci_too(self):
        self.cfg = {}
        self.write_cfg(final_gates="ci")
        self.assertEqual(self.steps()[0]["agent"], "script")

    def test_red_ci_gets_one_fix_round_then_ci_is_read_again(self):
        head = git(self.d, "rev-parse", BR)
        evs = [{"ev": "dispatch", "task": "final-test", "head": head}, {"ev": "report", "task": "final-test", "verdict": FAIL, "file": "/r"}]
        steps = self.steps(evs)
        self.assertEqual([s["id"] for s in steps], ["final-test", "fix-plan-test", "final-test-2"])
        self.assertIn("--ci x", steps[-1]["prompt"])

    def test_local_when_set_when_no_ci_runs_and_when_there_is_no_pr_flow(self):
        self.assertNotIn("--ci", self.steps(active=False)[0]["prompt"])
        for change in ({"final_gates": "local"}, {"final_gates": "ci", "ci_available": False}):
            with self.subTest(change):
                self.write_cfg(**change)
                self.assertNotIn("--ci", self.steps()[0]["prompt"])


class TaskGates(RepoCase):
    def test_the_base_probe_leaves_the_final_gates_to_ci(self):
        quick, heavy = self.cfg["gates"][0]["cmd"], self.cfg["gates_final"][0]["cmd"]
        self.assertEqual(taskgates._skipped_tiers(project(self.d), self.d, [quick]), [])
        self.write_cfg(final_gates="local")
        self.assertEqual(taskgates._skipped_tiers(project(self.d), self.d, [quick]), [heavy])


class PrReady(RepoCase):
    def ready(self, final=False):
        run = pr_checks.FindingsRun(self.d, self.d, project(self.d), "x", BR, final, 1)
        with mock.patch.object(pr_ready, "findings_gate", return_value=""), mock.patch.object(pr_ready.SystemClock, "sleep"):
            return pr_ready.ready_text(run, open_and_note=lambda: "opened", mark_ready=lambda: "ready")

    def test_green_ci_runs_only_the_other_gates_here(self):
        self.gh({"ci": OK})
        self.assertIn("left to CI: heavy", self.ready())
        self.assertEqual(self.hits(), ["quick"])

    def test_silent_ci_runs_the_final_gates_here(self):
        self.gh({})
        self.assertNotIn("left to CI", self.ready())
        self.assertIn("heavy", self.hits())

    def test_silent_ci_and_a_red_final_gate_block(self):
        self.write_cfg(gates_final=[{"name": "heavy", "cmd": "false"}])
        self.gh({})
        with self.assertRaisesRegex(pr_base.BlockedError, "`false`"):
            self.ready()

    def test_silent_ci_and_no_gates_block(self):
        del self.cfg["gates"], self.cfg["gates_final"]
        self.write_cfg()
        self.gh({})
        with self.assertRaisesRegex(pr_base.BlockedError, "no gates"):
            self.ready()

    def test_a_cancelled_run_blocks_with_no_fix_round(self):
        self.gh({"ci": CANCELLED})
        with self.assertRaises(pr_base.BlockedError) as caught:
            self.ready()
        self.assertNotIsInstance(caught.exception, (pr_checks.FindingsFoundError, pr_checks.CiRedError))

    def test_red_ci_starts_a_fix_round_until_the_last_one(self):
        self.gh({"ci": RED})
        with self.assertRaises(pr_checks.FindingsFoundError):
            self.ready()
        with self.assertRaises(pr_checks.CiRedError):
            self.ready(final=True)

    def test_red_ci_still_blocks_with_local_gates(self):
        self.write_cfg(final_gates="local")
        self.gh({"ci": RED})
        with self.assertRaises(pr_checks.CiRedError):
            self.ready()

    def test_the_pr_body_names_the_gates_left_to_ci(self):
        fake = self.gh({"ci": OK})
        pr_ops._refresh_body(self.d, self.d, project(self.d), "x", BR)
        self.assertIn("left to CI: heavy", fake.calls[-1])


class Merge(RepoCase):
    def wait(self):
        """-> True when the merge may go on (a block raises)."""
        pr_checks._checks_wait(self.d, project(self.d), BR, FakeClock())
        return True

    def test_green_ci_merges(self):
        self.gh({"ci": OK})
        self.assertTrue(self.wait())

    def test_no_usable_ci_result_blocks_the_merge(self):
        for runs in ({}, {"ci": SKIP}, {"ci": OK, "test": SKIP}, {"ci": CANCELLED}):
            with self.subTest(runs):
                self.gh(runs)
                with self.assertRaises(pr_base.BlockedError):
                    self.wait()

    def test_local_gates_still_merge_without_checks(self):
        self.write_cfg(final_gates="local")
        for runs in ({}, {"ci": SKIP}):
            self.gh(runs)
            self.assertTrue(self.wait())

    def test_the_merge_waits_for_runs_that_register_late(self):
        self.gh({}, {"ci": RED})
        with self.assertRaisesRegex(pr_base.BlockedError, "not green"):
            self.wait()

    def test_a_last_read_that_proves_nothing_blocks_the_merge(self):
        for last in ({}, {"ci": OK, "late": SKIP}):
            with self.subTest(last):
                self.gh(*[{"ci": OK}] * SETTLED_READS, last)
                with self.assertRaisesRegex(pr_base.BlockedError, "no usable result"):
                    self.wait()


class RequiredChecks(RepoCase):
    """`checks_required`: names that must all pass, so a workflow that registers after the settled reads is still waited for."""

    def setUp(self):
        super().setUp()
        self.write_cfg(checks_required=["late"])

    def merge(self):
        pr_checks._checks_wait(self.d, project(self.d), BR, FakeClock())
        return True

    def test_a_required_check_that_registers_after_the_settled_reads_decides(self):
        early = [{"ci": OK}] * (SETTLED_READS + 1)
        self.gh(*early, {"ci": OK, "late": RUNNING}, {"ci": OK, "late": RED})
        verdict, text = self.read()
        self.assertEqual(verdict, FAIL, text)
        self.assertIn("late", text)
        self.gh(*early, {"ci": OK, "late": OK})
        self.assertEqual(self.read()[0], DONE)

    def test_a_required_check_that_never_registers_blocks_and_is_named(self):
        for where in ("ci", "local"):
            with self.subTest(where):
                self.write_cfg(final_gates=where)
                self.gh({"ci": OK})
                with self.assertRaisesRegex(pr_base.BlockedError, "late"):
                    self.merge()
        self.write_cfg(final_gates="ci")
        verdict, text = self.read()
        self.assertEqual(verdict, BLOCKED)
        self.assertIn("late", text)

    def test_a_required_check_that_did_not_succeed_is_red_with_local_gates_too(self):
        self.write_cfg(final_gates="local")
        for end in (SKIP, ("completed", "neutral")):
            with self.subTest(end):
                self.gh({"ci": OK, "late": end})
                with self.assertRaisesRegex(pr_base.BlockedError, "not green.*late"):
                    self.merge()

    def test_a_red_check_is_told_at_once_though_a_required_one_is_missing(self):
        fake = self.gh({"ci": RED})
        self.assertEqual(self.read()[0], FAIL)
        self.assertLess(len(fake.calls), 40)

    def test_a_required_check_run_of_another_app_counts(self):
        self.gh({"ci": OK}, checks={"late": OK}.items())
        self.assertTrue(self.merge())

    def test_a_stuck_required_job_passes_only_through_its_own_green_run(self):
        for where in ("ci", "local"):
            self.write_cfg(final_gates=where)
            with self.subTest(where, run="own"):
                self.gh({"ci": OK}, checks={"late": RUNNING}.items(), app="github-actions", job_url="https://h/o/r/actions/runs/7/job/1")
                self.assertTrue(self.merge())
            for url in ("https://h/o/r/actions/runs/70/job/1", "https://h/other", None):
                with self.subTest(where, url=url):
                    self.gh({"ci": OK}, checks={"late": RUNNING}.items(), app="github-actions", job_url=url)
                    with self.assertRaisesRegex(pr_base.BlockedError, "checks of .* still"):
                        self.merge()

    def test_a_bad_setting_is_a_config_error(self):
        for change in ({"checks_required": "late"}, {"checks_required": [""]}, {"checks_optional": ["late"]}):
            with self.subTest(change):
                self.write_cfg(**{"checks_required": ["late"], "checks_optional": [], **change})
                with self.assertRaisesRegex(ConfigError, "checks_required"):
                    project(self.d)


if __name__ == "__main__":
    unittest.main()
