"""Job check by script: when the project sets job_check_cmd, the dev report's job worktree is checked before the report preflight. A red check
goes back to the dev as a free round (no review round, no reviewer dispatch); a green one goes on to the preflight and the review."""

import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import review_checks, steps_review
from pipeline.configuration import DONE, EMPTY_DIFF_WHY, FAIL, JOB_CHECK_WHY, PREREVIEW_FREE_ROUNDS, RELATED_TESTS_WHY, SCOPE_WHY, WORK_DIR
from pipeline.report_preflight import PREFLIGHT_WHY
from pipeline.util import work_path
from tests.support.task_gates import TASK, _SeqBase, dev, ev


class JobCheckDispatchTest(_SeqBase):
    def setUp(self):
        super().setUp()
        self.cfg(gates=[], job_check_cmd="make check", affected_test_cmd="scripts/dev.sh test {files}")
        patcher = mock.patch.object(steps_review, "job_info", return_value={"root": self.d, "base": "stage-base"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.brief = work_path(os.path.join(self.d, WORK_DIR, "s"), TASK["id"] + ".md", create=True)
        Path(self.brief).write_text("Title\nDone: C1 fix it\n", encoding="utf-8")
        self.rep = Path(self.d, "d1.md")
        self.rep.write_text("C1 done.\n", encoding="utf-8")

    def dev_done(self):
        return [dev("d1"), ev("report", id="d1", role="dev", verdict=DONE, file=str(self.rep))]

    def job_check(self, i):
        return ev("dispatch", id=i, agent="script", role="script", model=None, why=JOB_CHECK_WHY)

    def job_check_report(self, i, verdict):
        f = Path(self.d, f"{i}.md")
        f.write_text(f"VERDICT: {verdict}\nmsg\n", encoding="utf-8")
        return ev("report", id=i, role="script", verdict=verdict, file=str(f))

    def test_dev_done_dispatches_the_job_check_before_the_preflight(self):
        r = self.nxt(self.dev_done(), TASK)
        self.assertEqual((r["role"], r["why"]), ("script", JOB_CHECK_WHY))
        self.assertIn("pipeline/worktree_check.py", r["prompt"])
        self.assertIn(self.d, r["prompt"])

    def test_job_check_fail_sends_the_dev_back_free_with_no_reviewer(self):
        jc = self.nxt(self.dev_done(), TASK)
        self.assertEqual(jc["why"], JOB_CHECK_WHY)
        mine = [*self.dev_done(), self.job_check(jc["id"]), self.job_check_report(jc["id"], FAIL)]
        r = self.nxt(mine, TASK)
        self.assertEqual((r["action"], r["role"], r["free"]), ("dispatch", "dev", True))
        self.assertNotEqual(r["role"], "reviewer")

    def test_job_check_done_goes_on_to_the_preflight(self):
        jc = self.nxt(self.dev_done(), TASK)
        mine = [*self.dev_done(), self.job_check(jc["id"]), self.job_check_report(jc["id"], DONE)]
        for why in (EMPTY_DIFF_WHY, RELATED_TESTS_WHY):  # the review checks run before the preflight
            ec = self.nxt(mine, TASK)
            self.assertEqual(ec["why"], why)
            mine += [ev("dispatch", id=ec["id"], agent="script", role="script", model=None, why=why), self.job_check_report(ec["id"], DONE)]
        pf = self.nxt(mine, TASK)
        self.assertEqual(pf["why"], PREFLIGHT_WHY)
        mine += [
            ev("dispatch", id=pf["id"], agent="script", role="script", model=None, why=PREFLIGHT_WHY),
            self.job_check_report(pf["id"], DONE),
        ]
        self.assertEqual(self.nxt(mine, TASK)["why"], SCOPE_WHY)

    def test_job_check_fails_are_capped_then_the_check_is_skipped(self):
        mine = self.dev_done()
        for i in range(PREREVIEW_FREE_ROUNDS):
            mine += [
                self.job_check(f"jc{i}"),
                self.job_check_report(f"jc{i}", FAIL),
                dev(f"e{i}", free=True),
                ev("report", id=f"e{i}", role="dev", verdict=DONE, file=str(self.rep)),
            ]
        for why in (EMPTY_DIFF_WHY, RELATED_TESTS_WHY):  # the review checks run before the preflight
            ec = self.nxt(mine, TASK)
            self.assertEqual(ec["why"], why)
            mine += [ev("dispatch", id=ec["id"], agent="script", role="script", model=None, why=why), self.job_check_report(ec["id"], DONE)]
        self.assertEqual(self.nxt(mine, TASK)["why"], PREFLIGHT_WHY)

    def test_dev_done_logged_during_a_check_gets_one_more_check_not_a_loop(self):
        self.cfg(gates=[], job_check_cmd="make check", affected_test_cmd="scripts/dev.sh test {files}")
        first = [{**dev("d1"), "answers": ""}, self.dev_done()[1]]
        second = [{**dev("d2"), "answers": ""}, ev("report", id="d2", role="dev", verdict=DONE, file=str(self.rep))]
        mine = [*first, {**self.job_check("j1"), "answers": "d1"}, *second, self.job_check_report("j1", DONE)]
        seen = []
        for n in range(8):  # walk the task: every script step passes; each dispatch answers the last report, as orch.py records it
            step = self.nxt(mine, TASK)
            if step["role"] != "script":
                break
            seen.append(step["why"])
            answers = next(e["id"] for e in reversed(mine) if e["ev"] == "report")
            run = ev("dispatch", id=f"s{n}", agent="script", role="script", model=None, why=step["why"], answers=answers)
            mine += [run, self.job_check_report(f"s{n}", DONE)]
        self.assertEqual(step["role"], "reviewer", seen)
        self.assertEqual(len(seen), len(set(seen)), seen)  # each check once for the second DONE

    def test_zero_free_rounds_does_not_turn_the_script_checks_off(self):
        def walk(**settings):
            self.cfg(gates=[], job_check_cmd="make check", affected_test_cmd="scripts/dev.sh test {files}", tool_settings=settings)
            mine, seen = self.dev_done(), []
            for n in range(8):  # every script step passes
                step = self.nxt(mine, TASK)
                if step["role"] != "script":
                    break
                seen.append(step["why"])
                mine += [ev("dispatch", id=f"s{n}", agent="script", role="script", model=None, why=step["why"]), self.job_check_report(f"s{n}", DONE)]
            return seen

        self.assertEqual(walk()[:5], [JOB_CHECK_WHY, EMPTY_DIFF_WHY, RELATED_TESTS_WHY, PREFLIGHT_WHY, SCOPE_WHY])
        self.assertEqual(walk(prereview_free_rounds=0), walk())  # the local pre-review stays too

    def test_job_check_is_off_when_the_setting_is_not_set(self):
        self.cfg(gates=[])
        self.assertNotEqual(self.nxt(self.dev_done(), TASK)["why"], JOB_CHECK_WHY)


class ReviewChecksTestsUsageTest(unittest.TestCase):
    """`--check tests` without `--test-cmd` is a usage error: argparse exits 2 through p.error before any check runs."""

    def test_check_tests_without_test_cmd_exits_2_naming_test_cmd(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as cm:
            review_checks.main(["--check", "tests", "--worktree", "/nonexistent-wt", "--base", "stage-base"])
        self.assertEqual(cm.exception.code, 2)
        self.assertIn("--test-cmd", err.getvalue())


if __name__ == "__main__":
    unittest.main()
