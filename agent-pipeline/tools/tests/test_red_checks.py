"""A fix plan for red checks is asked for those checks and nothing else, and findings that open no fix round go to the backlog.

The report texts are the first lines of the real pr-ready reports of the batch of 2027-01-01, whose second CI fix plan planned its four merged entries again."""

import argparse
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ops_steps
from pipeline import audit_fix_plan, plan_start_gate, pr_mode, pr_ready, red_checks
from pipeline.backlog_file import BacklogStore
from pipeline.configuration import PROJECT_DEFAULTS
from pipeline.entry_leftovers import filed_clause
from tests.support.entry_stage import L7, L8, audit_report
from tests.support.gitrepo import git

TEST_NAME = "test_values_match_fixture (test_configuration_values.ConfigurationValuesTest.test_values_match_fixture)"
CI_RED = f"CI red on stage/f at 69b697b5: Unit tests (2), ci; failed tests: {TEST_NAME}, tests/test_b.py::test_x\nci (run 9), last 1 lines:\n> boom\n"


class RedChecksCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enterContext(mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1", "ORCH_NO_INDEX": "1"}))
        self.root = tmp.name
        self.stage = Path(self.root, ".work", "f")
        (self.stage / "feedback").mkdir(parents=True)
        (self.stage / "reports").mkdir()
        (self.stage / "feedback" / "entries.md").write_text(f"{L7}\n{L8}\n", encoding="utf-8")
        Path(self.root, "pipeline.json").write_text("{}", encoding="utf-8")

    def report(self, text, name="report-a186.md"):
        path = Path(self.root, ".work/f/reports", name)
        path.write_text(text, encoding="utf-8")
        return os.path.relpath(path, self.root)

    def rows(self, text):
        return red_checks.check_rows([("pr-ready-2", os.path.join(self.root, self.report(text)))])


class CheckRowsTest(RedChecksCase):
    def test_each_red_check_and_failed_test_of_a_ci_report_is_a_finding(self):
        rows = self.rows(f"VERDICT: FAIL\nBlocked: {CI_RED}")
        self.assertEqual(
            [row["text"] for row in rows],
            ["red CI checks: Unit tests (2), ci", f"failed test on CI: {TEST_NAME}", "failed test on CI: tests/test_b.py::test_x"],
        )
        self.assertEqual({(row["audit"], row["severity"]) for row in rows}, {("pr-ready", "wrong")})
        self.assertEqual(len({row["id"] for row in rows}), 3)

    def test_a_report_that_names_no_check_is_one_finding_as_a_whole(self):
        (row,) = self.rows("VERDICT: FAIL\nthe page is blank\n")
        self.assertEqual(row["id"], "ALL")

    def test_the_red_gates_and_test_lines_of_the_final_test_are_findings(self):
        rows = self.rows("VERDICT: FAIL\ngate unit: FAILED (31s) make test\nFAIL (2s) pytest tests/test_a.py\n")
        self.assertEqual([row["text"] for row in rows], ["red gate unit: make test", "red test command: pytest tests/test_a.py"])


class CiFixPlanTest(RedChecksCase):
    def plan(self, evs=()):
        a = argparse.Namespace(dir=self.root, stage="f", orch_events=list(evs))
        failed = [("pr-ready-2", self.report(f"VERDICT: FAIL\n{CI_RED}"))]
        return audit_fix_plan.check_fix_step(a, dict(PROJECT_DEFAULTS), "fix-plan-pr-2", failed, "the PR has new GitHub findings or red CI.", "why")

    def test_the_brief_asks_for_the_red_checks_and_names_the_entries_as_done(self):
        step = self.plan()
        self.assertEqual(len(step["findings_asked"]), 3)
        for needle in (TEST_NAME, "Plan these findings and nothing else", "The backlog entries L7, L8 are built, reviewed and merged"):
            self.assertIn(needle, step["prompt"])
        for absent in ("Plan every entry", "a cut run loses its rows", "replan that entry"):
            self.assertNotIn(absent, step["prompt"])

    def test_the_brief_lists_the_commits_since_the_last_green_run(self):
        git(self.root, "init", "-q", "-b", "master")
        heads = []
        for subject in ("the green work", "sweep the notes"):
            git(self.root, "commit", "-q", "--allow-empty", "-m", subject)
            heads.append(git(self.root, "rev-parse", "HEAD").strip())
        evs = [
            {"ev": "dispatch", "id": "a77", "task": "final-test", "head": heads[0]},
            {"ev": "report", "id": "a77", "task": "final-test", "verdict": "DONE"},
        ]
        with mock.patch.object(audit_fix_plan, "stage_work_branch", return_value="master"):
            prompt = self.plan(evs)["prompt"]
        self.assertIn(f"The last green run was on {heads[0][:12]}", prompt)
        self.assertIn("sweep the notes", prompt)
        self.assertNotIn("the green work", prompt)

    def problems(self, *tasks):
        """The start check of fix-plan-pr-2 with TASKS, (title, header line) pairs, as its plan."""
        rows = ["- task-1 L7: keep the rows - review: task", "- task-2 L8: count - review: task"]
        for n, (title, head) in enumerate(tasks, 11):
            rows.append(f"- task-{n} {title} - review: task")
            (self.stage / f"task-{n}.md").write_text(f"# task-{n}: {title}\n{head}\nTest: x\nDone: y\n", encoding="utf-8")
        (self.stage / "TASKS.md").write_text("# f\n\n## Tasks\n" + "\n".join(rows) + "\n", encoding="utf-8")
        asked = {
            "ev": "dispatch",
            "id": "a187",
            "task": "fix-plan-pr-2",
            "known": ["task-1", "task-2"],
            "findings_only": True,
            "findings_asked": self.rows(CI_RED),
        }
        return plan_start_gate.fix_round_problems(str(self.stage), [asked], "fix-plan-pr-2")

    def test_a_plan_that_plans_the_merged_entries_again_is_refused(self):
        """fix-plan-pr-2 of the batch: copies of the merged tasks with their `Entry:` headers and no answer to the red test, 1.66 USD."""
        probs = self.problems(("keep the rows", "Entry: L7"), ("L8: count", ""))
        scope = [p for p in probs if p.startswith("fix-scope:")]
        self.assertEqual(len(scope), 2)
        self.assertIn("task-11 plans a merged and done entry again (its `Entry:` header names L7)", scope[0])
        self.assertIn("task-12 plans a merged and done entry again (its title names L8)", scope[1])
        self.assertEqual(sum(p.startswith("fix-extra:") for p in probs), 2)
        self.assertEqual(sum(p.startswith("fix-cover:") for p in probs), 3)

    def test_a_plan_that_answers_the_red_checks_passes(self):
        ids = ", ".join(f"pr-ready-2/{row['id']}" for row in self.rows(CI_RED))
        self.assertEqual(self.problems(("write the fixture line", f"Answers: {ids}")), [])
        self.assertEqual(self.problems(("fix the test that L7 broke", f"Answers: {ids}")), [])
        (left,) = self.problems(("fix the test that L7 broke", f"Answers: {ids}\nEntry: L7"))
        self.assertIn("(its `Entry:` header names L7)", left)


class CiReadTest(RedChecksCase):
    """The one read of CI before an audit fix plan: a red check goes into that round. The batch read it 19 minutes later, in a round of its own."""

    def phase(self, text=None, active=True, cfg=None):
        """-> (the steps the phase yields, its (rows, reports)) with TEXT as the report of the read."""
        a = argparse.Namespace(dir=self.root, stage="f")
        evs = [{"ev": "dispatch", "id": "a80", "task": "ci-read-1"}]
        if text is not None:
            evs.append({"ev": "report", "id": "a80", "task": "ci-read-1", "verdict": "DONE", "file": self.report(text, "report-a80.md")})
        steps = []
        with mock.patch.object(pr_mode, "pr_active", return_value=active):
            gen = red_checks.ci_read_phase(a, {**PROJECT_DEFAULTS, **(cfg or {})}, evs, 1)
            while True:
                try:
                    steps.extend(next(gen))
                except StopIteration as end:
                    return steps, end.value

    def test_a_red_ci_is_a_finding_of_the_audit_fix_round(self):
        (step,), (rows, reports) = self.phase(f"VERDICT: DONE\n{CI_RED}")
        self.assertEqual((step["id"], step["ok"]), ("ci-read-1", {"DONE"}))
        self.assertIn(f"failed test on CI: {TEST_NAME}", [row["text"] for row in rows])
        self.assertEqual(reports, [".work/f/reports/report-a80.md"])

    def test_ci_that_is_not_red_adds_nothing(self):
        self.assertEqual(self.phase("VERDICT: DONE\nno red CI known on stage/f at 69b\n")[1], ([], []))
        self.assertEqual(self.phase()[1], ([], []))

    def test_a_stage_without_a_pr_has_no_read(self):
        self.assertEqual(self.phase(active=False), ([], ([], [])))

    def test_a_project_that_reads_no_ci_has_no_read(self):
        with mock.patch.object(red_checks, "ci_off", side_effect=lambda cfg: cfg.get("no_ci", False)):
            self.assertEqual(self.phase(f"VERDICT: DONE\n{CI_RED}", cfg={"no_ci": True}), ([], ([], [])))
            self.assertEqual(len(self.phase()[0]), 1)

    def test_the_read_never_stops_the_stage(self):
        red = mock.Mock(returncode=1, stdout="ci", stderr="", args=["gh", "sha1"])
        for checks, want in (
            (red, "CI red on b at sha1: Unit"),
            (mock.Mock(returncode=0), "no red CI known on b"),
            (pr_ready.BlockedError("no gh"), "not read: no gh"),
        ):
            with (
                self.subTest(want),
                mock.patch.object(pr_ready.pr_base, "view", return_value="sha1"),
                mock.patch.object(pr_ready, "pr_checks", side_effect=checks if isinstance(checks, Exception) else [checks]),
                mock.patch.object(pr_ready, "failing", return_value=["Unit"]),
                mock.patch.object(pr_ready, "red_logs", return_value=([], "")),
            ):
                self.assertIn(want, pr_ready.ci_read(self.root, {}, "b"))


class FileFindingsTest(RedChecksCase):
    def setUp(self):
        super().setUp()
        self.store = BacklogStore(Path(self.root, ".notes", "backlog.md"), "demo", None)
        (self.stage / "audits").mkdir()

    def file(self, *found):
        (self.stage / "audits" / "audit-arch-2.md").write_text(audit_report("FIXES", *found), encoding="utf-8")
        rows = [{"id": i, "audit": "audit-arch", "severity": severity, "place": "a.py:3", "text": text[:300]} for i, severity, text in found]
        event = {"ev": "report", "task": "audit-arch-2", "verdict": "FIXES", "file": "x.md", "open_findings": rows}
        (self.stage / "orch.jsonl").write_text(json.dumps(event) + "\n", encoding="utf-8")
        return ops_steps.file_findings(argparse.Namespace(dir=self.root, stage="f", ids="audit-arch-2"), self.store)

    def test_the_open_findings_become_entries_and_the_next_audit_is_told(self):
        ok, lines = self.file(("A2", "risky", "two helpers do the same"))
        self.assertTrue(ok)
        self.assertEqual(lines[0], "audit-arch-2: 1 of 1 findings filed to the backlog")
        (entry,) = self.store.entries()
        self.assertIn("two helpers do the same", entry.problem)
        self.assertEqual(entry.src, (".work/f/audits/audit-arch-2.md",))
        self.assertIn(f"{entry.id}: {entry.problem}", filed_clause(self.store, "f"))
        self.assertEqual(filed_clause(self.store, "other"), "")

    def test_a_second_run_adds_no_second_entry(self):
        for _ in range(2):
            self.assertTrue(self.file(("A2", "risky", "two helpers do the same"))[0])
        self.assertEqual(len(self.store.entries()), 1)

    def test_an_entry_holds_the_id_the_step_and_the_whole_text(self):
        text = "the save helper drops a row " + "when the run is cut " * 20 + "at the very end"
        self.file(("A2", "risky", text))
        (entry,) = self.store.entries()
        self.assertEqual(entry.detail, f"audit-arch/A2 of audit-arch-2, risky: a.py:3: {text}")
        self.assertTrue(entry.problem.startswith("a.py:3: the save helper drops a row"))
        self.assertLessEqual(len(entry.problem), 200)
        self.assertIn("a.py:3: the save helper drops a row", entry.done)

    def test_a_finding_an_open_entry_states_is_counted_there(self):
        old = self.store.add("bug", "a.py:3: two helpers do the same", "one helper is left", ("docs/a.md",), "seen by hand")
        self.file(("A2", "risky", "two helpers do the same"))
        (entry,) = self.store.entries()
        self.assertEqual((entry.id, entry.detail, entry.src), (old.id, "seen by hand", ("docs/a.md", ".work/f/audits/audit-arch-2.md")))

    def test_a_backlog_that_takes_nothing_does_not_stop_the_stage(self):
        with mock.patch.object(self.store, "add", side_effect=OSError("disk full")), self.assertLogs("pipeline.entry_leftovers", "WARNING"):
            ok, lines = self.file(("A2", "risky", "two helpers do the same"))
        self.assertTrue(ok)
        self.assertEqual(lines[0], "audit-arch-2: 0 of 1 findings filed to the backlog")
        self.assertIn("NOT FILED, it stays in .work/f/audits/audit-arch-2.md: a.py:3: two helpers do the same (disk full)", lines)


if __name__ == "__main__":
    unittest.main()
