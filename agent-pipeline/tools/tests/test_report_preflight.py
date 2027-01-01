"""Report preflight: the dev report is checked against the task's Done line by script before the local pre-review and the paid reviewer. A FAIL
goes back to the dev as a free round (no review round, no reviewer dispatch)."""

import contextlib
import io
import json
import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import report_preflight
from pipeline.configuration import DONE, FAIL, REVIEW_CHECK_FREE_ROUNDS, SCOPE_WHY, WORK_DIR
from pipeline.steps_history import _failed_rounds
from pipeline.util import work_path
from tests.support.task_gates import _SeqBase, dev, ev

PREFLIGHT_WHY = report_preflight.PREFLIGHT_WHY
PREREVIEW_WHY = "local pre-review (lp review); FAIL goes back to the dev"
DONE_LINE = "Done: C1 vulture and lizard output in the report; C4: mutation: skip the mutation rule, its test fails."


class PreflightRulesTest(unittest.TestCase):
    def test_tool_named_in_done_needs_its_output_in_the_report(self):
        msgs = report_preflight.check("Done: vulture clean", "all good")
        self.assertEqual(len(msgs), 1)
        self.assertIn("vulture", msgs[0])

    def test_tool_named_in_done_with_its_output_is_fine(self):
        self.assertEqual(report_preflight.check("Done: vulture clean", "vulture: 0 findings"), [])

    def test_mutation_asked_by_done_needs_a_named_mutation(self):
        msgs = report_preflight.check("Done: C4: mutation: skip the rule", "tests pass")
        self.assertEqual(len(msgs), 1)
        self.assertIn("mutation", msgs[0])
        self.assertIn("`mutation: <what was changed>`", msgs[0])

    def test_mutation_named_in_report_is_fine(self):
        self.assertEqual(report_preflight.check("Done: C4: mutation: skip the rule", "mutation: skipped the rule, test red"), [])

    def test_a_mutation_asked_on_a_later_criterion_line_counts(self):
        done = report_preflight.done_line("Goal: g\nDone: C1: the rule holds\nC2: mutation: skip the rule\nturns <= 9\n")
        self.assertEqual(len(report_preflight.check(done, "tests pass")), 1)

    def test_mutation_named_in_an_earlier_dev_report_is_fine(self):
        self.assertEqual(
            report_preflight.check("Done: C4: mutation: skip the rule", "tests pass", (), "report-a3.md", ["mutation: skipped the rule, test red"]), []
        )

    def test_mutation_named_in_no_dev_report_still_asks(self):
        msgs = report_preflight.check("Done: C4: mutation: skip the rule", "tests pass", (), "report-a3.md", ["tests pass too"])
        self.assertEqual(len(msgs), 1)
        self.assertIn("mutation", msgs[0])

    def test_unfilled_mutation_placeholder_does_not_count_as_named(self):
        msgs = report_preflight.check("Done: C4: mutation: skip the rule", "mutation: <what was changed, or none>")
        self.assertEqual(len(msgs), 1)
        self.assertIn("`mutation: <what was changed>`", msgs[0])

    def test_unfilled_mutation_placeholder_fails_on_a_changed_test(self):
        msgs = report_preflight.check("Done: C1 fix it", "mutation: <what was changed, or none>", ["x/test_a.py"])
        self.assertEqual(len(msgs), 1)
        self.assertIn("x/test_a.py", msgs[0])

    def test_filled_mutation_line_with_none_passes(self):
        self.assertEqual(report_preflight.check("Done: C1 fix it", "mutation: none", ["x/test_a.py"]), [])

    def test_verify_report_without_a_mutation_line_asks_no_mutation(self):
        verify = "VERDICT: DONE\nretry --verify: Test lines green; 2 gate command(s) green.\n"
        self.assertEqual(report_preflight.check("Done: C4: mutation: skip the rule", verify, (), "report-retry-1.md"), [])

    def test_blocked_report_with_a_verify_file_name_still_asks_mutation(self):
        blocked = "VERDICT: BLOCKED\nretry --verify: Test lines green; 2 gate command(s) green.\n"
        msgs = report_preflight.check("Done: C4: mutation: skip the rule", blocked, (), "report-retry-2.md")
        self.assertEqual(len(msgs), 1)
        self.assertIn("mutation", msgs[0])

    def test_dev_report_quoting_the_verify_label_still_asks_mutation(self):
        dev = "VERDICT: DONE\nretry --verify: Test lines green; 2 gate command(s) green.\n"
        msgs = report_preflight.check("Done: C4: mutation: skip the rule", dev, (), "report-a3.md")
        self.assertEqual(len(msgs), 1)
        self.assertIn("mutation", msgs[0])

    def test_no_mutation_asked_and_no_test_changed_means_no_check(self):
        self.assertEqual(report_preflight.check("Done: C1 fix it", "mutation: <what was changed, or none>", []), [])

    def test_changed_test_without_a_named_mutation_is_named(self):
        msgs = report_preflight.check("Done: C1 fix it", "tests pass", ["x/test_a.py"])
        self.assertEqual(len(msgs), 1)
        self.assertIn("x/test_a.py", msgs[0])

    def test_changed_test_with_a_named_mutation_is_fine(self):
        self.assertEqual(report_preflight.check("Done: C1 fix it", "mutation: skipped the rule, test red", ["x/test_a.py"]), [])

    def test_the_project_settings_say_which_changed_file_is_a_test(self):
        diff = "".join(f"diff --git a/{p} b/{p}\n+x\n" for p in ("tests/test_a.py", "src/steps.py", "web/a.test.ts", "pkg/a_test.go", "tests/conftest.py"))
        tests = ["tests/test_a.py", "web/a.test.ts", "pkg/a_test.go"]
        cases = (({"*.py": "t {files}", "web/*": "t {files}"}, tests[:2]), ({"pkg/*": "t {files}"}, tests[2:]), ("t {files}", tests), (None, tests))
        for value, want in cases:
            with self.subTest(value=value), tempfile.TemporaryDirectory() as d, mock.patch.object(report_preflight, "task_diff", return_value=diff):
                Path(d, "pipeline.local.json").write_text(json.dumps({"affected_test_cmd": value} if value else {}), encoding="utf-8")
                self.assertEqual(report_preflight.changed_tests(SimpleNamespace(dir=d, stage="s"), "t1"), want)

    def test_diff_paths_reads_each_changed_file(self):
        diff = "diff --git a/x/test_a.py b/x/test_a.py\n+one\ndiff --git a/y/steps.py b/y/steps.py\n"
        self.assertEqual(report_preflight.diff_paths(diff), ["x/test_a.py", "y/steps.py"])

    def test_diff_paths_skips_deleted_files(self):
        diff = "diff --git a/x/test_old.py b/x/test_old.py\ndeleted file mode 100644\n-gone\ndiff --git a/x/test_new.py b/x/test_new.py\n+one\n"
        self.assertEqual(report_preflight.diff_paths(diff), ["x/test_new.py"])

    def test_candidate_list_asked_by_done_needs_the_list_in_the_report(self):
        msgs = report_preflight.check("Done: a candidate list of three", "three items")
        self.assertEqual(len(msgs), 1)
        self.assertIn("candidate", msgs[0])

    def test_no_candidate_asked_means_no_candidate_message(self):
        self.assertEqual(report_preflight.check("Done: a plain fix", "three items"), [])

    def test_bare_file_name_cite_in_report_is_not_checked(self):
        self.assertEqual(report_preflight.check("Done: fix it", "see steps.py:274 for the cite"), [])

    def test_full_path_cite_in_report_is_fine(self):
        self.assertEqual(report_preflight.check("Done: fix it", "see agent-pipeline/tools/pipeline/steps.py:274"), [])

    def test_done_line_is_read_from_the_brief(self):
        self.assertEqual(report_preflight.done_line("Title\nDone: one\nTest: x\nDone: two\n"), "one\ntwo")
        self.assertEqual(report_preflight.done_line("no done here"), "")

    def test_mutation_asked_on_a_later_numbered_done_line_is_checked(self):
        brief = (
            "# task-11: numbered Done block\n"
            "Predicted paths: agent-pipeline/tools/pipeline/report_preflight.py\n"
            "Test: cs-qrun -- scripts/dev.sh ptest\n"
            "Done: C1 done_line returns every Done line of the brief.\n"
            "Done: C2 a report with a mutation line gives no message (decoy).\n"
            "Done: C3 steps.py dispatches the preflight before review: no change there.\n"
            "Done: C4 mutation: make done_line return only the first Done line; the multi-line test goes red.\n"
        )
        done = report_preflight.done_line(brief)
        msgs = report_preflight.check(done, "C1 C2 C3 done, tests pass")
        self.assertEqual(len(msgs), 1)
        self.assertIn("mutation", msgs[0])
        self.assertEqual(report_preflight.check(done, "mutation: done_line first line only, test red"), [])


class PreflightStepTest(_SeqBase):
    def setUp(self):
        super().setUp()
        self.cfg(gates=[])
        self.brief = work_path(os.path.join(self.d, WORK_DIR, "s"), "task-1.md", create=True)
        Path(self.brief).write_text(f"Title\n{DONE_LINE}\n", encoding="utf-8")
        self.rep = Path(self.d, "d1.md")
        self.rep.write_text("C1 done, lizard clean, vulture clean.\n", encoding="utf-8")

    def dev_done(self):
        return [dev("d1"), ev("report", id="d1", role="dev", verdict=DONE, file=str(self.rep))]

    def preflight(self, i):
        return ev("dispatch", id=i, agent="script", role="script", model=None, why=PREFLIGHT_WHY)

    def preflight_report(self, i, verdict):
        f = Path(self.d, f"{i}.md")
        f.write_text(f"VERDICT: {verdict}\nmsg\n", encoding="utf-8")
        return ev("report", id=i, role="script", verdict=verdict, file=str(f))

    def test_dev_done_with_a_done_line_dispatches_the_preflight_before_the_pre_review(self):
        r = self.nxt(self.dev_done())
        self.assertEqual((r["role"], r["why"]), ("script", PREFLIGHT_WHY))
        self.assertIn("pipeline/report_preflight.py", r["prompt"])
        self.assertIn(str(self.rep), r["prompt"])

    def test_earlier_dev_report_of_the_task_is_passed_to_the_preflight(self):
        earlier = Path(self.d, "d0.md")
        earlier.write_text("mutation: skipped the rule, test red\n", encoding="utf-8")
        mine = [
            dev("d0"),
            ev("report", id="d0", role="dev", verdict=DONE, file=str(earlier)),
            self.preflight("p0"),
            self.preflight_report("p0", DONE),
            dev("d1"),
            ev("report", id="d1", role="dev", verdict=DONE, file=str(self.rep)),
        ]
        r = self.nxt(mine)
        self.assertEqual(r["why"], PREFLIGHT_WHY)
        self.assertIn(f"--earlier {shlex.quote(str(earlier))}", r["prompt"])
        self.assertNotIn("p0.md", r["prompt"])

    def test_preflight_fail_sends_the_dev_back_free_with_no_reviewer(self):
        mine = [*self.dev_done(), self.preflight("p1"), self.preflight_report("p1", FAIL)]
        r = self.nxt(mine)
        self.assertEqual((r["action"], r["role"], r["free"]), ("dispatch", "dev", True))
        self.assertNotEqual(r["role"], "reviewer")
        self.assertEqual(_failed_rounds(mine), 0)

    def test_changed_test_in_the_diff_is_passed_to_the_preflight(self):
        diff = "diff --git a/agent-pipeline/tools/tests/test_a.py b/agent-pipeline/tools/tests/test_a.py\n+x\n"
        with mock.patch.object(report_preflight, "task_diff", return_value=diff):
            r = self.nxt(self.dev_done())
        self.assertIn("--changed agent-pipeline/tools/tests/test_a.py", r["prompt"])

    def scope(self):
        """The scope-list dispatch and its DONE report, as the driver logs them after the preflight."""
        return [
            ev("dispatch", id="sc", agent="script", role="script", model=None, why=SCOPE_WHY),
            ev("report", id="sc", role="script", verdict=DONE, file=str(self.rep)),
        ]

    def test_preflight_done_goes_on_to_the_scope_list_then_the_review(self):
        mine = [*self.dev_done(), self.preflight("p1"), self.preflight_report("p1", DONE)]
        self.assertEqual(self.nxt(mine)["why"], SCOPE_WHY)
        self.assertEqual(self.nxt([*mine, *self.scope()])["role"], "reviewer")

    def test_no_done_line_in_the_brief_means_no_preflight(self):
        Path(self.brief).write_text("Title only\n", encoding="utf-8")
        self.assertEqual(self.nxt(self.dev_done())["why"], SCOPE_WHY)

    def test_preflight_fails_are_capped_then_the_preflight_is_skipped(self):
        mine = self.dev_done()
        for i in range(REVIEW_CHECK_FREE_ROUNDS):
            mine += [
                self.preflight(f"p{i}"),
                self.preflight_report(f"p{i}", FAIL),
                dev(f"e{i}", free=True),
                ev("report", id=f"e{i}", role="dev", verdict=DONE, file=str(self.rep)),
            ]
        self.assertEqual(self.nxt(mine)["why"], SCOPE_WHY)
        self.assertEqual(self.nxt([*mine, *self.scope()])["role"], "reviewer")


class BareCiteNotCheckedTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.wt = tmp.name
        self.brief = os.path.join(self.wt, "brief.md")
        self.report = os.path.join(self.wt, "report.md")
        Path(self.brief).write_text("Title\n" + DONE_LINE + "\n", encoding="utf-8")

    def _preflight(self, text):
        Path(self.report).write_text(text, encoding="utf-8")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            report_preflight.main(["--brief", self.brief, "--report", self.report])
        return out.getvalue()

    def test_bare_cite_passes_the_preflight(self):
        self.assertIn(DONE, self._preflight("see steps.py:274 for the cite\nvulture: 0 findings\nlizard: 0 findings\nmutation: skipped the rule, test red\n"))

    def test_bare_cite_of_a_missing_file_passes_the_preflight(self):
        self.assertIn(DONE, self._preflight("see nowhere.py:12 for the cite\nvulture: 0 findings\nlizard: 0 findings\nmutation: skipped the rule, test red\n"))
