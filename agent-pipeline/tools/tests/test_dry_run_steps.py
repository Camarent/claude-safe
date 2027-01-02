"""Targeted checks of the dry-run step names of fixed stages and the leading section phrases of the dev/reviewer briefs
(no full-text snapshot: a wording change is not a split regression)."""

import os
import shutil
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs
from pipeline.configuration import SMALL_AUDIT_LINES_KEY
from tests.support.project import dry_run, make_project

UX = "# audit\n\n```ux\nbuild: true\nserve: true\nurl: http://x\n```\n"
CASES: dict[str, dict] = {
    "minimal": {"flags": "no-retro"},
    "no-audit": {"flags": "no-retro no-audit"},
    "ui": {"flags": "no-retro ui", "audit_md": UX},
    "retro": {"flags": ""},
    "gates": {"flags": "no-retro", "config": {"gates": [{"name": "t", "cmd": "true"}]}},
    "pre-approved": {"flags": "no-retro", "extra_lines": "PRE-APPROVED: master merge\n"},
}

# step id and role of every dry-run step, per case
EXPECTED_STEPS: dict[str, list[str]] = {
    "minimal": [
        "a1:dev",
        "a2:script",
        "a3:script",
        "a4:script",
        "a5:reviewer",
        "a6:merger",
        "a7:tester",
        "a8:script",
        "a9:script",
        "a10:script",
        "a11:sec-auditor",
        "a12:arch-auditor",
    ],
    "no-audit": [
        "a1:dev",
        "a2:script",
        "a3:script",
        "a4:script",
        "a5:reviewer",
        "a6:merger",
        "a7:tester",
        "a8:script",
    ],
    "ui": [
        "a1:dev",
        "a2:script",
        "a3:script",
        "a4:script",
        "a5:script",
        "a6:reviewer",
        "a7:merger",
        "a8:tester",
        "a9:script",
        "a10:script",
        "a11:script",
        "a12:script",
        "a13:script",
        "a14:sec-auditor",
        "a15:ux-reviewer",
        "a16:arch-auditor",
    ],
    "retro": [
        "a1:dev",
        "a2:script",
        "a3:script",
        "a4:script",
        "a5:reviewer",
        "a6:merger",
        "a7:tester",
        "a8:script",
        "a9:script",
        "a10:script",
        "a11:sec-auditor",
        "a12:arch-auditor",
    ],
    "gates": [
        "a1:dev",
        "a2:script",
        "a3:script",
        "a4:script",
        "a5:reviewer",
        "a6:merger",
        "a7:script",
        "a8:script",
        "a9:script",
        "a10:script",
        "a11:sec-auditor",
        "a12:arch-auditor",
    ],
    "pre-approved": [
        "a1:dev",
        "a2:script",
        "a3:script",
        "a4:script",
        "a5:reviewer",
        "a6:merger",
        "a7:tester",
        "a8:script",
        "a9:script",
        "a10:script",
        "a11:sec-auditor",
        "a12:arch-auditor",
        "a13:script",
        "a14:script",
    ],
}

# leading phrase each brief must keep (its opening section)
BRIEF_HEADS: dict[str, str] = {
    "dev": "Stage s, task-1: do the task whose whole text stands below.",
    "dev-rework": "Stage s, task-1: do the task whose whole text stands below.",
    "dev-wt": "Stage s, task-1: do the task whose whole text stands below.",
    "reviewer": "Stage s, task-1: review the result of the task whose whole text stands below",
    "reviewer-wt": "Stage s, task-1: review the result of the task whose whole text stands below",
}


def _steps(d):
    with mock.patch("pipeline.browser_tools.headless_browser", return_value=""):  # the same steps on every host, with or without a browser
        return [f"{a}:{b}" for a, b, *_ in dry_run(d)[1]]


def _briefs(d):
    class A:
        stage = "s"
        dir = d

    task = {"id": "task-1"}
    info = {"branch": "job/t1", "base": "abc", "repos": {"r": "/w/r"}}
    with mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"}):
        out = {
            "dev": briefs.prompt_for(A, task, "dev", None, "x1"),
            "dev-rework": briefs.prompt_for(A, task, "dev", "rw.md", "x2"),
            "reviewer": briefs.prompt_for(A, task, "reviewer", None, "x3"),
        }
        with mock.patch("pipeline.briefs.job_info", return_value=info), mock.patch("pipeline.briefs.job_diff", return_value="DIFF"):
            out["dev-wt"] = briefs.prompt_for(A, task, "dev", None, "x4")
            out["reviewer-wt"] = briefs.prompt_for(A, task, "reviewer", None, "x5")
    return out


class DryRunStepsTest(unittest.TestCase):
    def test_dry_run_steps_per_case(self):
        self.assertEqual(sorted(EXPECTED_STEPS), sorted(CASES))
        for name, kw in CASES.items():
            with self.subTest(case=name):
                # combined small-batch audit off: the snapshots cover the separate sec and arch audits of a one-task stage
                d = make_project(**{**kw, "config": {**kw.get("config", {}), SMALL_AUDIT_LINES_KEY: 0}})
                self.addCleanup(shutil.rmtree, d, True)
                self.assertEqual(_steps(d), EXPECTED_STEPS[name])

    def test_brief_sections_present(self):
        d = make_project("no-retro")
        self.addCleanup(shutil.rmtree, d, True)
        out = _briefs(d)
        self.assertEqual(sorted(out), sorted(BRIEF_HEADS))
        for key, head in BRIEF_HEADS.items():
            with self.subTest(brief=key):
                self.assertTrue(out[key].startswith(head), out[key][:80])


if __name__ == "__main__":
    unittest.main()
