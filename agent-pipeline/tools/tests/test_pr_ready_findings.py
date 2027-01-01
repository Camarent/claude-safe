"""pr-ready reads the PR alerts: a new alert is FAIL with a brief (BLOCKED with --final), old alerts pass, an unreadable read blocks."""

import json
import os
import sys
import tempfile
import unittest
import unittest.mock as mock
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import configuration, pr_base, pr_checkruns, pr_checks, pr_findings, pr_ops, pr_ready
from pipeline.configuration import FAIL

CFG = {"ci_available": True}
VIEW = {"number": 7, "baseRefName": "master", "createdAt": "2026-01-01T00:00:00Z", "headRefOid": "sha"}
HEAD_VIEW = {**VIEW, "headRefOid": "sha", "isDraft": False}


def findings_run(a_dir, cfg, final, rnd=1):
    return pr_checks.FindingsRun(a_dir=a_dir, repo=a_dir, cfg=cfg, stage="s", br="b", final=final, rnd=rnd)


_NO_LOG_TAILS = mock.patch.object(pr_ready, "red_logs", return_value=([], ""))  # the real read runs gh; test_pr_ci_log_tail covers it


def setUpModule():
    _NO_LOG_TAILS.start()


def tearDownModule():
    _NO_LOG_TAILS.stop()


def R(rc=0, out="", err=""):
    return SimpleNamespace(returncode=rc, stdout=out, stderr=err, args=["gh", "run", "list", "--commit", "sha"])


def fake(table):
    """Runner: the first table key that is a prefix of the space-joined command wins; default R(0)."""

    def run(args, cwd=None, timeout=120):
        line = " ".join(args)
        for k, v in table.items():
            if line.startswith(k):
                return v
        return R(0)

    return run


RUNS_GREEN = json.dumps([{"name": "ci", "status": "completed", "conclusion": "success"}])
CODEQL_RED = json.dumps([{"name": "CodeQL", "app": {"slug": "github-advanced-security"}, "status": "completed", "conclusion": "failure"}])
HEAD = {"gh repo view": R(0, '{"nameWithOwner": "o/r"}')}
RED_TABLE = {**HEAD, "gh pr ready": R(0), "gh run list": R(0, RUNS_GREEN), "gh api": R(0, json.dumps({"check_runs": json.loads(CODEQL_RED)}))}


def alert(url="https://github.com/o/r/security/code-scanning/1", kind="code"):
    return pr_findings.Alert(kind=kind, number=1, rule="py/sql", severity="high", path="a.py", line=3, message="m", help="h", url=url)


class FindingsGateTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enter(mock.patch.object(pr_checks, "has_origin", return_value=True))
        self.enter(mock.patch.object(pr_checks, "has_origin", return_value=True))
        self.enter(mock.patch.object(pr_base, "view", side_effect=lambda _repo, _br, field: VIEW[field]))

    def enter(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def gate(self, found, final=False):
        self.enter(mock.patch.object(pr_findings, "pr_alerts", return_value=found))
        return pr_checks.findings_gate(findings_run(self.tmp.name, CFG, final))

    def test_new_alert_is_found_and_brief_written(self):
        with self.assertRaises(pr_checks.FindingsFoundError) as cm:
            self.gate({"new": [alert()], "old": []})
        text = str(cm.exception)
        self.assertIn("py/sql", text)
        self.assertIn("https://github.com/o/r/security/code-scanning/1", text)
        brief = text.split("brief: ")[1].split("\n")[0]
        self.assertTrue(os.path.isfile(brief))

    def test_final_new_alert_is_blocked_not_found(self):
        with self.assertRaises(pr_base.BlockedError) as cm:
            self.gate({"new": [alert()], "old": []}, final=True)
        self.assertNotIsInstance(cm.exception, pr_checks.FindingsFoundError)
        self.assertIn("https://github.com/o/r/security/code-scanning/1", str(cm.exception))

    def test_old_alert_only_passes_with_note(self):
        note = self.gate({"new": [], "old": [alert(url="https://x/old")]})
        self.assertEqual(note, "no new findings; old: https://x/old")

    def test_unreadable_alerts_block(self):
        self.enter(mock.patch.object(pr_findings, "pr_alerts", side_effect=pr_findings.FindingsReadError("gh api failed")))
        with self.assertRaises(pr_base.BlockedError) as cm:
            pr_checks.findings_gate(findings_run(self.tmp.name, CFG, False))
        self.assertIsInstance(cm.exception, pr_findings.FindingsReadError)

    def test_off_without_ci_or_origin_checks_nothing(self):
        self.enter(mock.patch.object(pr_findings, "pr_alerts", side_effect=AssertionError("must not be called")))
        self.assertEqual(pr_checks.findings_gate(findings_run(self.tmp.name, {"ci_available": False}, False)), "")


class ReadyStepTest(unittest.TestCase):
    """The ready step of _pr_step runs the findings gate after _ready."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, value in (
            ("_no_push_note", ""),
            ("_pushed", None),
            ("_open_pr", "opened"),
            ("_ready", "ready"),
            ("web_note", ""),
            ("skipped_notes", ""),
            ("append_body", None),
        ):
            patcher = mock.patch.object(pr_ops, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        for patcher in (
            mock.patch.object(pr_checks, "has_origin", return_value=True),
            mock.patch.object(pr_checks, "has_origin", return_value=True),
            mock.patch.object(pr_base, "view", side_effect=lambda _repo, _br, field: VIEW[field]),
            mock.patch.object(pr_ready, "gates_gate", return_value="gates"),
            mock.patch.object(pr_ready, "pr_checks", return_value=R(0)),
            mock.patch.object(pr_ready, "failing", return_value=["CodeQL"]),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def red_ci(self):
        """Patch: the checks of the draft PR read red (the CI wait sees one failed run)."""
        return mock.patch.object(pr_ready, "pr_checks", return_value=R(1, "CodeQL failed"))

    def step(self, found, final=False):
        with mock.patch.object(pr_findings, "pr_alerts", return_value=found):
            return pr_ops._pr_step("ready", self.tmp.name, self.tmp.name, CFG, "s", "b", final, 1)

    def test_new_alert_stops_the_ready_step(self):
        with self.assertRaises(pr_checks.FindingsFoundError):
            self.step({"new": [alert()], "old": []})

    def test_clean_ready_step_ends_with_the_findings_note(self):
        self.assertTrue(self.step({"new": [], "old": []}).endswith("no new findings; old: none"))

    def test_red_ci_with_new_alert_is_found_not_blocked(self):
        with self.red_ci(), self.assertRaises(pr_checks.FindingsFoundError) as cm:
            self.step({"new": [alert()], "old": []})
        self.assertIn("brief: ", str(cm.exception))

    def test_red_ci_with_new_alert_puts_the_failed_tests_in_the_brief(self):
        tails = "CodeQL (run 9), failed tests: tests/test_login.py::test_redirect_loop, last 2 lines:\n> assert 1 == 2"
        with (
            mock.patch.object(pr_ready, "red_logs", return_value=(["tests/test_login.py::test_redirect_loop"], tails)),
            self.red_ci(),
            self.assertRaises(pr_checks.FindingsFoundError) as cm,
        ):
            self.step({"new": [alert()], "old": []})
        brief = str(cm.exception).split("brief: ")[1].split("\n")[0]
        with open(brief, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("## Failing CI", text)
        self.assertIn("test_redirect_loop", text)
        self.assertIn("CI red on b at sha: CodeQL", text)

    def test_red_gates_and_red_ci_with_new_alert_put_the_failed_tests_in_the_brief(self):
        tails = "CodeQL (run 9), failed tests: tests/test_login.py::test_redirect_loop, last 2 lines:\n> assert 1 == 2"
        with (
            mock.patch.object(pr_ready, "red_logs", return_value=(["tests/test_login.py::test_redirect_loop"], tails)),
            mock.patch.object(pr_ready, "gates_gate", side_effect=pr_base.BlockedError("gates red")),
            self.red_ci(),
            self.assertRaises(pr_checks.FindingsFoundError) as cm,
        ):
            self.step({"new": [alert()], "old": []})
        brief = str(cm.exception).split("brief: ")[1].split("\n")[0]
        with open(brief, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("## Failing CI", text)
        self.assertIn("test_redirect_loop", text)
        self.assertIn("CI red on b at sha: CodeQL", text)

    def test_red_ci_without_new_alert_stays_ci_red(self):
        with self.red_ci(), self.assertRaises(pr_checks.CiRedError) as cm:
            self.step({"new": [], "old": []})
        self.assertIn("CI red on b at sha: CodeQL", str(cm.exception))

    def test_red_ci_final_with_new_alert_is_blocked_with_alert_text(self):
        with self.red_ci(), self.assertRaises(pr_base.BlockedError) as cm:
            self.step({"new": [alert()], "old": []}, final=True)
        self.assertNotIsInstance(cm.exception, pr_checks.FindingsFoundError)
        self.assertIn("https://github.com/o/r/security/code-scanning/1", str(cm.exception))

    def test_still_running_checks_do_not_run_the_findings_gate(self):
        with (
            mock.patch.object(pr_ready, "pr_checks", side_effect=pr_base.BlockedError("checks still running")),
            mock.patch.object(pr_findings, "pr_alerts", side_effect=AssertionError("must not be called")),
            self.assertRaises(pr_base.BlockedError) as cm,
        ):
            pr_ops._pr_step("ready", self.tmp.name, self.tmp.name, CFG, "s", "b")
        self.assertNotIsInstance(cm.exception, pr_checks.CiRedError)

    def test_unreadable_check_runs_do_not_run_the_findings_gate(self):
        with (
            mock.patch.object(pr_ready, "pr_checks", side_effect=pr_checkruns.CiReadError("gh api failed")),
            mock.patch.object(pr_findings, "pr_alerts", side_effect=AssertionError("must not be called")),
            self.assertRaises(pr_checkruns.CiReadError),
        ):
            pr_ops._pr_step("ready", self.tmp.name, self.tmp.name, CFG, "s", "b")


class MarkReadyTest(unittest.TestCase):
    """_ready only marks the PR ready: the CI read is the ready flow's, so a red check run does not stop it here."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.enter(mock.patch.object(pr_base, "run", fake(RED_TABLE)))
        self.enter(mock.patch.object(pr_base, "view", side_effect=lambda _repo, _br, field: HEAD_VIEW[field]))

    def enter(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_mark_ready_does_not_read_the_checks(self):
        self.assertEqual(pr_ops._ready(self.tmp.name, CFG, "b"), "marked ready")


class ReadyStepRedCheckRunTest(unittest.TestCase):
    """The ready step with the real CI read: a red CodeQL check run with a new alert is FindingsFoundError, without one CiRedError."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        for name, value in (
            ("_no_push_note", ""),
            ("_pushed", None),
            ("_open_pr", "opened"),
            ("web_note", ""),
            ("skipped_notes", ""),
            ("append_body", None),
        ):
            self.enter(mock.patch.object(pr_ops, name, return_value=value))
        self.enter(mock.patch.object(pr_ready, "gates_gate", return_value="gates"))
        self.enter(mock.patch.object(pr_checks, "has_origin", return_value=True))
        self.enter(mock.patch.object(pr_checks, "has_origin", return_value=True))
        self.enter(mock.patch.object(pr_checks, "has_origin", return_value=True))
        self.enter(mock.patch.object(pr_checks, "has_origin", return_value=True))
        self.enter(mock.patch.object(pr_base, "run", fake(RED_TABLE)))
        self.enter(mock.patch.object(pr_base, "view", side_effect=lambda _repo, _br, field: HEAD_VIEW[field]))

    def enter(self, patcher):
        patcher.start()
        self.addCleanup(patcher.stop)

    def step(self, found, final=False):
        with mock.patch.object(pr_findings, "pr_alerts", return_value=found):
            return pr_ops._pr_step("ready", self.tmp.name, self.tmp.name, CFG, "s", "b", final, 1)

    def test_red_codeql_with_new_alert_is_found_with_the_brief(self):
        with self.assertRaises(pr_checks.FindingsFoundError) as cm:
            self.step({"new": [alert()], "old": []})
        self.assertIn("brief: ", str(cm.exception))

    def test_red_codeql_without_new_alert_stays_ci_red(self):
        with self.assertRaises(pr_checks.CiRedError) as cm:
            self.step({"new": [], "old": []})
        self.assertIn("CodeQL", str(cm.exception))


class RunVerdictTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_new_alert_maps_to_fail_with_the_brief(self):
        with mock.patch.object(pr_ops, "_pr_step", side_effect=pr_checks.FindingsFoundError("1 new finding(s); brief: /x/pr-findings-1.md")):
            verdict, text = pr_ops.run("ready", self.tmp.name, "s", "s")
        self.assertEqual(verdict, FAIL)
        self.assertIn("/x/pr-findings-1.md", text)

    def test_other_blocked_stays_blocked(self):
        with mock.patch.object(pr_ops, "_pr_step", side_effect=pr_base.BlockedError("CI red")):
            verdict, _ = pr_ops.run("ready", self.tmp.name, "s", "s")
        self.assertEqual(verdict, configuration.BLOCKED)

    def test_final_round_is_passed_to_the_step(self):
        with mock.patch.object(pr_ops, "_pr_step", return_value="ok") as step:
            pr_ops.run("ready", self.tmp.name, "s", "s", final=True, rnd=3)
        self.assertEqual(step.call_args.args[-2:], (True, 3))


if __name__ == "__main__":
    unittest.main()
