"""Review checks by script, before the report preflight: an empty job diff and red related tests (red on the job, green on the job base) send the
dev back as a free round; an empty diff after PREREVIEW_FREE_ROUNDS send-backs asks the main agent; a related-test send-back stops at the cap."""

import contextlib
import io
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import review_checks, steps_review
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
    WORK_DIR,
)
from pipeline.event_cause import script_ids
from pipeline.report_preflight import PREFLIGHT_WHY
from pipeline.util import work_path
from tests.support.task_gates import TASK, _SeqBase, dev, ev

BASE = "stage-base"
TEST_CMD = "scripts/dev.sh test {files}"  # this repo's affected_test_cmd (pipeline.json)
SOURCE_ROOT = AFFECTED_SOURCE_ROOT  # this repo's affected_source_root (the default)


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
        self.assertIn(f"--test-cmd {shlex.quote(TEST_CMD)}", r["prompt"])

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
        self.assertIn(os.path.join("/wt", found[0]), review_checks._test_cmd("/wt", found[0], TEST_CMD))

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
        self.calls.append((cmd, cwd))
        path = shlex.split(cmd)[-1]
        if not os.path.isdir(os.path.join(cwd, review_checks.UV_LINK)) or not os.path.exists(path):
            return 1, "no venv or no test file"
        if "BROKEN" in Path(path).read_text(encoding="utf-8"):
            return 1, "boom"
        return 0, ""

    def test_a_test_broken_only_on_the_job_commit_fails_the_check(self):
        self.job_commit("tests/test_a.py", "BROKEN\n")
        with mock.patch.object(review_checks, "related_tests", return_value=["tests/test_a.py"]):
            passed, text = review_checks.check_tests(self.root, self.base, TEST_CMD, SOURCE_ROOT, runner=self.runner)
        self.assertFalse(passed)
        self.assertIn("tests/test_a.py", text)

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


if __name__ == "__main__":
    unittest.main()
