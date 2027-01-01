"""The red CI text of pr-ready carries the log tail of each failed workflow run; a check run without a workflow run, or an unreadable log, still gives the red text. Fake gh only."""

import json
import os
import sys
import tempfile
import unittest
import unittest.mock as mock
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base, pr_ready
from pipeline.configuration import PR_FAILED_NAMES_KEY, PR_GATE_TAIL_LINES_KEY
from pipeline.pr_checks import CiRedError

SHA = "abc123"
BR = "stage/x"
RUN_ID = 4242
FAILED_RUN = json.dumps([{"name": "ci", "status": "COMPLETED", "conclusion": "FAILURE", "startedAt": "", "databaseId": RUN_ID}])
NO_RUN = json.dumps([])
CODEQL = {"name": "CodeQL", "app": {"slug": "github-advanced-security"}, "status": "COMPLETED", "conclusion": "failure"}


def R(rc=0, out="", err=""):
    return SimpleNamespace(returncode=rc, stdout=out, stderr=err, args=["gh", "run", "list", "--commit", SHA])


def checks_red():
    """The red result of `gh run list --commit SHA` that _pr_checks returns: rc 1, the sha last in args."""
    return SimpleNamespace(returncode=1, stdout="ci", stderr="", args=["gh", "run", "list", "--commit", SHA])


def fake_gh(runs, log=None, view_rc=0, check_runs=()):
    """A gh runner: `gh run list` answers RUNS, `gh api` the check runs, `gh run view` the LOG (or the error when VIEW_RC is set). Records every call in CALLS."""
    calls = []

    def run(args, cwd=None, timeout=120, env=None):
        calls.append(list(args))
        line = " ".join(args)
        if line.startswith("gh repo view"):
            return R(0, json.dumps({"nameWithOwner": "o/r"}))
        if line.startswith("gh run list"):
            return R(0, runs)
        if line.startswith("gh api"):
            return R(0, json.dumps({"check_runs": list(check_runs)}))
        if line.startswith("gh run view"):
            return R(view_rc, log or "", "" if not view_rc else "HTTP 404: logs gone")
        return R(0)

    return run, calls


class CiLogTailTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.repo = self.tmp.name

    def red(self, cfg, runs, log=None, view_rc=0, check_runs=()):
        fake, calls = fake_gh(runs, log, view_rc, check_runs)
        with mock.patch.object(pr_base, "run", side_effect=fake):
            err = pr_ready.red_ci(self.repo, cfg, BR, checks_red())
        self.assertIsInstance(err, CiRedError)
        return str(err), calls

    def test_run_list_asks_for_database_id(self):
        _, calls = self.red({}, FAILED_RUN, log="x")
        fields = [c[c.index("--json") + 1] for c in calls if c[:3] == ["gh", "run", "list"] and "--json" in c]
        self.assertIn("name,status,conclusion,startedAt,databaseId", fields)

    def test_blocked_text_has_last_log_line_not_first(self):
        log = "\n".join(f"row {i}" for i in range(50))
        text, calls = self.red({PR_GATE_TAIL_LINES_KEY: 3}, FAILED_RUN, log=log)
        self.assertIn("row 49", text)
        self.assertNotIn("row 0", text)
        self.assertIn(["gh", "run", "view", str(RUN_ID), "--log-failed"], calls)

    def test_early_failed_line_is_not_moved_into_run_tail(self):
        log = "\n".join(["FAILED test_x"] + [f"row {i}" for i in range(1, 50)])
        text, _ = self.red({PR_GATE_TAIL_LINES_KEY: 3}, FAILED_RUN, log=log)
        self.assertIn("row 49", text)
        self.assertNotIn("FAILED test_x", text)

    def test_text_names_run_and_sha(self):
        text, _ = self.red({PR_GATE_TAIL_LINES_KEY: 2}, FAILED_RUN, log="a\nb\nc")
        self.assertIn(f"CI red on {BR} at {SHA}", text)
        self.assertIn(f"ci (run {RUN_ID})", text)

    def test_unreadable_log_still_gives_red_text(self):
        text, _ = self.red({PR_GATE_TAIL_LINES_KEY: 2}, FAILED_RUN, view_rc=1)
        self.assertIn(f"CI red on {BR} at {SHA}", text)
        self.assertIn("failed log unreadable", text)
        self.assertIn("HTTP 404", text)

    def test_check_run_without_workflow_run_gives_red_text(self):
        text, _ = self.red({PR_GATE_TAIL_LINES_KEY: 2}, NO_RUN, check_runs=[CODEQL])
        self.assertIn(f"CI red on {BR} at {SHA}: CodeQL", text)
        self.assertNotIn("log", text)

    def test_zero_setting_gives_no_log(self):
        text, calls = self.red({PR_GATE_TAIL_LINES_KEY: 0}, FAILED_RUN, log="x\ny")
        self.assertIn(f"CI red on {BR} at {SHA}", text)
        self.assertFalse(any(c[1:3] == ["run", "view"] for c in calls))

    def test_red_text_names_failed_pytest_and_unittest_tests(self):
        log = "ci\tTest\tFAILED tests/test_a.py::test_x - assert 1 == 2\nci\tTest\tFAIL: test_y (tests.test_b.Case)\nrow 1"
        text, _ = self.red({PR_GATE_TAIL_LINES_KEY: 3}, FAILED_RUN, log=log)
        self.assertIn("failed tests: tests/test_a.py::test_x, test_y (tests.test_b.Case)", text.split("\n")[0])

    def test_failed_names_are_bounded_by_setting(self):
        log = "FAILED tests/test_a.py::test_x - a\nFAILED tests/test_a.py::test_z - b"
        text, _ = self.red({PR_GATE_TAIL_LINES_KEY: 3, PR_FAILED_NAMES_KEY: 1}, FAILED_RUN, log=log)
        self.assertIn("failed tests: tests/test_a.py::test_x, last 3 lines", text)

    def test_zero_names_setting_gives_no_failed_tests_line(self):
        log = "FAILED tests/test_a.py::test_x - a\nrow 1"
        text, _ = self.red({PR_GATE_TAIL_LINES_KEY: 3, PR_FAILED_NAMES_KEY: 0}, FAILED_RUN, log=log)
        self.assertNotIn("failed tests", text)
        self.assertIn("row 1", text)

    def test_a_red_job_of_a_run_that_still_goes_on_gives_its_log(self):
        """The red job of the batch of 2027-01-01 ended 6.5 minutes before the run did, and `gh run view` gives no log until then."""
        running = json.dumps([{"name": "ci", "status": "in_progress", "conclusion": "", "startedAt": "x", "databaseId": RUN_ID}])
        url = f"https://github.com/o/r/actions/runs/{RUN_ID}/job/9"
        job = {"id": 9, "name": "test (1)", "app": {"slug": "github-actions"}, "status": "completed", "conclusion": "failure", "details_url": url}
        log = "FAILED tests/test_a.py::test_x - a\n##[error]Process completed with exit code 1.\nclean up\n"
        plain, calls = fake_gh(running, check_runs=[job])

        def old_gh(args, *rest, **kw):
            if any("/actions/jobs/9/logs" in word for word in args):
                calls.append(list(args))
                return R(1, "", "unknown flag: --allow-escape-sequences") if "--allow-escape-sequences" in args else R(0, log)
            return plain(args, *rest, **kw)

        with mock.patch.object(pr_base, "run", side_effect=old_gh):
            text = str(pr_ready.red_ci(self.repo, {PR_GATE_TAIL_LINES_KEY: 2}, BR, checks_red()))
        self.assertIn("failed tests: tests/test_a.py::test_x", text.split("\n")[0])
        self.assertNotIn("clean up", text)
        self.assertFalse(any(c[:3] == ["gh", "run", "view"] for c in calls), calls)

    def test_bare_failed_word_is_not_a_test_name(self):
        log = "FAILED test_x\nthe build FAILED somewhere"
        text, _ = self.red({PR_GATE_TAIL_LINES_KEY: 3}, FAILED_RUN, log=log)
        self.assertNotIn("failed tests", text)


if __name__ == "__main__":
    unittest.main()
