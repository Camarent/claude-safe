"""The probe before the plan: one session per entry writes its card, a script marks what was not proved, and every later brief carries the card."""

import argparse
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_fix_plan, audit_format, claude, cli_feature, entry_probe, plan_run
from pipeline.briefs import prompt_for
from pipeline.ctx import Ctx
from pipeline.entry_cards import add_spec_findings, card_sections, entries_text, folder_entries, is_research, without_section
from pipeline.run import Run
from pipeline.util import read_jsonl

L7 = "- L7 2026-12-30 [bug] a cut run loses its rows | done: a cut run keeps every row | from: demo"
L8 = "- L8 2026-12-30 [nit] a long line | done: the line is short | from: demo"
CARD = """## Intent
Keep the rows.

## Reproduction
- python3 -I -: 1 row of 3 [ran]

## Scenarios
- a cut after row 2: rows 1 and 2 stay

## Seams
- report.py read_rows drops an open row
- close.py counts the rows

## Finish phase
- close.py reads the rows of the last phase [ran]

## Decisions
- keep the open row, it holds data [ran]
- flush after each row
"""


class EntryProbeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1", "ORCH_NO_INDEX": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.root = tmp.name
        self.folder = Path(self.root, ".work", "f")
        (self.folder / "feedback").mkdir(parents=True)
        (self.folder / "feedback" / "entries.md").write_text(f"{L7}\n{L8}\n", encoding="utf-8")
        self.setting()
        self.prompt = Path(self.root, "p")
        self.prompt.write_text("close the entries", encoding="utf-8")
        self.seen = []
        self.reply = CARD
        self.error = False

    def setting(self, **values):
        Path(self.root, "pipeline.json").write_text(json.dumps({"entry_probe": True, **values}), encoding="utf-8")  # off by default

    def session(self, args, cwd, **options):
        self.seen.append((args[args.index("--agent") + 1], args))
        probe = self.seen[-1][0] == "examiner"
        done = {"error": probe and self.error, "result": self.reply if probe else "VERDICT: DONE"}
        return {**dict.fromkeys(claude.SUMS, 0), "cost_usd": 0.4, **done}

    def args(self, **values):
        return argparse.Namespace(dir=self.root, stage="f", feature="f", session=self.session, usage="", **values)

    def probe(self):
        a = self.args()
        entry_probe.probe_entries(a, Ctx(Run(stage="f", dir=self.root, session=self.session)))

    def card(self):
        path = self.folder / "cards" / "L7.md"
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def test_the_probe_runs_before_the_architect_and_its_card_reaches_the_plan(self):
        with (
            mock.patch.object(plan_run, "code_context", return_value=""),
            mock.patch.object(plan_run, "check_now", return_value=(1, [])),
            mock.patch.object(plan_run, "testrun_problems", return_value=[]),
            mock.patch.object(plan_run, "review_plan", return_value=(1, [], [])),
            mock.patch("builtins.print"),
        ):
            self.assertEqual(plan_run.run(self.args(prompt_file=str(self.prompt), dry_run=False, model="sonnet")), 0)
        self.assertEqual([agent for agent, _ in self.seen], ["examiner", "architect"])
        probe, plan = (args[-1] for _, args in self.seen)
        self.assertIn(L7, probe)
        self.assertIn('"Finish phase": ', probe)
        self.assertIn(".work/f/cards", plan)
        self.assertIn("One entry is one task", plan)

    def test_the_session_has_a_turn_cap_and_the_probe_model(self):
        self.probe()
        args = self.seen[0][1]
        self.assertEqual((args[args.index("--model") + 1], claude.max_turns_of(args)), ("sonnet", 80))
        self.assertIn("cut after 80 turns", args[args.index("--append-system-prompt") + 1])
        self.assertIn("turn_warning.py 60 80", args[args.index("--settings") + 1])

    def test_a_project_sets_the_cap_and_a_removed_budget_key_does_nothing(self):
        self.setting(probe_max_turns=9, probe_max_budget_usd=1.5)
        self.probe()
        args = self.seen[0][1]
        self.assertEqual(claude.max_turns_of(args), 9)
        self.assertNotIn("--max-budget-usd", args)

    def test_each_decision_is_run_or_marked_not_checked(self):
        self.probe()
        self.assertIn("- keep the open row, it holds data [ran]\n- flush after each row [not checked]", self.card())
        self.assertIn("- report.py read_rows drops an open row\n", self.card())

    def test_a_card_that_skips_the_finish_phase_says_so(self):
        self.reply = CARD.replace("## Finish phase\n- close.py reads the rows of the last phase [ran]\n\n", "")
        self.probe()
        self.assertIn("## Finish phase\n- the probe did not walk the finish phase [not checked]", self.card())

    def test_words_around_the_card_are_dropped_and_the_research_line_stays(self):
        self.reply = "Here it is.\nStatus: research\n\n" + CARD + '\n```json status\n{"verdict": "DONE"}\n```\n'
        self.probe()
        self.assertTrue(self.card().startswith("Status: research\n\n## Intent"))
        self.assertNotIn("json status", self.card())

    def test_no_reproduction_or_a_failed_session_is_no_card(self):
        self.error = True
        self.probe()
        self.reply, self.error = CARD.replace("## Reproduction", "## Notes"), False
        self.probe()
        self.assertEqual((len(self.seen), self.card()), (2, ""))
        self.assertEqual(entry_probe.card_rules(self.root, str(self.folder)), "")

    def test_a_heading_with_a_suffix_a_number_or_markup_is_still_a_section(self):
        self.reply = (
            CARD.replace("## Scenarios", "## Scenarios (runnable in scratch/x.py)").replace("## Seams", "### **Seams:**").replace("## Repro", "## 2. Repro")
        )
        self.reply = "**Status: research**\n\n" + self.reply
        self.probe()
        self.assertTrue(is_research(self.card()))
        self.assertEqual(
            [name for name in card_sections(self.card()) if name in ("Reproduction", "Scenarios", "Seams")], ["Reproduction", "Scenarios", "Seams"]
        )
        shown = entries_text(str(self.folder), folder_entries(str(self.folder)), hidden=("Scenarios",))
        self.assertNotIn("rows 1 and 2 stay", shown)
        self.assertNotIn("scratch/x.py", shown)
        self.assertIn("report.py read_rows", shown)

    def test_a_hidden_section_stays_hidden_in_a_card_a_person_edited(self):
        self.assertNotIn("a secret", without_section("## Scenarios (mine)\n- a secret\n\n## Seams\n- x\n", "Scenarios"))

    def test_a_reply_that_is_no_card_is_told_kept_and_not_paid_for_again(self):
        self.reply = CARD.replace("## Seams", "## Notes")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.probe()
            self.probe()
        self.assertEqual((len(self.seen), self.card()), (1, ""))
        kept = self.folder / "tmp" / "probe-L7-reply.md"
        self.assertIn("probe of L7 gave no card", err.getvalue())
        self.assertIn(str(kept), err.getvalue())
        kept.write_text(CARD, encoding="utf-8")
        self.probe()
        self.assertEqual(len(self.seen), 1)
        self.assertIn("## Seams", self.card())

    def test_a_card_of_spec_findings_alone_is_probed_and_keeps_them(self):
        add_spec_findings(str(self.folder), "L7", ["store.py: drop row 2"])
        self.assertEqual(entry_probe.card_rules(self.root, str(self.folder)), "")
        self.probe()
        self.assertEqual(len(self.seen), 1)
        self.assertIn("## Seams", self.card())
        self.assertIn("## Spec findings\n- store.py: drop row 2", self.card())

    def test_a_card_is_kept_on_a_new_plan_run_and_small_kinds_get_none(self):
        self.probe()
        self.probe()
        self.assertEqual(len(self.seen), 1)
        self.assertEqual([p.name for p in (self.folder / "cards").iterdir()], ["L7.md"])

    def test_the_setting_turns_it_off(self):
        self.setting(entry_probe=False)
        self.probe()
        self.assertEqual(self.seen, [])

    def test_it_is_off_by_default(self):
        Path(self.root, "pipeline.json").write_text("{}", encoding="utf-8")
        self.probe()
        self.assertEqual(self.seen, [])

    def test_its_cost_and_its_seams_are_recorded(self):
        self.probe()
        rows = read_jsonl(str(self.folder / "metrics.jsonl"))
        self.assertEqual([(r["id"], r["cost_usd"]) for r in rows if r["ev"] == "session"], [("probe-L7", 0.4)])
        self.assertEqual([(r["entry"], r["seams"]) for r in rows if r["ev"] == "probe"], [("L7", 2)])

    def test_every_later_brief_carries_the_card(self):
        self.probe()
        (self.folder / "TASKS.md").write_text("# f\n\n## Tasks\n- task-1 L7: keep the rows - review: task\n", encoding="utf-8")
        (self.folder / "task-1.md").write_text("# task-1: L7: keep the rows\n\nTest: x\nDone: y\n", encoding="utf-8")
        a = self.args()
        seam = "report.py read_rows drops an open row"
        self.assertIn(seam, prompt_for(a, {"id": "task-1"}, "dev", "", "a1"))
        self.assertIn(seam, prompt_for(a, {"id": "task-1"}, "reviewer", "", "a1"))
        self.assertIn(seam, audit_fix_plan.fix_step(a, [], "fix-plan-1", [], "x", "fix-plan-1", "why")["prompt"])
        self.assertIn(seam, audit_format._entries_clause(a))
        phase = {"dir": "01-a", "name": "a", "goal": "g", "paths": [], "done_when": "true", "depends": []}
        with mock.patch.object(cli_feature, "ctx_sentence", return_value=""), mock.patch.object(cli_feature, "carried_sentence", return_value=""):
            self.assertIn(".work/f/cards", cli_feature.plan_prompt(a, phase))


if __name__ == "__main__":
    unittest.main()
