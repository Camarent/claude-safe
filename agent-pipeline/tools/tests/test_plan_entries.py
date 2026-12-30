"""Plan checks of a feature made from backlog entries: Done lines state scenarios, research comes before its design, and a fix plan
replans the failed entry only."""

import argparse
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_fix_plan, entry_cards, plan_check_stage, plan_start_gate
from pipeline.audit_intake import intake_report
from pipeline.plan_check import errors_of
from pipeline.plan_entries import entry_problems
from pipeline.util import read_jsonl

L7 = "- L7 2026-12-30 [bug] a cut run loses its rows | done: a cut run keeps every row | from: demo"
L8 = "- L8 2026-12-30 [bug] the total is wrong | done: the total counts each row | from: demo"
CARD = "## Scenarios\n- cut after row 2: rows 1 and 2 stay\n\n## Seams\n- report.py read_rows drops an open row\n"


class PlanEntriesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.feature = Path(self.root, ".work", "f")
        (self.feature / "feedback").mkdir(parents=True)
        (self.feature / "cards").mkdir()
        self.setting()
        (self.feature / "feedback" / "entries.md").write_text(f"{L7}\n{L8}\n", encoding="utf-8")
        self.ents = []

    def setting(self, **values):
        Path(self.root, "pipeline.json").write_text(json.dumps(values), encoding="utf-8")

    def card(self, text=CARD, entry="L7"):
        (self.feature / "cards" / f"{entry}.md").write_text(text, encoding="utf-8")

    def task(self, n, title, done="a cut after row 2 keeps rows 1 and 2", depends=(), head="", stage=""):
        tid = f"task-{n}"
        folder = self.feature / stage
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{tid}.md").write_text(f"# {tid}: {title}\n{head}\nTest: x\nDone: {done}\nturns <= 9\n", encoding="utf-8")
        self.ents.append({"id": tid, "title": title, "depends": list(depends)})

    def problems(self, stage=""):
        return entry_problems(str(self.feature / stage), self.ents)


class DoneDesignTest(PlanEntriesTest):
    def check(self, done, count=1):
        self.ents = []
        self.card()
        self.task(1, "L7: keep the rows", done)
        probs = self.problems()
        self.assertEqual(len(probs), count, probs)
        self.assertTrue(all(p.startswith("done-design:") for p in probs), probs)
        self.assertEqual(errors_of(probs), probs)

    def test_an_operator_is_design(self):
        self.check("a run is cut when its count is >= 3")

    def test_a_constant_is_design(self):
        self.check("a run is cut by MAX_ROWS rows")

    def test_a_constant_value_is_design(self):
        self.check("a run is cut with limit = 3")

    def test_a_helper_name_is_design(self):
        self.check("a cut run calls keep_rows")
        self.check("a cut run calls flush()")

    def test_scenarios_files_tests_settings_and_card_names_pass(self):
        self.check("a cut after row 2 keeps rows 1 and 2; tools/store_rows.py and test_store_rows cover it", 0)
        self.check("with entry_probe off nothing changes, and read_rows in report.py shows the open row", 0)

    def test_what_a_reader_must_be_told_is_no_design(self):
        for done in (
            "the run ends the same way on macOS and iPhone",
            "with the new setting `cut_rows` off nothing changes",
            "the `cut_rows` setting is off by default",
            "the environment variable CUT_ROWS_DIR names the folder",
            "for the input `a=1` the row holds 1",
            "the cut row prints `row_cut`",
            "each entry keeps its source, src = the report it came from",
        ):
            with self.subTest(done):
                self.check(done, 0)

    def test_an_output_with_an_operator_is_still_design(self):
        self.check("the run returns `rows >= 3`")

    def test_spec_findings_alone_are_no_card(self):
        entry_cards.add_spec_findings(str(self.feature), "L8", ["store.py: drop row 2"])
        self.task(1, "L8: count", "a cut run calls count_rows")
        self.assertEqual(self.problems(), [])

    def test_the_lines_below_the_first_done_line_count_too(self):
        self.check("rows stay\nC2: the limit is >= 3")

    def test_a_suggestion_line_may_name_the_design(self):
        self.check("rows 1 and 2 stay\nSuggestion: keep_rows with a limit >= 3", 0)

    def test_an_entry_without_a_card_is_not_checked(self):
        self.task(1, "L8: count", "count_rows gives >= 3")
        self.assertEqual(self.problems(), [])

    def test_the_stage_check_reports_it(self):
        self.card()
        self.task(1, "L7: keep the rows", "a cut run calls keep_rows")
        (self.feature / "TASKS.md").write_text("# f\n\n## Tasks\n- task-1 L7: keep the rows - review: task\n", encoding="utf-8")
        _, probs = plan_check_stage.check_stage(str(self.feature), self.root)
        self.assertTrue(any(p.startswith("done-design:") for p in probs), probs)


class EntryChainTest(PlanEntriesTest):
    def test_two_loose_tasks_of_one_entry_are_a_warning(self):
        self.setting(entry_session=True)
        self.task(1, "L7: keep the rows")
        self.task(2, "L7: show the rows")
        self.task(3, "L8: count")
        self.assertEqual([p.split()[:2] for p in self.problems()], [["entry-split:", "L7"]])
        self.assertEqual(errors_of(self.problems()), [])

    def test_a_chain_passes_and_so_does_a_project_without_shared_sessions(self):
        self.setting(entry_session=True)
        self.task(1, "L7: keep the rows")
        self.task(2, "L7: show the rows", depends=["task-1"])
        self.assertEqual(self.problems(), [])
        self.ents[1]["depends"] = []
        self.setting()
        self.assertEqual(self.problems(), [])


class ResearchEntryTest(PlanEntriesTest):
    def setUp(self):
        super().setUp()
        self.card("Status: research\n\n" + CARD)

    def test_a_research_entry_needs_a_research_task(self):
        self.task(1, "L7: keep the rows")
        self.assertEqual([p.split()[0] for p in self.problems()], ["entry-research:"])

    def test_its_design_task_waits_for_the_facts(self):
        self.task(1, "L7: why a cut loses rows", head="Type: research\n")
        self.task(2, "L7: keep the rows")
        self.assertIn("task-2 designs L7 without its facts", self.problems()[0])
        self.ents[1]["depends"] = ["task-1"]
        self.assertEqual(self.problems(), [])

    def test_the_research_of_an_earlier_phase_counts(self):
        self.task(1, "L7: why a cut loses rows", head="Type: research\n", stage="phases/01-facts")
        self.ents = []
        self.task(1, "L7: keep the rows", stage="phases/02-build")
        self.assertEqual(self.problems("phases/02-build"), [])


class SpecFindingTest(PlanEntriesTest):
    """An examiner proves that the card of L7 asks for the wrong thing: the card changes, and only L7 is planned again."""

    def setUp(self):
        super().setUp()
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1", "ORCH_NO_INDEX": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.setting(fix_class_check=False)
        self.card()
        self.card(CARD, "L8")
        self.task(1, "L7: keep the rows")
        self.task(2, "L8: count")
        finding = {"severity": "high", "how": "ran", "scope": "entry", "new": True, "kind": "spec", "text": "store.py: a cut in row 2 must drop row 2"}
        block = json.dumps({"verdict": "FIXES", "examination": {"status": "partly met", "findings": [finding], "unchecked": []}})
        body = f"VERDICT: FIXES\n```json status\n{block}\n```\n"
        events = []
        for entry, text in (("L7", body), ("L8", body.replace('"high"', '"low"').replace("partly met", "met").replace("FIXES", "CLEAN"))):
            step = f"audit-exam-{entry}"
            d = {"task": step, "role": "examiner"}
            verdict, _, _ = intake_report(self.root, "f", str(self.feature), d, text, "FIXES" if entry == "L7" else "CLEAN", "report line", [])
            events.append({"ev": "report", "task": step, "verdict": verdict})
        (self.feature / "orch.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")

    def fix_plan_problems(self, *titles):
        rows = ["- task-1 L7: keep the rows - review: task", "- task-2 L8: count - review: task"]
        for n, title in enumerate(titles, 3):
            self.task(n, title, head="Origin: fix-plan\n")
            rows.append(f"- task-{n} {title} - review: task")
        (self.feature / "TASKS.md").write_text("# f\n\n## Tasks\n" + "\n".join(rows) + "\n", encoding="utf-8")
        evs = read_jsonl(str(self.feature / "orch.jsonl"))
        evs.append({"ev": "dispatch", "id": "a1", "task": "fix-plan-1", "known": ["task-1", "task-2"], "class_asked": True})
        return plan_start_gate.fix_round_problems(str(self.feature), evs, "fix-plan-1")

    def test_the_finding_goes_to_the_card_of_its_entry_only(self):
        self.assertIn("## Spec findings\n- store.py: a cut in row 2 must drop row 2", entry_cards.read_card(str(self.feature), "L7"))
        self.assertEqual(entry_cards.read_card(str(self.feature), "L8"), CARD)

    def test_the_fix_plan_brief_replans_that_entry_only(self):
        a = argparse.Namespace(dir=self.root, stage="f")
        prompt = audit_fix_plan.fix_step(a, [], "fix-plan-1", [], "the audits found items.", "fix-plan-1", "why")["prompt"]
        self.assertIn("a cut in row 2 must drop row 2", prompt)
        self.assertIn("replan that entry only", prompt)
        self.assertIn("Skip the report section `## Outside the entries (not blocking)`", prompt)

    def test_a_plan_for_the_failed_entry_passes(self):
        self.assertEqual(self.fix_plan_problems("L7: drop the cut row"), [])

    def test_a_plan_that_leaves_it_out_or_touches_a_met_entry_is_refused(self):
        probs = self.fix_plan_problems("L8: count again")
        self.assertEqual(len(probs), 2, probs)
        self.assertIn("the examiner failed L7", probs[0])
        self.assertIn("replan only L7", probs[1])

    def test_a_later_round_is_not_held_to_the_examiners(self):
        with open(self.feature / "orch.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"ev": "report", "task": "audit-exam-L7-2", "verdict": "CLEAN"}) + "\n")
        self.assertEqual(self.fix_plan_problems("L8: a new alert"), [])


if __name__ == "__main__":
    unittest.main()
