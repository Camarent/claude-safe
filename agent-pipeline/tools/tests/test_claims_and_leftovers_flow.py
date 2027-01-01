"""The checks of a dev's DONE before the review, through the driver's own steps: a job worktree, `cs-report write`, the preflight script the driver
dispatches, the rework it sends back, and the reviewer brief."""

import contextlib
import io
import json
import os
import shlex
import subprocess
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cs_report
from pipeline import briefs, steps_review, worktree
from pipeline.configuration import (
    DONE,
    ENV_AGENT_KIND,
    ENV_REPORT_FILE,
    ENV_REPORT_STEP,
    EV_DISPATCH,
    EV_REPORT,
    EV_SKIP,
    FAIL,
    MERGED_TASKS_LOG,
    report_input_path,
)
from tests.support.tmpdirs import tracked_mkdtemp
from tests.support.whole_brief import whole_brief

GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
TID = "task-1"
BRIEF = "# task-1: goals tab\nPredicted paths: src/tabs.conf, tests/test_tabs.py\nTest: runner tests/test_tabs.py\nDone: C1 the goals tab shows. C2 the docs say so\n"
CLAIMS = {"C1": "tests/test_tabs.py::test_goals_tab", "C2": "no test: a docs line"}
OLD_USE = {"tab-courses": "the old page still draws it"}
OLD_CLICK, NEW_CLICK = 'click(".tab-courses")\n', 'click(".tab-goals")\n'


class PreReviewChecks(unittest.TestCase):
    def setUp(self):
        leads = mock.patch.object(briefs, "code_map", return_value="")  # the code search starts language servers
        leads.start()
        self.addCleanup(leads.stop)
        self.root = Path(tracked_mkdtemp()).resolve()
        self.stage = self.root / ".work" / "s"
        (self.stage / "reports").mkdir(parents=True)
        files = {
            "pipeline.json": "{}",
            "pipeline.local.json": '{"testrun": false, "qualityrun": false}',
            ".gitignore": ".work/\n.wt/\n",
            "src/tabs.conf": 'const TAB = "tab-courses"\n',
            "tests/test_ui.py": OLD_CLICK,
            "tests/test_later.py": OLD_CLICK,
        }
        self._write(self.root, files)
        self._git(self.root, "init", "-q", "-b", "stage/s")
        self._commit(self.root)
        (self.stage / f"{TID}.md").write_text(BRIEF, encoding="utf-8")
        self.job = Path(worktree.create(str(self.root), "s", TID)["root"])
        self._write(self.job, {"src/tabs.conf": 'const TAB = "tab-goals"\n', "tests/test_tabs.py": "def test_goals_tab(): pass\n"})
        self._commit(self.job)
        self.events: list[dict] = []
        self.a = types.SimpleNamespace(dir=str(self.root), stage="s", orch_events=self.events)

    def _write(self, root, files):
        for path, text in files.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text, encoding="utf-8")

    def _git(self, cwd, *args):
        subprocess.run([*GIT, *args], cwd=cwd, check=True, capture_output=True)

    def _commit(self, cwd):
        self._git(cwd, "add", "-A")
        self._git(cwd, "commit", "-q", "-m", "work")

    def _path(self, rid):
        return self.stage / "reports" / f"report-{rid}.md"

    def _report(self, rid, **fields):
        """`cs-report write` of the dev session RID -> (exit code, stderr)."""
        path = self._path(rid)
        Path(report_input_path(str(path))).write_text(json.dumps({"verdict": DONE, **fields}) + "\nmutation: none\n", encoding="utf-8")
        err = io.StringIO()
        env = {ENV_AGENT_KIND: "dev", ENV_REPORT_FILE: str(path), ENV_REPORT_STEP: TID}
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
            return cs_report.main(["write"], env, self.job), err.getvalue()

    def _log(self, rid, role, verdict, path, why=""):
        self.events.append({"ev": EV_DISPATCH, "id": rid, "role": role, "why": why, "task": TID, "model": None})
        self.events.append({"ev": EV_REPORT, "id": rid, "role": role, "verdict": verdict, "file": str(path), "task": TID})

    def _preflight(self, rid):
        """The preflight step the driver dispatches, run as the driver runs it -> its output."""
        step = steps_review._preflight_script(self.a, {"id": TID}, self.events, rid)
        assert step is not None  # for the type checker: a dev report and a Done line always give the step
        words = shlex.split(step["prompt"])
        done = subprocess.run([sys.executable, *words[1:]], capture_output=True, text=True, cwd=self.root, check=True)
        self._path(rid).write_text(done.stdout, encoding="utf-8")
        self._log(rid, "script", FAIL if done.stdout.startswith("VERDICT: FAIL") else DONE, self._path(rid), step["why"])
        return done.stdout

    def _bare_done(self, rid):
        """A DONE the dev session RID left without the tool."""
        self._path(rid).write_text("VERDICT: DONE\nmutation: none\n", encoding="utf-8")
        self._log(rid, "dev", DONE, self._path(rid))

    def test_the_session_itself_is_asked_for_the_map_and_the_leftovers(self):
        code, err = self._report("a1")
        self.assertEqual(code, 1)
        self.assertIn("no answer for claim C1, C2", err)
        self.assertIn("`tab-courses` in tests/test_later.py:1, tests/test_ui.py:1", err)
        self.assertIn(
            "claim C1: tests/test_tabs.py holds no", self._report("a1", claims={**CLAIMS, "C1": "tests/test_tabs.py::test_gone"}, still_used=OLD_USE)[1]
        )
        self.assertEqual(self._report("a1", claims=CLAIMS, still_used=OLD_USE), (0, ""))

    def test_a_fixed_leftover_needs_no_reason_and_work_not_committed_counts(self):
        self._write(self.job, {"tests/test_ui.py": NEW_CLICK, "tests/test_later.py": NEW_CLICK})
        self.assertEqual(self._report("a1", claims=CLAIMS), (0, ""))

    def test_a_file_of_another_task_is_left_to_it_until_that_task_is_merged_or_skipped(self):
        rows = "".join(f"- task-{n} x - review: task\n" for n in (1, 2))
        self._write(self.stage, {"TASKS.md": f"# Stage: s\n\n## Tasks\n{rows}", "task-2.md": "Predicted paths: tests/test_later.py\n"})
        self.assertNotIn("test_later.py", self._report("a1", claims=CLAIMS)[1])
        for why, files, listed in (
            ("started", {"orch.jsonl": json.dumps({"ev": EV_DISPATCH, "id": "a9", "task": "task-2"}) + "\n"}, False),
            ("merged", {MERGED_TASKS_LOG: '["task-2"]'}, True),
            ("skipped", {MERGED_TASKS_LOG: "[]", "orch.jsonl": json.dumps({"ev": EV_SKIP, "id": "a9", "task": "task-2"}) + "\n"}, True),
        ):
            with self.subTest(why=why):
                self._write(self.stage, files)
                self.events.clear()
                self._bare_done("a2")
                for said in (self._report("a1", claims=CLAIMS)[1], self._preflight("a2")):
                    self.assertIn("tests/test_ui.py:1", said)
                    self.assertEqual("test_later.py" in said, listed)

    def test_a_malformed_field_is_named(self):
        for fields, name in (({"claims": ["C1"]}, "claims takes"), ({"claims": {"C1": 3}}, "claims takes"), ({"still_used": {"x": ""}}, "still_used takes")):
            with self.subTest(fields=fields):
                self.assertIn(name, self._report("a1", **fields)[1])

    def test_the_driver_sends_a_report_written_another_way_back_to_the_dev_then_reviews(self):
        self._bare_done("a1")
        out = self._preflight("a2")
        self.assertIn("VERDICT: FAIL", out)
        self.assertIn("no answer for claim C1, C2", out)
        self.assertIn("`tab-courses` in", out)
        self.assertEqual(self._report("a3", claims=CLAIMS, still_used=OLD_USE), (0, ""))
        self._log("a3", "dev", DONE, self._path("a3"))
        self.assertIn("VERDICT: DONE", self._preflight("a4"))
        brief = whole_brief(self.a, {"id": TID}, "reviewer", None, "a5")
        self.assertIn("C1: tests/test_tabs.py::test_goals_tab; C2: no test: a docs line", brief)
        self.assertIn("`tab-courses`: the old page still draws it", brief)

    def test_a_rework_report_keeps_the_answers_of_the_first_one(self):
        self._report("a1", claims=CLAIMS, still_used=OLD_USE)
        self._log("a1", "dev", DONE, self._path("a1"))
        self._bare_done("a3")
        self.assertIn("VERDICT: DONE", self._preflight("a4"))

    def test_the_reviewer_sees_the_names_of_the_newest_report_only(self):
        self._report("a1", claims=CLAIMS, still_used=OLD_USE)
        self._log("a1", "dev", DONE, self._path("a1"))
        self._write(self.job, {"tests/test_ui.py": NEW_CLICK, "tests/test_later.py": NEW_CLICK})
        self.assertEqual(self._report("a3", claims=CLAIMS), (0, ""))
        self._log("a3", "dev", DONE, self._path("a3"))
        self.assertNotIn("the old page still draws it", whole_brief(self.a, {"id": TID}, "reviewer", None, "a5"))

    def test_the_dev_brief_asks_for_both(self):
        brief = whole_brief(self.a, {"id": TID}, "dev", None, "a1")
        self.assertIn("each claim of the Done line (C1, C2)", brief)
        self.assertIn("git grep -n -i -w '<word>'", brief)


if __name__ == "__main__":
    unittest.main()
