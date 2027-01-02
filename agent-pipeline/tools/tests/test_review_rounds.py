"""The rounds of a task's review through the real dispatch, `cs-report write` and the driver's report step, on a throwaway git repo."""

import contextlib
import io
import json
import os
import subprocess
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cs_report
from pipeline import claude, cli_orch, review_rounds, steps_dispatch, steps_review, worktree
from pipeline.configuration import AGENTS_DIR, ARCHITECT, DONE, ENV_AGENT_KIND, ENV_REPORT_FILE, ENV_REPORT_STEP, EXTRA_ROUND_WHY, REVIEWER, report_input_path
from pipeline.configuration.event_causes import EVENT_ASKED_KEY, EVENT_LATE_KEY, EVENT_SINCE_KEY
from pipeline.configuration.step_texts import UNANSWERED_REASON
from pipeline.util import read_jsonl
from tests.support.gitrepo import fresh_repo, git
from tests.support.tmpdirs import tracked_mkdtemp

TASK = {"id": "task-1"}
OLD_FILE = "".join(f"line {n}\n" for n in range(1, 41))


def finding(name, line=5, file="src/a.txt", severity="wrong"):
    return {"id": name, "severity": severity, "file": file, "line": line, "text": f"{name} is broken"}


def answer(name, word):
    return {"id": name, "answer": word, "reason": "read the code"}


class ReviewRounds(unittest.TestCase):
    def setUp(self):
        self.root = Path(tracked_mkdtemp()).resolve()
        self.repo = str(self.root / "main")
        fresh_repo(self.repo, "dev")
        self._commit(self.repo, "README", "x\n")
        self.stage = self.root / ".work" / "s"
        (self.stage / "reports").mkdir(parents=True)
        (self.root / "pipeline.local.json").write_text('{"repo": "main", "branch_work": "dev", "worktrees": true, "testrun": false}', encoding="utf-8")
        (self.stage / "TASKS.md").write_text("# s\n\n## Tasks\n- task-1 one - review: task\n", encoding="utf-8")
        (self.stage / "task-1.md").write_text("# task-1: one\nPredicted paths: src/a.txt\nDone: a works\n", encoding="utf-8")
        self.job = worktree.create(str(self.root), "s", "task-1")["root"]
        self._commit(self.job, "src/a.txt", OLD_FILE)
        self.log = self.stage / "orch.jsonl"
        self.log.touch()
        self.count = 0

    def _commit(self, repo, name, text):
        path = Path(repo, name)
        path.parent.mkdir(exist_ok=True)
        path.write_text(text, encoding="utf-8")
        git(repo, "add", name)
        git(repo, "commit", "-qm", name)
        return git(repo, "rev-parse", "HEAD")

    def _fix(self, line=20):
        """-> the commit of a rework that changes LINE of the job's file."""
        return self._commit(self.job, "src/a.txt", OLD_FILE.replace(f"line {line}\n", "fixed\n"))

    def _args(self, **more):
        return types.SimpleNamespace(dir=str(self.root), stage="s", orch_events=read_jsonl(str(self.log)), **more)

    def review(self):
        """-> the next review of the task, logged as the driver logs it."""
        self.count += 1
        a = self._args()
        d = steps_dispatch.disp_reviewer(a, TASK, f"a{self.count}", a.orch_events)
        cli_orch._record_dispatch(a, str(self.log), a.orch_events, d)
        return d

    def write(self, d, verdict, *findings, text="src/a.txt:5 is broken", **fields):
        """-> the error text of `cs-report write` in the session of dispatch D; a written report goes through the driver's report step."""
        report = self.stage / "reports" / f"report-{d['id']}.md"
        given = json.dumps({"verdict": verdict, "findings": list(findings), **fields})
        Path(report_input_path(str(report))).write_text(f"{given}\n{text}\n", encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = cs_report.main(["write"], {ENV_AGENT_KIND: REVIEWER, ENV_REPORT_FILE: str(report), ENV_REPORT_STEP: "task-1"}, self.root)
        if code == 0:
            self.record(d)
        return err.getvalue()

    def record(self, d, text=None):
        """The driver's report step of dispatch D; TEXT: the reply of a session that wrote no report file."""
        with contextlib.redirect_stdout(io.StringIO()):
            cli_orch.cmd_report(self._args(id=d["id"], text=text, replace=False, override=None))

    def event(self, kind):
        return next(e for e in reversed(read_jsonl(str(self.log))) if e["ev"] == kind)

    def add_event(self, **event):
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"task": "task-1", **event}) + "\n")

    def test_the_first_review_reads_the_whole_diff_and_owes_no_answer(self):
        d = self.review()
        self.assertIn("line 40", d["prompt"])
        self.assertNotIn("later review round", d["prompt"])
        self.assertEqual({EVENT_ASKED_KEY, EVENT_SINCE_KEY} & set(self.event("dispatch")), set())
        self.assertEqual(self.write(d, "FAIL", finding("F1")), "")
        self.assertNotIn(EVENT_LATE_KEY, self.event("report"))

    def test_a_blocking_finding_needs_an_id_of_its_own(self):
        d = self.review()
        bare = finding("F1")
        del bare["id"]
        self.assertIn('needs an "id"', self.write(d, "FAIL", bare))
        self.assertIn("F1", self.write(d, "FAIL", finding("F1"), finding("F1", line=9)))
        self.assertEqual(self.write(d, "PASS", {**bare, "severity": "nit"}), "")

    def test_a_later_round_gets_the_findings_and_only_the_change_since(self):
        first = git(self.job, "rev-parse", "HEAD")
        self.write(self.review(), "FAIL", finding("F1"), finding("F2", line=20, severity="risky"))
        fixed = self._fix()
        d = self.review()
        self.assertIn("- `F1` (wrong, src/a.txt:5): F1 is broken\n- `F2` (risky, src/a.txt:20)", d["prompt"])
        self.assertIn(f"diff -p {first} {fixed}`", d["prompt"])
        self.assertIn("+fixed", d["prompt"])
        self.assertNotIn("line 40", d["prompt"])
        logged = self.event("dispatch")
        self.assertEqual([row["id"] for row in logged[EVENT_ASKED_KEY]], ["F1", "F2"])
        self.assertEqual(logged[EVENT_SINCE_KEY], f"={first}")

    def test_every_earlier_finding_is_answered_and_an_open_one_blocks_again(self):
        self.write(self.review(), "FAIL", finding("F1"), finding("F2", line=20))
        self._fix()
        d = self.review()
        fixed = answer("F2", "fixed")
        self.assertIn('"earlier" answers no F1', self.write(d, "PASS", earlier=[fixed]))
        self.assertIn("F1 is still open", self.write(d, "PASS", earlier=[answer("F1", "open"), fixed]))
        self.assertIn("a new finding gets a new id", self.write(d, "FAIL", finding("F2"), earlier=[answer("F1", "wrong finding"), fixed]))
        self.assertEqual(self.write(d, "FAIL", finding("F1"), earlier=[answer("F1", "open"), fixed]), "")
        self.assertEqual(self.event("report")[EVENT_LATE_KEY], 0)  # an open finding is no late one
        self._fix(line=5)
        self.assertEqual([row["id"] for row in self.review()[EVENT_ASKED_KEY]], ["F1"])

    def test_new_findings_in_unchanged_code_are_counted_as_late(self):
        self.write(self.review(), "FAIL", finding("F1", line=20))
        self._fix(line=20)
        found = [finding("F2", line=21), finding("F3", line=35), finding("F4", file="src/other.txt"), finding("F5", file=f"{self.job}/src/a.txt", line=1)]
        self.assertEqual(self.write(self.review(), "FAIL", *found, earlier=[answer("F1", "fixed")]), "")
        self.assertEqual(self.event("report")[EVENT_LATE_KEY], 3)
        self._fix(line=35)
        self.write(self.review(), "PASS", earlier=[answer(name, "fixed") for name in ("F2", "F3", "F4", "F5")])
        self.assertEqual(self.event("report")[EVENT_LATE_KEY], 0)

    def test_a_branch_that_took_in_other_work_is_read_in_full(self):
        for name, move in (("rebase", ("rebase", "-q", "dev")), ("merge", ("merge", "-q", "--no-edit", "dev"))):
            with self.subTest(name):
                self.write(self.review(), "FAIL", finding("F1"))
                self._commit(self.repo, f"other-{name}", "x\n")
                git(self.job, *move)
                d = self.review()
                self.assertIn("- `F1`", d["prompt"])
                self.assertIn("line 40", d["prompt"])
                self.assertNotIn(EVENT_SINCE_KEY, self.event("dispatch"))
                self.write(d, "PASS", earlier=[answer("F1", "fixed")])

    def test_the_rerun_after_an_escalate_answers_its_findings_on_the_same_commit(self):
        self.write(self.review(), "ESCALATE", finding("F1"), escalate_reason="src/a.txt:5 unsure")
        d = steps_dispatch.dispatch_task(self._args(), TASK, "a9", REVIEWER)  # the E1 rerun logs no head
        self.assertEqual([row["id"] for row in d[EVENT_ASKED_KEY]], ["F1"])
        self.assertIn("review the whole diff too", d["prompt"])
        cli_orch._record_dispatch(self._args(), str(self.log), self._args().orch_events, d)
        self.assertEqual(self.write(d, "FAIL", finding("F1"), earlier=[answer("F1", "open")]), "")
        fixed = self._fix(line=5)
        self.assertIn(f" {fixed}`", self.review()["prompt"])

    def extra_round(self):
        """The extra dev round after a failed review, which disputes the findings in its report."""
        report = self.stage / "reports" / "report-x1.md"
        report.write_text("VERDICT: DONE\nDISPUTED: F1: src/a.txt:5 is right\n", encoding="utf-8")
        self.add_event(ev="dispatch", id="x1", agent="dev", role="dev", model="sonnet", why=EXTRA_ROUND_WHY)
        self.add_event(ev="report", id="x1", role="dev", verdict=DONE, file=str(report))

    def test_a_disputed_finding_on_the_same_commit_is_answered_by_id_on_the_whole_diff(self):
        self.write(self.review(), "FAIL", finding("F1"), finding("F2"))
        self.extra_round()
        d = self.review()
        self.assertEqual([row["id"] for row in d[EVENT_ASKED_KEY]], ["F1", "F2"])
        self.assertNotIn(EVENT_SINCE_KEY, d)
        for text in ("DISPUTED:", "report-x1.md", "reviews-all-task-1-x1.md", "review the whole diff too"):
            self.assertIn(text, d["prompt"])
        self.assertIn("F2", self.write(d, "PASS", earlier=[answer("F1", "wrong finding")]))
        self.assertEqual(self.write(d, "FAIL", finding("F2"), earlier=[answer("F1", "wrong finding"), answer("F2", "open")]), "")
        self.assertNotIn(EVENT_LATE_KEY, self.event("report"))

    def test_a_dispute_round_with_a_commit_reads_the_change_only(self):
        self.write(self.review(), "FAIL", finding("F1"), finding("F2", 20))
        fixed = self._fix()
        self.extra_round()
        d = self.review()
        self.assertIn(EVENT_SINCE_KEY, d)
        self.assertIn("DISPUTED:", d["prompt"])
        self.assertIn(f" {fixed}`", d["prompt"])

    def plan_fix(self, verdict=DONE):
        self.add_event(ev="dispatch", id="p1", agent=ARCHITECT, role=ARCHITECT, model=None)
        self.add_event(ev="report", id="p1", role=ARCHITECT, verdict=verdict, file="")

    def test_after_a_plan_fix_the_findings_are_asked_and_the_whole_diff_is_read(self):
        self.write(self.review(), "FAIL", finding("F1"), finding("F2", 20))
        self._fix()
        self.plan_fix("BLOCKED")
        self.assertIn(EVENT_SINCE_KEY, steps_dispatch.dispatch_task(self._args(), TASK, "a8", REVIEWER))  # the text did not change
        self.plan_fix()
        d = self.review()
        self.assertEqual([row["id"] for row in d[EVENT_ASKED_KEY]], ["F1", "F2"])
        self.assertNotIn(EVENT_SINCE_KEY, d)
        self.assertIn("The task file was corrected since that review", d["prompt"])
        self.assertNotIn("The change since the last review", d["prompt"])
        self.assertEqual(self.write(d, "FAIL", finding("F1"), earlier=[answer("F1", "open"), answer("F2", "wrong finding")]), "")
        self._fix(line=5)
        after = self.review()  # the review after the fix judged the new text: the next one reads the change again
        self.assertEqual(([row["id"] for row in after[EVENT_ASKED_KEY]], EVENT_SINCE_KEY in after), (["F1"], True))

    def test_a_plan_fix_before_any_finding_leaves_a_first_review(self):
        self.plan_fix()
        d = self.review()
        self.assertNotIn(EVENT_ASKED_KEY, d)
        self.assertNotIn("later review round", d["prompt"])

    def test_the_order_of_a_plan_gap_reads_the_whole_diff(self):
        self.write(self.review(), "FAIL", finding("F1"))
        self.add_event(ev="dispatch", id="d2", agent="dev", role="dev", model="haiku")
        self.add_event(ev="report", id="d2", role="dev", verdict="ESCALATE", file="")
        self.plan_fix()
        self.add_event(ev="dispatch", id="d3", agent="dev", role="dev", model="haiku")
        self._fix(line=5)
        self.add_event(ev="report", id="d3", role="dev", verdict=DONE, file="")
        d = self.review()
        self.assertEqual(([row["id"] for row in d[EVENT_ASKED_KEY]], EVENT_SINCE_KEY in d), (["F1"], False))
        self.assertIn("line 40", d["prompt"])
        self.assertEqual(self.write(d, "PASS", earlier=[answer("F1", "fixed")]), "")

    def test_what_a_review_did_not_check_is_read_in_the_next_one(self):
        self.write(self.review(), "FAIL", finding("F1"), unchecked=["the lock path"])
        self._fix(line=5)
        d = self.review()
        self.assertNotIn(EVENT_SINCE_KEY, d)
        self.assertIn("the lock path", d["prompt"])
        self.assertIn("so review the whole diff too", d["prompt"])
        self.write(d, "FAIL", finding("F2", 20), earlier=[answer("F1", "fixed")])
        self._fix()
        self.assertIn(EVENT_SINCE_KEY, self.review())  # that one checked all

    def test_unchecked_parts_alone_are_named_and_ask_no_answer(self):
        self.write(self.review(), "ESCALATE", escalate_reason="src/a.txt:5 unsure", unchecked=["the lock path"])
        d = self.review()
        self.assertNotIn(EVENT_ASKED_KEY, d)
        self.assertIn("the lock path", d["prompt"])

    def test_nothing_is_fixed_without_a_commit(self):
        self.write(self.review(), "FAIL", finding("F1"))
        self.add_event(ev="retry", **{"from": "review"})
        d = self.review()
        self.assertIn("No commit came after the review that reported F1", d["prompt"])
        self.assertIn("no commit since", self.write(d, "PASS", earlier=[answer("F1", "fixed")]))
        self.assertEqual(self.write(d, "PASS", earlier=[answer("F1", "wrong finding")]), "")

    def test_a_fix_stays_an_answer_when_a_review_between_did_not_give_it(self):
        self.write(self.review(), "FAIL", finding("F1"))
        self._fix(line=5)
        self.write(self.review(), "ESCALATE", finding("F2", 20), escalate_reason="src/a.txt:20 unsure")
        d = self.review()  # the same commit as the ESCALATE, which reported F2 only
        self.assertEqual([row["id"] for row in d[EVENT_ASKED_KEY]], ["F2", "F1"])
        self.assertIn("F2", self.write(d, "PASS", earlier=[answer("F1", "fixed"), answer("F2", "fixed")]))
        self.assertEqual(self.write(d, "PASS", earlier=[answer("F1", "fixed"), answer("F2", "wrong finding")]), "")

    def test_a_pass_that_skipped_the_tool_and_its_answers_is_unclear_and_runs_once_more(self):
        self.write(self.review(), "FAIL", finding("F1"))
        self._fix(line=5)
        self.record(self.review(), "VERDICT: PASS\nnothing to fix\n")
        self.assertEqual((self.event("report")["verdict"], self.event("report")["reason"]), ("FAIL", UNANSWERED_REASON))
        self.assertTrue(self.event("retry")["auto"])
        d = self.review()
        self.assertEqual([row["id"] for row in d[EVENT_ASKED_KEY]], ["F1"])  # a session with no review keeps the findings
        self.record(d, "VERDICT: PASS\nnothing to fix\n")
        self.assertEqual(sum(e["ev"] == "retry" for e in read_jsonl(str(self.log))), 1)
        ask = steps_review._second_failure_ask(self._args(), TASK, self.event("report")) or {}
        self.assertEqual(ask.get("action"), "ask_main")

    def test_a_pass_settles_the_findings(self):
        self.write(self.review(), "FAIL", finding("F1"))
        self._fix(line=5)
        d = self.review()
        self.write(d, "FAIL", finding("F1"), earlier=[answer("F1", "open")])
        self.assertIn(EVENT_ASKED_KEY, self.review())
        with contextlib.redirect_stdout(io.StringIO()):  # the lead passes it: the report still lists F1
            cli_orch.cmd_report(self._args(id=d["id"], text="PASS: F1 is accepted", replace=False, override=True))
        self.assertNotIn(EVENT_ASKED_KEY, self.review())

    def test_a_defect_that_stands_only_in_the_text_is_refused(self):
        d = self.review()
        prose = "- F2 wrong: src/a.txt:20 loses the last row"
        self.assertIn("loses the last row", self.write(d, "FAIL", finding("F1"), text=prose))
        self.assertIn("loses the last row", self.write(d, "PASS", text="- risky: src/a.txt:20 loses the last row"))
        self.assertEqual(self.write(d, "FAIL", finding("F1"), text="- C3 a works: NOT DONE (wrong, see F1)"), "")
        self.assertEqual(
            self.write(self.review(), "FAIL", text=f"PLAN-ERROR: the Done line names no file\n{prose}", earlier=[answer("F1", "wrong finding")]), ""
        )
        for fields in ({"plan_error": "the Done line names no file"}, {"spec_conflict": "Done and plan differ"}, {"check_error": True}):
            with self.subTest(fields):
                self.assertEqual(self.write(self.review(), "FAIL", text=prose, earlier=[answer("F1", "wrong finding")], **fields), "")

    def test_a_change_that_git_does_not_give_means_the_whole_diff(self):
        self.write(self.review(), "FAIL", finding("F1"))
        self._fix()
        real = review_rounds.git_text

        def late(root, *args):
            if args[0] == "diff":
                raise subprocess.TimeoutExpired("git", 1)
            return real(root, *args)

        for name, git_text in (("fails", lambda root, *args: "" if args[0] == "diff" else real(root, *args)), ("timeout", late)):
            with self.subTest(name), mock.patch.object(review_rounds, "git_text", side_effect=git_text):
                d = steps_dispatch.dispatch_task(self._args(), TASK, "a8", REVIEWER)
                self.assertNotIn(EVENT_SINCE_KEY, d)
                self.assertNotIn("The change since the last review", d["prompt"])
                self.assertIn("review the whole diff too", d["prompt"])

    def test_only_the_sonnet_reviewer_after_an_escalate_gets_an_effort_by_dispatch(self):
        first = self.review()
        self.assertEqual((first["model"], first.get("effort")), ("haiku", None))  # the effort of agents/reviewer.md
        self.write(first, "ESCALATE", finding("F1"), escalate_reason="src/a.txt:5 unsure")
        again = self.review()
        self.assertEqual((again["model"], again["effort"]), ("sonnet", "medium"))
        args = claude.claude_args(again["agent"], again["model"], again["effort"], again["prompt"])
        self.assertEqual(args[args.index("--effort") + 1], "medium")

    def test_a_retry_from_the_review_keeps_the_findings_and_a_plain_retry_drops_them(self):
        self.write(self.review(), "FAIL", finding("F1"))
        self._fix()
        self.add_event(ev="retry", **{"from": "review"})
        self.assertIn(EVENT_ASKED_KEY, self.review())
        self.add_event(ev="retry")
        self.assertNotIn(EVENT_ASKED_KEY, self.review())

    def test_the_agent_file_asks_for_every_finding_with_no_limit_on_their_number(self):
        text = Path(AGENTS_DIR, "reviewer.md").read_text(encoding="utf-8")
        self.assertIn("\neffort: high\n", text.split("---")[1])
        self.assertIn("First round: report every finding at once.", text)
        self.assertIn("with no limit on their number", text)
        self.assertIn("Escalate only a defect you cannot judge (rule E1); one you can prove is a FAIL.", text)
        for replaced in ("Round 2+", 'every "wrong" item included', "do not start round three", "One review round per diff"):
            self.assertNotIn(replaced, text)


if __name__ == "__main__":
    unittest.main()
