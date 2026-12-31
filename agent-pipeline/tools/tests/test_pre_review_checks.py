"""Review checks by script, before the report preflight: an empty job diff and red related tests (red on the job, green on the job base) send the
dev back as a free round; an empty diff after PREREVIEW_FREE_ROUNDS send-backs asks the main agent; a related-test send-back stops at the cap."""

import argparse
import contextlib
import io
import json
import os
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
    AFFECTED_SOURCE_ROOT_KEY,
    AFFECTED_TEST_CMD_KEY,
    CAUSE_EMPTY_DIFF,
    CAUSE_RELATED_TESTS,
    DONE,
    EMPTY_DIFF_WHY,
    EVENT_CAUSES,
    FAIL,
    PREREVIEW_FREE_ROUNDS,
    RELATED_TESTS_OFF_LINE,
    RELATED_TESTS_WHY,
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
SOURCE_ROOT = AFFECTED_SOURCE_ROOT  # this repo's affected_source_root (the default)


PTEST = str(Path(__file__).resolve().parent.parent / "ptest.py")
UNIT_TEST = "{head}\nimport unittest\n\n\nclass A(unittest.TestCase):\n    def test_x(self):\n        {call}\n"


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
        for _ in range(PREREVIEW_FREE_ROUNDS):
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

    def test_related_tests_check_forwards_the_project_affected_source_root(self):
        self.cfg(gates=[], **{AFFECTED_TEST_CMD_KEY: TEST_CMD, AFFECTED_SOURCE_ROOT_KEY: "src"})
        mine, _ = self.empty_check(self.dev_done(), DONE)
        r = self.nxt(mine, TASK)
        self.assertIn("--source-root src", r["prompt"])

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
        for i in range(PREREVIEW_FREE_ROUNDS):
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

    def test_a_test_red_on_the_base_too_does_not_count(self):
        # t1 red on the job and on the base; t2 red on the job only: only t2 sends the task back
        with (
            mock.patch.object(review_checks, "changed_paths", return_value=["a.py"]),
            mock.patch.object(review_checks, "related_tests", return_value=["t1", "t2"]),
            mock.patch.object(review_checks, "red_tests", return_value=[("t1", "boom"), ("t2", "crash")]),
            mock.patch.object(review_checks, "red_on_base", return_value={"t1"}),
        ):
            passed, text = review_checks.check_tests("/root", BASE, TEST_CMD, SOURCE_ROOT)
        self.assertFalse(passed)
        self.assertIn("t2", text)
        self.assertNotIn("t1", text)

    def test_tests_red_only_on_the_base_pass(self):
        with (
            mock.patch.object(review_checks, "changed_paths", return_value=["a.py"]),
            mock.patch.object(review_checks, "related_tests", return_value=["t1"]),
            mock.patch.object(review_checks, "red_tests", return_value=[("t1", "boom")]),
            mock.patch.object(review_checks, "red_on_base", return_value={"t1"}),
        ):
            self.assertTrue(review_checks.check_tests("/root", BASE, TEST_CMD, SOURCE_ROOT)[0])

    def test_bare_test_name_resolves_under_the_source_roots_tests_dir(self):
        with mock.patch.object(review_checks, "_out", return_value="test_nits_store.py\n"):
            found = review_checks.related_tests("/wt", ["x.py"], SOURCE_ROOT)
        self.assertEqual(found, [os.path.join(SOURCE_ROOT, "tests", "test_nits_store.py")])
        self.assertIn(os.path.join("/wt", found[0]), review_checks._test_cmd("/wt", found, TEST_CMD))

    def test_affected_is_run_with_the_project_source_root_not_the_pipeline_package(self):
        with mock.patch.object(review_checks, "_out", return_value="tests/test_a.py\n") as out:
            review_checks.related_tests("/wt", ["src/app.py"], "src")
        self.assertEqual(out.call_args.args[0][-3:-1], ["--root", "src"])

    def test_every_red_file_is_named_even_when_the_failures_sit_above_the_output_tail(self):
        tests = [f"tests/test_{i}.py" for i in range(45)]
        output = "\n".join(f"FAILED {t}" for t in tests)  # 45 failures: the last JOB_CHECK_TAIL_LINES name only some of them
        red = review_checks.red_tests("/wt", tests, TEST_CMD, runner=lambda cmd, cwd: (1, output))
        self.assertEqual(sorted(t for t, _ in red), sorted(tests))

    def test_a_red_run_with_long_output_and_no_named_file_counts_every_file_red(self):
        tests = [f"tests/test_{i}.py" for i in range(3)]
        output = "\n".join(["noise"] * (review_checks.JOB_CHECK_TAIL_LINES + 5))
        calls = []

        def runner(cmd, cwd):  # progress cap: a red run that names nothing must end in one more call, not loop
            calls.append(cmd)
            if len(calls) > 2:
                raise AssertionError("red_tests looped on a red run that names no file")
            return 1, output

        red = review_checks.red_tests("/wt", tests, TEST_CMD, runner=runner)
        self.assertEqual([t for t, _ in red], tests)
        self.assertEqual(len(calls), 1)

    def test_a_red_file_the_first_run_leaves_unnamed_is_still_reported(self):
        tests = ["tests/test_a.py", "tests/test_b.py"]

        def runner(cmd, cwd):  # names only the first red file of each run
            red = [t for t in tests if t in cmd]
            return 1, f"FAILED {red[0]}"

        red = review_checks.red_tests("/wt", tests, TEST_CMD, runner=runner)
        self.assertEqual([t for t, _ in red], tests)

    def test_a_green_file_the_red_run_does_not_name_is_not_red(self):
        tests = ["tests/test_a.py", "tests/test_b.py"]

        def runner(cmd, cwd):
            return (1, "FAILED tests/test_a.py") if "test_a.py" in cmd else (0, "")

        red = review_checks.red_tests("/wt", tests, TEST_CMD, runner=runner)
        self.assertEqual([t for t, _ in red], ["tests/test_a.py"])

    def test_bare_file_names_of_a_summary_line_name_their_tests(self):  # ptest prints file names, not paths
        tests = ["tools/tests/test_a.py", "tools/tests/test_b.py", "tools/tests/test_c.py"]
        output = "FAILED test_a.py, test_b.py: 3 files, 2 failed, 0 tests skipped, 1.0s"
        self.assertEqual(review_checks._named_red(tests, output), tests[:2])

    def test_a_path_that_is_a_suffix_of_a_failed_path_is_not_named_red(self):  # tests/test_x.py must not match tools/tests/test_x.py
        tests = ["tests/test_x.py", "tools/tests/test_x.py"]
        output = "FAILED tools/tests/test_x.py::test_a - AssertionError"
        self.assertEqual(review_checks._named_red(tests, output), ["tools/tests/test_x.py"])

    def test_a_suffix_colliding_green_file_is_not_red_in_red_tests(self):
        tests = ["tests/test_x.py", "tools/tests/test_x.py"]

        def runner(cmd, cwd):  # the first run is red and names only the longer path; the re-run of the unnamed one is green
            return (1, "FAILED tools/tests/test_x.py::test_a - AssertionError") if "tools/tests/test_x.py" in cmd else (0, "")

        red = review_checks.red_tests("/wt", tests, TEST_CMD, runner=runner)
        self.assertEqual([t for t, _ in red], ["tools/tests/test_x.py"])

    def test_output_lines_attach_to_a_red_file_by_whole_token_not_substring(self):
        tests = ["tests/test_x.py", "tools/tests/test_x.py"]
        output = "FAILED tools/tests/test_x.py::test_a - AssertionError\nnote about tests/test_x.py"

        def runner(cmd, cwd):  # the first run is red and names only the longer path; the re-run of the unnamed one is green
            return (1, output) if "tools/tests/test_x.py" in cmd else (0, "")

        red = review_checks.red_tests("/wt", tests, TEST_CMD, runner=runner)
        self.assertEqual([t for t, _ in red], ["tools/tests/test_x.py"])
        self.assertNotIn("note about tests/test_x.py", red[0][1])

    def test_a_run_past_the_time_budget_is_a_named_check_error_not_red_tests(self):
        expired = review_checks.subprocess.TimeoutExpired("t", 1)
        with mock.patch.object(review_checks.run_memory, "run", side_effect=expired), self.assertRaisesRegex(review_checks.CheckRunError, "ran past"):
            review_checks.red_tests("/wt", ["tests/test_a.py"], TEST_CMD)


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
    """check_tests on a real temp git repo: a base commit, then a job commit. The test runner is a fake: red when the .uv link is missing
    (the venv a dev run needs), when the test file is missing, or when the file holds BROKEN."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, "repo")
        os.mkdir(self.root)
        self.calls = []
        self.git("init", "-q")
        os.mkdir(os.path.join(self.root, review_checks.UV_LINK))  # untracked, like the real venv link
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
        if not os.path.isdir(os.path.join(cwd, review_checks.UV_LINK)):
            return 1, "no venv"
        paths = [a for a in shlex.split(cmd) if a.endswith(".py")]
        red = [p for p in paths if not os.path.exists(p) or "BROKEN" in Path(p).read_text(encoding="utf-8")]
        return (1 if red else 0), "\n".join(f"FAILED {p}" for p in red)

    def test_many_green_files_run_in_one_runner_call(self):
        self.write("tests/test_b.py", "ok\n")
        with mock.patch.object(review_checks, "related_tests", return_value=["tests/test_a.py", "tests/test_b.py"]):
            passed, _ = review_checks.check_tests(self.root, self.base, TEST_CMD, SOURCE_ROOT, runner=self.runner)
        self.assertTrue(passed)
        self.assertEqual(len(self.calls), 1)
        self.assertIn("test_a.py", self.calls[0][0])
        self.assertIn("test_b.py", self.calls[0][0])

    def test_a_related_test_runs_with_the_command_of_its_pattern_and_one_without_is_named(self):
        for name in ("tests/test_b.py", "web/b.test.ts", "web/c.test.rs"):
            self.write(name, "ok\n")
        cmd = {"*.py": "pytest {files}", "*.ts": "vitest {files}"}
        related = ["tests/test_b.py", "web/b.test.ts", "web/c.test.rs"]
        for exits, listed in (((), related[2:]), ((5,), related[1:])):
            with self.subTest(exits=exits), mock.patch.object(review_checks, "related_tests", return_value=related):
                self.calls.clear()

                def runner(cmd, cwd, exits=exits):
                    self.calls.append(cmd)
                    return (5 if exits and "vitest" in cmd else 0), ""

                passed, text = review_checks.check_tests(self.root, self.base, cmd, SOURCE_ROOT, runner=runner, empty_exits=exits)
                self.assertTrue(passed, text)
                self.assertEqual([c.split()[0] for c in self.calls], ["pytest", "vitest"])
                self.assertEqual([n for n in related if n in text], listed)

    def test_with_no_test_run_step_the_check_runs_the_changed_tests_up_to_the_limit(self):
        self.job_commit("tests/test_new.py", "x = 'BROKEN'\n")
        self.job_commit("web/b.test.ts", "ok\n")
        cmd = {"*.py": "pytest {files}"}

        def check(changed_max):
            with mock.patch.object(review_checks, "related_tests", return_value=[]):
                return review_checks.check_tests(self.root, self.base, cmd, SOURCE_ROOT, runner=self.runner, changed_max=changed_max)

        passed, text = check(20)
        self.assertFalse(passed)
        self.assertIn("red on the job", text)
        self.assertIn("web/b.test.ts (no command takes it)", text)
        passed, text = check(0)
        self.assertTrue(passed)
        self.assertIn("tests/test_new.py (over the limit of 0 files)", text)
        self.assertEqual(check(None), (True, "related tests: 0 run, none red only on the job"))

    def test_with_no_test_run_step_and_no_command_the_brief_lists_the_changed_tests(self):
        self.job_commit("tests/test_new.py", "ok\n")
        info = {"root": self.root, "base": self.base, "branch": "b", "repos": {"": self.root}}
        a = argparse.Namespace(dir=self.root, stage="s", orch_events=[])
        with mock.patch.object(briefs, "job_info", return_value=info):
            self.write("pipeline.json", json.dumps({"testrun": True}))
            self.assertEqual(briefs.unrun_tests_note(a, TASK), "")
            self.write("pipeline.json", json.dumps({"testrun": False}))
            self.assertIn("tests/test_new.py (no command takes it)", briefs.unrun_tests_note(a, TASK))

    def test_a_runner_that_is_not_installed_does_not_fail_the_check(self):
        with mock.patch.object(review_checks, "related_tests", return_value=["tests/test_a.py"]):
            passed, text = review_checks.check_tests(self.root, self.base, "no-such-runner-x {files}", SOURCE_ROOT)
        self.assertTrue(passed, text)
        self.assertIn("tests/test_a.py (the runner of its command is not installed)", text)

    def test_only_the_red_files_run_on_base_in_one_call(self):
        self.write("tests/test_b.py", "BROKEN\n")  # red on the base too: does not count
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base 2")
        self.base = self.git("rev-parse", "HEAD").strip()
        self.job_commit("tests/test_a.py", "BROKEN\n")
        with mock.patch.object(review_checks, "related_tests", return_value=["tests/test_a.py", "tests/test_b.py"]):
            passed, text = review_checks.check_tests(self.root, self.base, TEST_CMD, SOURCE_ROOT, runner=self.runner)
        self.assertFalse(passed)
        self.assertIn("tests/test_a.py", text)
        self.assertNotIn("tests/test_b.py", text)
        job_calls = [c for c in self.calls if c[1] == self.root]
        base_calls = [c for c in self.calls if c[1] != self.root]
        self.assertEqual(len(job_calls), 1)
        self.assertEqual(len(base_calls), 2)  # both red files in one call; it names only test_b, so test_a runs again and is green
        self.assertIn("test_a.py", base_calls[0][0])
        self.assertIn("test_b.py", base_calls[0][0])
        self.assertNotIn("test_b.py", base_calls[1][0])

    def test_a_base_run_that_names_only_one_of_two_red_files_proves_both(self):
        self.write("tests/test_a.py", "BROKEN\n")
        self.write("tests/test_b.py", "BROKEN\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base 2")
        self.base = self.git("rev-parse", "HEAD").strip()
        self.job_commit("src/change.py", "x\n")  # a job diff; both tests stay red on the job

        def runner(cmd, cwd):  # on the base a red run names only the first red file of the run
            self.calls.append((cmd, cwd))
            paths = [a for a in shlex.split(cmd) if a.endswith(".py")]
            red = [p for p in paths if "BROKEN" in Path(p).read_text(encoding="utf-8")]
            if cwd != self.root:
                red = red[:1]
            return (1 if red else 0), "\n".join(f"FAILED {p}" for p in red)

        with mock.patch.object(review_checks, "related_tests", return_value=["tests/test_a.py", "tests/test_b.py"]):
            passed, text = review_checks.check_tests(self.root, self.base, TEST_CMD, SOURCE_ROOT, runner=runner)
        self.assertTrue(passed, text)  # test_b is unnamed by the first base run, so it runs again there and is proven red too
        self.assertEqual(len([c for c in self.calls if c[1] != self.root]), 2)

    def test_only_the_longer_of_two_suffix_colliding_paths_is_named_red(self):
        self.write("tests/test_x.py", "ok\n")
        self.write("tools/tests/test_x.py", "ok\n")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base 2")
        self.base = self.git("rev-parse", "HEAD").strip()
        self.job_commit("tools/tests/test_x.py", "BROKEN\n")
        with mock.patch.object(review_checks, "related_tests", return_value=["tests/test_x.py", "tools/tests/test_x.py"]):
            passed, text = review_checks.check_tests(self.root, self.base, TEST_CMD, SOURCE_ROOT, runner=self.runner)
        self.assertFalse(passed)
        self.assertIn(": tools/tests/test_x.py", text)
        self.assertNotIn(": tests/test_x.py\n", text)

    def test_a_red_run_that_names_no_file_fails_the_check(self):
        def runner(cmd, cwd):  # the job run is red and names no file; the base run is green
            return (1, "crash") if cwd == self.root else (0, "")

        with mock.patch.object(review_checks, "related_tests", return_value=["tests/test_a.py"]):
            passed, text = review_checks.check_tests(self.root, self.base, TEST_CMD, SOURCE_ROOT, runner=runner)
        self.assertFalse(passed)
        self.assertIn("tests/test_a.py", text)

    def test_a_test_broken_only_on_the_job_commit_fails_the_check(self):
        self.job_commit("tests/test_a.py", "BROKEN\n")
        with mock.patch.object(review_checks, "related_tests", return_value=["tests/test_a.py"]):
            passed, text = review_checks.check_tests(self.root, self.base, TEST_CMD, SOURCE_ROOT, runner=self.runner)
        self.assertFalse(passed)
        self.assertIn("tests/test_a.py", text)

    def test_a_red_command_string_names_the_map_and_a_map_does_not(self):
        self.job_commit("tests/test_a.py", "BROKEN\n")
        for cmd, hinted in ((TEST_CMD, True), ({"*": TEST_CMD}, False)):
            for runner in (self.runner, lambda _cmd, _cwd: (5, "no tests ran")):
                with self.subTest(cmd=cmd, runner=runner), mock.patch.object(review_checks, "related_tests", return_value=["tests/test_a.py"]):
                    passed, text = review_checks.check_tests(self.root, self.base, cmd, SOURCE_ROOT, runner=runner)
                    self.assertEqual((passed, "set a map of file pattern to command" in text), (False, hinted))

    def test_a_test_file_the_job_added_is_never_run_on_the_base(self):
        self.job_commit("tests/test_new.py", "BROKEN\n")
        with mock.patch.object(review_checks, "related_tests", return_value=["tests/test_new.py"]):
            passed, _ = review_checks.check_tests(self.root, self.base, TEST_CMD, SOURCE_ROOT, runner=self.runner)
        self.assertFalse(passed)
        self.assertTrue(all(cwd == self.root for cmd, cwd in self.calls if "test_new.py" in cmd))

    def test_pytest_exit_5_is_a_named_check_error_not_a_red_test(self):
        self.job_commit("tests/test_a.py", "BROKEN\n")
        with mock.patch.object(review_checks, "related_tests", return_value=["tests/test_a.py"]):
            passed, text = review_checks.check_tests(self.root, self.base, TEST_CMD, SOURCE_ROOT, runner=lambda cmd, cwd: (5, "no tests ran"))
        self.assertFalse(passed)
        self.assertIn("pytest exit 5", text)
        self.assertNotIn("related test red on the job", text)

    def check_with_ptest(self):
        """-> check_tests of the job over the base for tests/test_a.py, run by the real ptest runner in both worktrees."""
        cmd = f"{shlex.quote(sys.executable)} -I {shlex.quote(PTEST)} --dir tests {{files}}"
        with mock.patch.object(review_checks, "related_tests", return_value=["tests/test_a.py"]):
            return review_checks.check_tests(self.root, self.base, cmd, SOURCE_ROOT)

    def base_and_job(self, base_text):
        """The base holds tests/test_a.py with BASE_TEXT; the job makes that test fail."""
        self.write("tests/test_a.py", base_text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base 2")
        self.base = self.git("rev-parse", "HEAD").strip()
        self.job_commit("tests/test_a.py", UNIT_TEST.format(head="# job", call="self.fail()"))

    def test_a_test_the_ptest_runner_cannot_load_on_the_base_is_a_check_error(self):
        self.base_and_job(UNIT_TEST.format(head="import no_such_module_on_the_base", call="self.fail()"))
        passed, text = self.check_with_ptest()
        self.assertFalse(passed)
        self.assertIn("related tests tests/test_a.py could not run in", text)
        self.assertIn("no_such_module_on_the_base", text)

    def test_a_test_the_ptest_runner_runs_red_on_the_base_is_still_proven_red(self):
        self.base_and_job(UNIT_TEST.format(head="# base", call="self.fail()"))
        passed, text = self.check_with_ptest()
        self.assertTrue(passed, text)

    def test_a_base_run_that_fails_and_names_no_file_proves_nothing(self):
        self.job_commit("tests/test_a.py", "BROKEN\n")

        def runner(cmd, cwd):  # the runner itself does not start in the base worktree
            return self.runner(cmd, cwd) if cwd == self.root else (1, "dev.sh: no venv")

        with mock.patch.object(review_checks, "related_tests", return_value=["tests/test_a.py"]):
            passed, text = review_checks.check_tests(self.root, self.base, TEST_CMD, SOURCE_ROOT, runner=runner)
        self.assertFalse(passed)
        self.assertIn("could not run", text)
        self.assertIn("no venv", text)

    def test_a_pytest_collection_error_on_the_base_is_a_check_error(self):
        base_output = "ERROR collecting tests/test_a.py\nERROR tests/test_a.py\nInterrupted: 1 error during collection\n"
        self.job_commit("tests/test_a.py", "BROKEN\n")
        with mock.patch.object(review_checks, "related_tests", return_value=["tests/test_a.py"]):
            passed, text = review_checks.check_tests(
                self.root, self.base, TEST_CMD, SOURCE_ROOT, runner=lambda cmd, cwd: self.runner(cmd, cwd) if cwd == self.root else (2, base_output)
            )
        self.assertFalse(passed)
        self.assertIn("could not run", text)

    def test_the_real_pytest_import_error_on_the_base_is_a_check_error(self):
        self.base_and_job("import no_such_module_on_the_base\n")
        cmd = f"{shlex.quote(sys.executable)} -m pytest -q -p no:cacheprovider {{files}}"
        with mock.patch.object(review_checks, "related_tests", return_value=["tests/test_a.py"]):
            passed, text = review_checks.check_tests(self.root, self.base, cmd, SOURCE_ROOT)
        self.assertFalse(passed)
        self.assertIn("could not run", text)


if __name__ == "__main__":
    unittest.main()
