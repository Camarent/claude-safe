"""Review checks by script, before the report preflight: an empty job diff and red related tests send the
dev back as a free round; an empty diff after REVIEW_CHECK_FREE_ROUNDS send-backs asks the main agent; a related-test send-back stops at the cap."""

import argparse
import contextlib
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs, review_checks, steps_review
from pipeline.configuration import (
    AFFECTED_SOURCE_ROOT,
    AFFECTED_TEST_CMD_KEY,
    CAUSE_EMPTY_DIFF,
    CAUSE_RELATED_TESTS,
    DONE,
    EMPTY_DIFF_WHY,
    EVENT_CAUSES,
    FAIL,
    OVERLOAD_OUTPUT_RES,
    RELATED_TESTS_OFF_LINE,
    RELATED_TESTS_WHY,
    REVIEW_CHECK_FREE_ROUNDS,
    UNRUN_FILE_NAME,
    WORK_DIR,
)
from pipeline.event_cause import script_ids
from pipeline.file_commands import NO_COMMAND, not_run_line
from pipeline.report_preflight import PREFLIGHT_WHY
from pipeline.util import work_path
from tests.support.task_gates import TASK, _SeqBase, dev, ev

BASE = "stage-base"
TEST_CMD = "scripts/dev.sh test {files}"  # this repo's affected_test_cmd (pipeline.json)
SOURCE_ROOT = AFFECTED_SOURCE_ROOT


class ReviewChecksDispatchTest(_SeqBase):
    def setUp(self):
        super().setUp()
        self.cfg(gates=[], **{AFFECTED_TEST_CMD_KEY: TEST_CMD})
        patcher = mock.patch.object(steps_review, "job_info", return_value={"root": self.d, "base": BASE})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.brief = work_path(os.path.join(self.d, WORK_DIR, "s"), TASK["id"] + ".md", create=True)
        Path(self.brief).write_text("Title\nDone: C1 fix it\n", encoding="utf-8")
        self.rep = Path(self.d, "d1.md")
        self.rep.write_text("C1 done.\n", encoding="utf-8")

    def dev_done(self):
        return [dev("d1"), ev("report", id="d1", role="dev", verdict=DONE, file=str(self.rep))]

    def check_dispatch(self, i, why):
        return ev("dispatch", id=i, agent="script", role="script", model=None, why=why)

    def check_report(self, i, verdict):
        f = Path(self.d, f"{i}.md")
        f.write_text(f"VERDICT: {verdict}\nmsg\n", encoding="utf-8")
        return ev("report", id=i, role="script", verdict=verdict, file=str(f))

    def empty_check(self, mine, verdict):
        """mine + the empty-diff check dispatched and reported with VERDICT."""
        i = f"ec{len(mine)}"
        return [*mine, self.check_dispatch(i, EMPTY_DIFF_WHY), self.check_report(i, verdict)], None

    def test_dev_done_dispatches_the_empty_diff_check_before_the_preflight(self):
        r = self.nxt(self.dev_done(), TASK)
        self.assertEqual((r["role"], r["why"]), ("script", EMPTY_DIFF_WHY))
        self.assertIn("pipeline/review_checks.py", r["prompt"])
        self.assertIn("--check empty", r["prompt"])
        self.assertIn(BASE, r["prompt"])

    def test_a_no_change_task_lets_the_empty_check_pass_an_empty_job(self):
        self.assertNotIn("--allow-empty", self.nxt(self.dev_done(), TASK)["prompt"])
        Path(self.brief).write_text("Title\nNo-change: allowed\nDone: C1 holds\n", encoding="utf-8")
        self.assertIn("--allow-empty", self.nxt(self.dev_done(), TASK)["prompt"])

    def test_empty_diff_fail_sends_the_dev_back_free_with_no_reviewer(self):
        mine, _ = self.empty_check(self.dev_done(), FAIL)
        r = self.nxt(mine, TASK)
        self.assertEqual((r["action"], r["role"], r["free"]), ("dispatch", "dev", True))
        self.assertNotEqual(r["role"], "reviewer")

    def test_empty_diff_check_is_skipped_for_report_and_research_tasks(self):
        for kind in ("report", "research"):
            with self.subTest(kind=kind), mock.patch.object(steps_review, "task_type", return_value=kind):
                self.assertNotEqual(self.nxt(self.dev_done(), TASK)["why"], EMPTY_DIFF_WHY)

    def test_empty_diff_after_the_send_backs_asks_main_never_the_reviewer(self):
        mine = self.dev_done()
        for _ in range(REVIEW_CHECK_FREE_ROUNDS):
            mine, _ = self.empty_check(mine, FAIL)
            mine.append(dev("e", free=True))
            mine.append(ev("report", id="e", role="dev", verdict=DONE, file=str(self.rep)))
        mine, _ = self.empty_check(mine, FAIL)
        r = self.nxt(mine, TASK)
        self.assertEqual(r["action"], "ask_main")
        self.assertIn("send-backs", r["message"])

    def test_empty_diff_done_goes_on_to_the_related_tests_check(self):
        mine, _ = self.empty_check(self.dev_done(), DONE)
        r = self.nxt(mine, TASK)
        self.assertEqual((r["role"], r["why"]), ("script", RELATED_TESTS_WHY))
        self.assertIn("--check tests", r["prompt"])

    def test_related_tests_check_runs_the_project_affected_test_cmd(self):
        mine, _ = self.empty_check(self.dev_done(), DONE)
        r = self.nxt(mine, TASK)
        self.assertIn(f"--test-cmd {shlex.quote(json.dumps(TEST_CMD))}", r["prompt"])

    def reviewer_brief(self, *events):
        return briefs.prompt_for(argparse.Namespace(dir=self.d, stage="s", orch_events=list(events)), TASK, "reviewer", None, "r1")

    def test_the_reviewer_brief_names_every_test_file_that_did_not_run(self):
        line = not_run_line({f"web/{i}.test.ts": NO_COMMAND for i in range(200)})  # longer than the output tail the brief carries
        report = Path(self.d, "tr.md")
        report.write_text(f"VERDICT: DONE\n{line}\n", encoding="utf-8")
        related = [{**self.check_dispatch("x", RELATED_TESTS_WHY), "task": TASK["id"]}, {"ev": "report", "id": "x", "task": TASK["id"], "file": str(report)}]
        self.assertNotIn("not run", self.reviewer_brief())
        self.assertIn(line, self.reviewer_brief(*related))
        Path(self.d, WORK_DIR, "s", UNRUN_FILE_NAME.format(task=TASK["id"])).write_text(line, encoding="utf-8")
        self.assertEqual(self.reviewer_brief().count(line), 1)  # no event names a test run: the way after a BLOCKED dev
        self.assertEqual(self.reviewer_brief(*related).count(line), 1)
        self.assertIn("Run the ones that matter for this task yourself", self.reviewer_brief())

    def test_the_related_tests_check_runs_the_changed_tests_only_with_no_test_run_step(self):
        for on in (False, True):
            with self.subTest(testrun=on):
                self.cfg(gates=[], testrun=on, changed_tests_max=7, **{AFFECTED_TEST_CMD_KEY: TEST_CMD})
                a = argparse.Namespace(dir=self.d, stage="s", orch_events=None)
                mine, _ = self.empty_check(self.dev_done(), DONE)
                r = steps_review._review_check_script(a, TASK, mine, "r1")
                assert r is not None
                self.assertEqual("--changed-max 7" in r["prompt"], not on)

    def test_foreign_repo_without_affected_test_cmd_prints_the_off_line_and_passes(self):
        # A foreign project: its own tests, no scripts/dev.sh, and no affected_test_cmd in its pipeline.json.
        Path(self.d, "tests").mkdir()
        Path(self.d, "tests", "test_own.py").write_text("def test_own():\n    pass\n", encoding="utf-8")
        self.cfg(gates=[])
        mine, _ = self.empty_check(self.dev_done(), DONE)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            r = self.nxt(mine, TASK)
        self.assertIn(RELATED_TESTS_OFF_LINE, err.getvalue())
        self.assertEqual(r["why"], PREFLIGHT_WHY)

    def test_red_related_test_sends_the_dev_back_free(self):
        mine, _ = self.empty_check(self.dev_done(), DONE)
        r = self.nxt(mine, TASK)
        mine += [self.check_dispatch(r["id"], RELATED_TESTS_WHY), self.check_report(r["id"], FAIL)]
        back = self.nxt(mine, TASK)
        self.assertEqual((back["action"], back["role"], back["free"]), ("dispatch", "dev", True))

    def test_related_test_sends_back_stop_at_the_cap_then_the_check_is_skipped(self):
        mine, _ = self.empty_check(self.dev_done(), DONE)
        for i in range(REVIEW_CHECK_FREE_ROUNDS):
            mine += [
                self.check_dispatch(f"rt{i}", RELATED_TESTS_WHY),
                self.check_report(f"rt{i}", FAIL),
                dev(f"e{i}", free=True),
                ev("report", id=f"e{i}", role="dev", verdict=DONE, file=str(self.rep)),
            ]
        mine, _ = self.empty_check(mine, DONE)
        self.assertEqual(self.nxt(mine, TASK)["why"], PREFLIGHT_WHY)

    def test_both_checks_done_go_on_to_the_preflight(self):
        mine, _ = self.empty_check(self.dev_done(), DONE)
        r = self.nxt(mine, TASK)
        mine += [self.check_dispatch(r["id"], RELATED_TESTS_WHY), self.check_report(r["id"], DONE)]
        self.assertEqual(self.nxt(mine, TASK)["why"], PREFLIGHT_WHY)

    def test_the_new_causes_are_event_causes(self):
        self.assertIn(CAUSE_EMPTY_DIFF, EVENT_CAUSES)
        self.assertIn(CAUSE_RELATED_TESTS, EVENT_CAUSES)
        self.assertEqual(script_ids([self.check_dispatch("x", EMPTY_DIFF_WHY)], CAUSE_EMPTY_DIFF), {"x"})


class ReviewCheckScriptTest(unittest.TestCase):
    def test_empty_diff_check_fails_when_no_file_changed(self):
        with mock.patch.object(review_checks, "changed_paths", return_value=[]):
            passed, text = review_checks.check_empty("/root", BASE)
        self.assertFalse(passed)
        self.assertIn(BASE, text)

    def test_empty_diff_check_passes_when_a_file_changed(self):
        with mock.patch.object(review_checks, "changed_paths", return_value=["a.py"]):
            self.assertTrue(review_checks.check_empty("/root", BASE)[0])

    def test_allowed_empty_diff_passes_only_with_a_clean_worktree(self):
        for status, want in (("", True), (" M a.py", False)):
            with (
                self.subTest(status=status),
                mock.patch.object(review_checks, "changed_paths", return_value=[]),
                mock.patch.object(review_checks.gitx, "out", return_value=status),
            ):
                self.assertEqual(review_checks.check_empty("/root", BASE, allow_empty=True)[0], want)

    def test_bare_test_name_resolves_under_the_source_roots_tests_dir(self):
        with mock.patch.object(review_checks, "_out", return_value="test_nits_store.py\n"):
            found = review_checks.related_tests("/wt", ["x.py"], SOURCE_ROOT)
        self.assertEqual(found, [os.path.join(SOURCE_ROOT, "tests", "test_nits_store.py")])
        self.assertIn(os.path.join("/wt", found[0]), review_checks._test_cmd("/wt", found, TEST_CMD))

    def test_affected_is_run_with_the_project_source_root_not_the_pipeline_package(self):
        with mock.patch.object(review_checks, "_out", return_value="tests/test_a.py\n") as out:
            review_checks.related_tests("/wt", ["src/app.py"], "src")
        self.assertEqual(out.call_args.args[0][-3:-1], ["--root", "src"])


class ForeignProjectRelatedTestsTest(unittest.TestCase):
    """related_tests on a foreign project's temp repo: its own src and tests dirs, no pipeline tests. affected.py runs for real."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, "proj")
        Path(self.root, "pkg").mkdir(parents=True)
        Path(self.root, "tests").mkdir()
        Path(self.root, "pkg", "app.py").write_text("def answer():\n    return 1\n", encoding="utf-8")
        Path(self.root, "tests", "test_app.py").write_text("from pkg.app import answer\n\n\ndef test_answer():\n    assert answer() == 1\n", encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)

    def test_foreign_projects_own_test_file_is_the_one_listed(self):
        found = review_checks.related_tests(self.root, ["pkg/app.py"], ".")
        self.assertEqual(found, [os.path.join("tests", "test_app.py")])


class RelatedTestsOnTempRepoTest(unittest.TestCase):
    """check_tests on a real temp git repo: a base commit, then a job commit. The test runner is a fake: red when
    the test file is missing or holds BROKEN."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, "repo")
        os.mkdir(self.root)
        self.calls = []
        self.git("init", "-q")
        self.write("tests/test_a.py", "ok\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.base = self.git("rev-parse", "HEAD").strip()

    def git(self, *args):
        r = subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=self.root,
            stdout=subprocess.PIPE,
            text=True,
            check=True,
        )
        return r.stdout

    def write(self, rel, text):
        path = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        Path(path).write_text(text, encoding="utf-8")

    def job_commit(self, rel, text):
        self.write(rel, text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "job")

    def runner(self, cmd, cwd):
        """One fake pytest run: every test path in CMD is red when its file is missing or holds BROKEN;
        red files are named in the output like the FAILED summary."""
        self.calls.append((cmd, cwd))
        paths = [a for a in shlex.split(cmd) if a.endswith(".py")]
        red = [p for p in paths if not os.path.exists(p) or "BROKEN" in Path(p).read_text(encoding="utf-8")]
        return (1 if red else 0), "\n".join(f"FAILED {p}" for p in red)

    def test_many_green_files_run_in_one_runner_call(self):
        self.write("tests/test_b.py", "ok\n")
        with mock.patch.object(review_checks, "related_tests", return_value=["tests/test_a.py", "tests/test_b.py"]):
            passed, _ = review_checks.check_tests(self.root, self.base, TEST_CMD, runner=self.runner)
        self.assertTrue(passed)
        self.assertEqual(len(self.calls), 1)
        self.assertIn("test_a.py", self.calls[0][0])
        self.assertIn("test_b.py", self.calls[0][0])

    def test_a_related_test_runs_with_the_command_of_its_pattern_and_one_without_is_named(self):
        for name in ("tests/test_b.py", "web/b.test.ts", "web/c.test.rs"):
            self.write(name, "ok\n")
        cmd = {"*.py": "pytest {files}", "*.ts": "vitest {files}"}
        related = ["tests/test_b.py", "web/b.test.ts", "web/c.test.rs"]
        for code, listed in ((0, related[2:]), (5, [related[0], related[2]])):  # 5: pytest found no test
            with self.subTest(code=code), mock.patch.object(review_checks, "related_tests", return_value=related):
                self.calls.clear()

                def runner(cmd, cwd, code=code):
                    self.calls.append(cmd)
                    return (code if "pytest" in cmd else 0), ""

                passed, text = review_checks.check_tests(self.root, self.base, cmd, runner=runner)
                self.assertTrue(passed, text)
                self.assertEqual([c.split()[0] for c in self.calls], ["pytest", "vitest"])
                self.assertEqual([n for n in related if n in text], listed)

    def test_with_no_test_run_step_the_check_runs_the_changed_tests_up_to_the_limit(self):
        self.job_commit("tests/test_new.py", "x = 'BROKEN'\n")
        self.job_commit("web/b.test.ts", "ok\n")
        cmd = {"*.py": "pytest {files}"}

        def check(changed_max):
            with mock.patch.object(review_checks, "related_tests", return_value=[]):
                return review_checks.check_tests(self.root, self.base, cmd, runner=self.runner, changed_max=changed_max)

        passed, text = check(20)
        self.assertFalse(passed)
        self.assertIn("related tests tests/test_new.py red, exit 1", text)
        self.assertIn("web/b.test.ts (no command takes it)", text)
        passed, text = check(0)
        self.assertTrue(passed)
        self.assertIn("tests/test_new.py (over the limit of 0 files)", text)
        self.assertEqual(check(None), (True, "related tests: 0 run, none red"))

    def test_with_no_test_run_step_and_no_command_the_brief_lists_the_changed_tests(self):
        self.job_commit("tests/test_new.py", "ok\n")
        info = {"root": self.root, "base": self.base, "branch": "b", "repos": {"": self.root}}
        a = argparse.Namespace(dir=self.root, stage="s", orch_events=[])
        with mock.patch.object(briefs, "job_info", return_value=info):
            self.write("pipeline.local.json", json.dumps({"testrun": True}))
            self.assertEqual(briefs.unrun_tests_note(a, TASK), "")
            self.write("pipeline.local.json", json.dumps({"testrun": False}))
            self.assertIn("tests/test_new.py (no command takes it)", briefs.unrun_tests_note(a, TASK))

    def test_a_runner_that_is_not_installed_does_not_fail_the_check(self):
        with mock.patch.object(review_checks, "related_tests", return_value=["tests/test_a.py"]):
            passed, text = review_checks.check_tests(self.root, self.base, "no-such-runner-x {files}")
        self.assertTrue(passed, text)
        self.assertIn("tests/test_a.py (the runner of its command is not installed)", text)

    def check(self, runner, cmd=TEST_CMD, related=("tests/test_a.py",)):
        with mock.patch.object(review_checks, "related_tests", return_value=list(related)):
            return review_checks.check_tests(self.root, self.base, cmd, runner=runner)

    def test_a_red_exit_fails_the_check_whatever_the_output_says_and_the_base_is_never_run(self):
        self.write("tests/test_a.py", "BROKEN\n")  # red on the base too: still red
        self.git("commit", "-qam", "base 2")
        self.base = self.git("rev-parse", "HEAD").strip()
        self.job_commit("src/change.py", "x\n")
        for out in ("", "crash", "FAILED other.py", "ok: all passed"):
            for code in (1, 2, 4):
                calls: list[str] = []
                with self.subTest(out=out, code=code):
                    passed, text = self.check(lambda _cmd, cwd, out=out, code=code, calls=calls: calls.append(cwd) or (code, out))
                    self.assertFalse(passed)
                    self.assertIn(f"related tests tests/test_a.py red, exit {code}", text)
                    self.assertEqual(calls, [self.root])
        self.assertFalse(self.check(self.runner)[0])

    def test_a_run_past_the_time_budget_is_unfinished_and_a_real_red_is_told_first(self):
        expired = subprocess.TimeoutExpired("t", 1)
        with mock.patch.object(review_checks.run_memory, "run", side_effect=expired):
            passed, text = self.check(review_checks._run_test)
        self.assertFalse(passed)
        self.assertIn("did not finish", text)
        self.assertTrue(any(re.search(rx, f"VERDICT: FAIL\n{text}") for rx in OVERLOAD_OUTPUT_RES), text)  # overload_wait reruns it

        def runner(cmd, cwd):
            return (review_checks.TIMEOUT_EXIT, "`t` ran past 1 s and was stopped") if "slow" in cmd else (1, "boom")

        passed, text = self.check(runner, {"a*": "slow {files}", "b*": "quick {files}"}, ("a.x", "b.x"))
        self.assertFalse(passed)
        self.assertTrue(text.startswith("related tests b.x red, exit 1"), text)
        self.assertIn("related tests a.x did not finish", text)

    def test_a_red_command_string_names_the_map_and_a_map_does_not(self):
        self.job_commit("tests/test_a.py", "BROKEN\n")
        for cmd, hinted in ((TEST_CMD, True), ({"*": TEST_CMD}, False)):
            for runner in (self.runner, lambda _cmd, _cwd: (2, "crash")):
                with self.subTest(cmd=cmd, runner=runner), mock.patch.object(review_checks, "related_tests", return_value=["tests/test_a.py"]):
                    passed, text = review_checks.check_tests(self.root, self.base, cmd, runner=runner)
                    self.assertEqual((passed, "set a map of file pattern to command" in text), (False, hinted))


if __name__ == "__main__":
    unittest.main()
