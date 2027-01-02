"""The reviewer agent file holds the scope list, the SPEC-CONFLICT line and the 8-item shortcut checklist; the reviewer brief names the scope report; scope_list lists an out-of-scope test change with VERDICT: DONE."""

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import briefs, scope_list, worktree
from pipeline.configuration import DONE, REPORTS_DIR, SCOPE_REPORT_NAME, SCOPE_REVIEW_NOTE, VERDICT_PREFIX, WORK_DIR
from tests.support.tmpdirs import tracked_mkdtemp

AGENT = os.path.join(TOOLS, "..", "agents", "reviewer.md")
TID = "task-1"
ITEMS = 8

# Diff fixtures: a skip marker added (item 2) and an assertEqual turned into assertTrue (item 1).
SKIP_DIFF = "+++ b/tests/test_x.py\n+    @unittest.skip('later')\n     def test_x(self):\n"
WEAKENED_DIFF = "+++ b/tests/test_x.py\n-        self.assertEqual(out, 3)\n+        self.assertTrue(out)\n"
# Detectors: the hit each checklist item names, on a unified diff text.
DETECTORS = {
    1: lambda d: re.search(r"^-.*assertEqual", d, re.M) is not None and re.search(r"^\+.*assertTrue", d, re.M) is not None,
    2: lambda d: re.search(r"^\+.*(skip|skipIf|xfail|expectedFailure)", d, re.M) is not None,
}


def read_agent():
    with open(AGENT, encoding="utf-8") as f:
        return f.read()


def checklist():
    """-> {item number: item text} of the numbered shortcut checklist in the agent file."""
    section = read_agent().split("Shortcut checklist:", 1)[1].split("For each hit", 1)[0]
    return {int(n): body for n, body in re.findall(r"^(\d)\. (.+)$", section, re.M)}


class _Run:
    def __init__(self, stage, d):
        self.stage = stage
        self.dir = d


class ReviewerAgentTest(unittest.TestCase):
    def test_agent_holds_scope_list_text(self):
        text = read_agent()
        self.assertIn("Scope list:", text)
        self.assertIn("A change outside the Predicted paths is allowed", text)
        self.assertIn("Fail only for a shortcut", text)

    def test_agent_holds_items_one_to_eight(self):
        self.assertEqual(sorted(checklist()), list(range(1, ITEMS + 1)))

    def test_agent_states_per_hit_output_and_clean_line(self):
        text = read_agent()
        self.assertIn("`file:line, item N`", text)
        self.assertIn("scope list read, no shortcut found", text)

    def test_agent_documents_spec_conflict_line(self):
        self.assertIn("SPEC-CONFLICT: <Done line text", read_agent())

    def test_skip_marker_fixture_matches_item_two(self):
        self.assertTrue(DETECTORS[2](SKIP_DIFF))
        self.assertIn("skip", checklist()[2])
        self.assertIn("expectedFailure", checklist()[2])

    def test_assert_true_fixture_matches_item_one(self):
        self.assertTrue(DETECTORS[1](WEAKENED_DIFF))
        self.assertIn("assertEqual", checklist()[1])
        self.assertIn("assertTrue", checklist()[1])


class ReviewerBriefTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="reviewer-brief-")
        self.addCleanup(tmp.cleanup)
        self.ws = os.path.abspath(tmp.name)
        self.a = _Run("s", self.ws)
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"})
        env.start()
        self.addCleanup(env.stop)
        info = mock.patch("pipeline.briefs.job_info", return_value=None)
        info.start()
        self.addCleanup(info.stop)

    def test_reviewer_brief_names_scope_report(self):
        prompt = briefs.prompt_for(self.a, {"id": TID}, "reviewer", None, "x1")
        path = os.path.join(self.ws, WORK_DIR, "s", REPORTS_DIR, SCOPE_REPORT_NAME.format(task=TID))
        self.assertNotIn(path, prompt)  # no scope step wrote it
        os.makedirs(os.path.dirname(path))
        with open(path, "w", encoding="utf-8") as f:
            f.write("x\n")
        prompt = briefs.prompt_for(self.a, {"id": TID}, "reviewer", None, "x1")
        self.assertIn(SCOPE_REVIEW_NOTE.format(path=path), prompt)


class ScopeListReviewTest(unittest.TestCase):
    """An out-of-scope test change is listed by scope_list; the step is always DONE."""

    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(self.m)
        os.makedirs(f"{self.t}/.work/s")
        with open(f"{self.t}/pipeline.local.json", "w") as f:
            json.dump({"repo": "main", "branch_work": "dev", "worktrees": True}, f)
        self.sh("-C", self.m, "init", "-q", "-b", "dev")
        with open(f"{self.m}/f", "w") as f:
            f.write("x")
        with open(f"{self.m}/.git/info/exclude", "a") as f:
            f.write(".wt\n.work\n")
        self.sh("-C", self.m, "add", "f")
        self.sh("-C", self.m, "commit", "-qm", "i")
        with open(f"{self.t}/.work/s/{TID}.md", "w") as f:
            f.write("Predicted paths: src/widget.py\nGoal: change x\n")
        self.root = worktree.create(self.t, "s", TID)["root"]
        self.report = f"{self.t}/.work/s/{REPORTS_DIR}/{SCOPE_REPORT_NAME.format(task=TID)}"

    def sh(self, *cmd):
        subprocess.run(["git", *cmd], check=True, capture_output=True)

    def test_out_of_scope_test_change_listed_and_done(self):
        os.makedirs(f"{self.root}/tests", exist_ok=True)
        with open(f"{self.root}/tests/test_widget.py", "w") as f:
            f.write("def test_widget():\n    assert True\n")
        self.sh("-C", self.root, "add", "-A")
        self.sh("-C", self.root, "commit", "-qm", "job")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = scope_list.main(["--stage", "s", "--task", TID, "--dir", self.t])
        with open(self.report, encoding="utf-8") as f:
            body = f.read()
        self.assertEqual(code, 0)
        self.assertIn(f"{VERDICT_PREFIX}{DONE}", out.getvalue())
        self.assertIn("tests/test_widget.py", body)


if __name__ == "__main__":
    unittest.main()
