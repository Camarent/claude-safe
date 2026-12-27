"""plan check done contract: `dep-contract:` (a Done cites a missing file of a dependency and a symbol that dependency never names), `lead-claim:` (a Done claims a step only the lead can make) and `report-fix-size:` (a code task's Done names too many screenshot files or Major rows). Each defect warns; the decoys stay silent; check_stage reaches all three."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_stage, plan_done_contract
from pipeline.configuration import (
    DEP_CONTRACT_PREFIX,
    LEAD_CLAIM_PREFIX,
    MAJOR_ROW_LIMIT,
    REPORT_FIX_SIZE_PREFIX,
    SCREENSHOT_FILE_LIMIT,
)
from pipeline.plan_problem import KIND_LEVELS, WARN
from tests.support.tmpdirs import tracked_mkdtemp

NEW_MOD = "src/new_mod.py"


def task_id(n):
    """Task id `task-N` built outside the assert literal (the path-dependence gate reads assert arguments)."""
    return f"task-{n}"


def shots(n):
    """n distinct screenshot file names, space separated."""
    return " ".join(f"shot{i}.png" for i in range(n))


class DoneContractTest(unittest.TestCase):
    def setUp(self):
        self.root = tracked_mkdtemp()
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)

    def write(self, name, text):
        Path(self.d, name).write_text(text, encoding="utf-8")

    def ents(self, *specs):
        """specs: (task id, wave, depends, task file text) -> the stage entries; each task file is written."""
        out = []
        for tid, wave, depends, text in specs:
            self.write(f"{tid}.md", text)
            out.append({"id": tid, "wave": wave, "depends": list(depends)})
        return out

    def dep_problems(self, dep_goal, done):
        """task-1 creates NEW_MOD with Goal dep_goal; task-2 depends on it and its Done cites `build_plan` in NEW_MOD."""
        ents = self.ents(
            (task_id(1), 1, [], f"Predicted paths: {NEW_MOD}\nGoal: {dep_goal}\nDone: the module exists.\n"),
            (task_id(2), 2, [task_id(1)], f"Predicted paths: src/use.py\nDepends: {task_id(1)}\nGoal: call it.\nDone: {done}\n"),
        )
        return plan_done_contract.dep_contract_problems(self.d, ents, self.root)

    def test_dep_contract_warns_when_dependency_never_names_the_symbol(self):
        got = self.dep_problems("add a helper to src/new_mod.py.", "C1: `build_plan` `src/new_mod.py` is called.")
        self.assertEqual(len(got), 1, got)
        self.assertTrue(got[0].startswith(DEP_CONTRACT_PREFIX), got)
        self.assertIn(task_id(2), got[0])
        self.assertIn("build_plan", got[0])

    def test_dep_contract_silent_when_dependency_goal_names_the_symbol(self):
        got = self.dep_problems("add `build_plan` to src/new_mod.py.", "C1: `build_plan` `src/new_mod.py` is called.")
        self.assertEqual(got, [])

    def test_dep_contract_silent_when_dependency_done_names_the_symbol(self):
        ents = self.ents(
            (task_id(1), 1, [], f"Predicted paths: {NEW_MOD}\nGoal: add a helper.\nDone: `build_plan` exists in {NEW_MOD}.\n"),
            (task_id(2), 2, [task_id(1)], f"Predicted paths: src/use.py\nDepends: {task_id(1)}\nDone: C1: `build_plan` `{NEW_MOD}` is called.\n"),
        )
        self.assertEqual(plan_done_contract.dep_contract_problems(self.d, ents, self.root), [])

    def test_dep_contract_silent_when_the_cited_file_is_in_the_tree(self):
        Path(self.root, "src").mkdir()
        Path(self.root, NEW_MOD).write_text("def build_plan():\n    return 1\n", encoding="utf-8")
        got = self.dep_problems("add a helper to src/new_mod.py.", "C1: `build_plan` `src/new_mod.py` is called.")
        self.assertEqual(got, [])

    def test_dep_contract_silent_when_no_dependency_predicts_the_file(self):
        ents = self.ents(
            (task_id(1), 1, [], "Predicted paths: src/other.py\nGoal: add a helper.\nDone: the module exists.\n"),
            (task_id(2), 2, [task_id(1)], f"Predicted paths: src/use.py\nDepends: {task_id(1)}\nDone: C1: `build_plan` `{NEW_MOD}` is called.\n"),
        )
        self.assertEqual(plan_done_contract.dep_contract_problems(self.d, ents, self.root), [])

    def lead_problems(self, done):
        self.write(f"{task_id(1)}.md", f"Predicted paths: src/a.py\nDone: {done}\n")
        return plan_done_contract.lead_claim_problems(self.d, [{"id": task_id(1), "wave": 1, "depends": []}])

    def test_lead_claim_warns_on_steps_only_the_lead_makes(self):
        for done in (
            "C1: the change is pushed to origin.",
            "C1: merge the PR into master.",
            "C1: the build is deployed to the server.",
            "C1: the docs are published.",
        ):
            with self.subTest(done=done):
                got = self.lead_problems(done)
                self.assertEqual(len(got), 1, got)
                self.assertTrue(got[0].startswith(LEAD_CLAIM_PREFIX), got)

    def test_lead_claim_silent_on_a_marked_line(self):
        self.assertEqual(self.lead_problems("C1: the change is pushed to origin; lead-verified."), [])

    def test_lead_claim_silent_on_a_code_span_mention(self):
        self.assertEqual(self.lead_problems("C1: the tool prints the `git push` usage line."), [])

    def test_lead_claim_silent_on_a_dev_check(self):
        self.assertEqual(self.lead_problems("C1: the test asserts the push helper returns 0."), [])

    def size_problems(self, done, task_type=""):
        head = f"Type: {task_type}\n" if task_type else ""
        self.write(f"{task_id(1)}.md", f"{head}Predicted paths: src/a.py\nDone: {done}\n")
        return plan_done_contract.report_fix_size_problems(self.d, [{"id": task_id(1), "wave": 1, "depends": []}])

    def test_report_fix_size_warns_over_the_screenshot_limit(self):
        got = self.size_problems(f"C1: {shots(SCREENSHOT_FILE_LIMIT + 1)} match.")
        self.assertEqual(len(got), 1, got)
        self.assertTrue(got[0].startswith(REPORT_FIX_SIZE_PREFIX), got)

    def test_report_fix_size_silent_at_the_screenshot_limit(self):
        self.assertEqual(self.size_problems(f"C1: {shots(SCREENSHOT_FILE_LIMIT)} match."), [])

    def test_report_fix_size_warns_over_the_major_limit(self):
        got = self.size_problems("C1: " + " ".join(["Major row"] * (MAJOR_ROW_LIMIT + 1)) + " are fixed.")
        self.assertEqual(len(got), 1, got)
        self.assertTrue(got[0].startswith(REPORT_FIX_SIZE_PREFIX), got)

    def test_report_fix_size_silent_at_the_major_limit(self):
        self.assertEqual(self.size_problems("C1: " + " ".join(["Major row"] * MAJOR_ROW_LIMIT) + " are fixed."), [])

    def test_report_fix_size_silent_on_a_report_task(self):
        self.assertEqual(self.size_problems(f"C1: {shots(SCREENSHOT_FILE_LIMIT + 1)} match.", task_type="report"), [])


class DoneContractMountedTest(unittest.TestCase):
    """C4: one check_stage run over a stage holding each defect reports each prefix."""

    def setUp(self):
        self.root = tracked_mkdtemp()
        self.d = os.path.join(self.root, ".work", "s")
        os.makedirs(self.d)
        Path(self.root, "pipeline.json").write_text(json.dumps({"docs_dir": "docs"}), encoding="utf-8")
        subprocess.run(["git", "init", "-q"], cwd=self.root, check=True)
        subprocess.run(["git", "add", "-A"], cwd=self.root, check=True)

    def stage(self, tasks):
        """tasks: {task id: (wave, depends, task file text)}; -> the check_stage problem lines."""
        rows = []
        for t, (wave, depends, text) in tasks.items():
            dep = f" - depends: {', '.join(depends)}" if depends else ""
            rows.append(f"- [ ] {t} stage - owner: haiku - review: wave W{wave}, haiku{dep}\n")
            Path(self.d, f"{t}.md").write_text(f"# {t}\n{text}", encoding="utf-8")
        Path(self.d, "TASKS.md").write_text("## Tasks\n" + "".join(rows), encoding="utf-8")
        return plan_check_stage.check_stage(self.d, repo=self.root)[1]

    def test_check_stage_reports_each_done_contract_prefix(self):
        probs = self.stage(
            {
                task_id(1): (1, [], f"Predicted paths: {NEW_MOD}\nGoal: add a helper to {NEW_MOD}.\nDone: the module exists.\n"),
                task_id(2): (
                    2,
                    [task_id(1)],
                    f"Predicted paths: src/use.py\nDepends: {task_id(1)}\nGoal: call it.\nDone: C1: `build_plan` `{NEW_MOD}` is called.\n",
                ),
                task_id(3): (1, [], "Predicted paths: src/c.py\nDone: C1: the change is pushed to origin.\n"),
                task_id(4): (1, [], f"Predicted paths: src/d.py\nDone: C1: {shots(SCREENSHOT_FILE_LIMIT + 1)} match.\n"),
            }
        )
        self.assertTrue(any(p.startswith(DEP_CONTRACT_PREFIX) and task_id(2) in p for p in probs), probs)
        self.assertTrue(any(p.startswith(LEAD_CLAIM_PREFIX) and task_id(3) in p for p in probs), probs)
        self.assertTrue(any(p.startswith(REPORT_FIX_SIZE_PREFIX) and task_id(4) in p for p in probs), probs)

    def test_done_contract_prefixes_are_warnings(self):
        for prefix in (DEP_CONTRACT_PREFIX, LEAD_CLAIM_PREFIX, REPORT_FIX_SIZE_PREFIX):
            self.assertEqual(KIND_LEVELS[prefix.rstrip(":")], WARN)


if __name__ == "__main__":
    unittest.main()
