"""The planner's pack and the size advice: capped, built without a model, its rules from the source the checks print."""

import os
import subprocess
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_brief_rules, plan_pack, plan_shape, report_write
from pipeline.configuration import ENV_NO_CONTEXT
from pipeline.configuration.plan_tool import KIND_RULES, PLAN_PACK_FILE, PLAN_PACK_MAX_CHARS, REFUSAL_RULES, REPORT_ESCALATE_EXAMPLE, REPORT_EXAMPLE
from pipeline.configuration.verdicts import ARCHITECT
from tests.support.tmpdirs import tracked_mkdtemp

CFG = {"max_tasks": 30, "phase_size": 20, "gates": [{"name": "g", "cmd": "make check"}], "affected_test_cmd": {"t/*": "run {files}"}}
OUTLINE = "3  function  load\n9  function  save\n"


class PackTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        Path(self.d, "src").mkdir()
        Path(self.d, "src", "store.py").write_text("".join(f"line {n}\n" for n in range(1, 61)), encoding="utf-8")
        for args in (["init", "-q"], ["add", "-A"]):
            subprocess.run(["git", "-C", self.d, *args], check=True)
        self.asked = []

    def ask(self, _repo, *args):
        self.asked.append(args)
        return "src/store.py:3 def load\n" if args[1] == "symbols" else ""

    def test_it_holds_the_rules_the_facts_and_the_code_the_request_names(self):
        text = plan_pack.build(CFG, self.d, "Fix `load` in store.py, see src/store.py:30 and gone.py", 0, self.ask)
        for rule in (*KIND_RULES.values(), *REFUSAL_RULES.values()):
            self.assertIn(rule, text)
        for part in ("`make check`", "`t/*` runs with `run {files}`", "- src/store.py (60 lines)", "30\tline 30", "- `load`: src/store.py:3 def load"):
            self.assertIn(part, text)
        self.assertNotIn("30\tline 30", plan_pack.build(CFG, self.d, "Fix store.py", 0, self.ask))
        self.assertIn(("nav", "outline", "src/store.py"), self.asked)

    def test_its_report_examples_are_accepted_by_the_report_command(self):
        text = plan_pack.build(CFG, self.d, "goal", 0, self.ask)
        for example, verdict in ((REPORT_EXAMPLE, "DONE"), (REPORT_ESCALATE_EXAMPLE, "ESCALATE")):
            self.assertIn(example, text)
            self.assertIn(f"VERDICT: {verdict}", report_write.task_report(example, ARCHITECT, "plan"))

    def test_a_fact_the_project_does_not_name_reads_not_stated(self):
        text = plan_pack.build(CFG, self.d, "goal", 0, self.ask)
        self.assertIn("- The pipeline runs after each task: `make check`. No Test line runs it.\n", text)
        self.assertIn("- The pipeline runs at each merge: not stated\n- The pipeline runs once at the end: not stated\n", text)
        text = plan_pack.build({"max_tasks": 30, "phase_size": 20}, self.d, "goal", 0, self.ask)
        self.assertEqual(text.count(": not stated"), 4)
        self.assertIn("- The command that runs a test file: not stated", text)

    def test_no_machine_path_is_shown(self):
        homes = ["/" + "home/someone", os.path.expanduser("~")]
        cmds = [f"{self.d}/tools/check.sh {self.d} {self.d}-other", *(f"{home}/bin/tool --all" for home in homes)]
        text = plan_pack.build({**CFG, "gates": [{"name": "g", "cmd": cmd} for cmd in cmds]}, self.d, "goal", 0, self.ask)
        self.assertIn("`tools/check.sh . ", text)
        self.assertNotIn(".-other", text)  # a folder whose name only starts like the checkout is another one
        self.assertIn("-other`, `~/bin/tool --all`, `~/bin/tool --all`", text)
        for home in homes:
            self.assertNotIn(home, text)

    def test_it_is_capped_and_the_rules_stay(self):
        goal = " ".join(f"src/store.py:{n}" for n in range(1, 60)) * 2
        with mock.patch.object(plan_pack, "PLAN_PACK_SLICE_LINES", 400):
            text = plan_pack.build(CFG, self.d, goal, 0, self.ask)
        self.assertLess(len(text), PLAN_PACK_MAX_CHARS + 2000)
        self.assertIn(plan_brief_rules.check_rules().strip(), text)

    def test_a_credential_in_a_shown_line_is_taken_out(self):
        token = "ghp_" + "a1B2" * 9
        Path(self.d, "src", "store.py").write_text(f"KEY = '{token}'\n", encoding="utf-8")
        text = plan_pack.build(CFG, self.d, "Fix src/store.py:1", 0, self.ask)
        self.assertIn("src/store.py:1\n```", text)
        self.assertNotIn(token, text)

    def test_named_files_are_tracked_ones_with_their_cited_lines(self):
        found = plan_pack.named_files("a.py and b/c.py:7 and x/d.py, c.py:9", ["a.py", "b/c.py", "x/a.py"])
        self.assertEqual(found, {"a.py": [], "b/c.py": [7, 9]})

    def test_it_is_written_to_the_stage_folder_and_the_brief_names_it(self):
        a = SimpleNamespace(dir=self.d, feature="f")
        with mock.patch.dict(os.environ, {ENV_NO_CONTEXT: "1"}):
            said = plan_pack.write(a, "Fix src/store.py", "f/phases/01-x", self.ask)
        self.assertIn(f".work/f/phases/01-x/{PLAN_PACK_FILE}", said)
        self.assertIn("reading the source of the pipeline is not needed", said)
        self.assertIn("## Rules", Path(self.d, ".work/f/phases/01-x", PLAN_PACK_FILE).read_text(encoding="utf-8"))
        self.assertEqual(self.asked, [])  # no lookups where the planner has no context

    def test_a_pack_that_cannot_be_made_stops_nothing(self):
        with mock.patch.object(plan_pack, "build", side_effect=OSError("x")), mock.patch.object(plan_pack, "swallowed") as told:
            self.assertEqual(plan_pack.write(SimpleNamespace(dir=self.d, feature="f"), "g", "f"), "")
        told.assert_called_once()


class ShapeTest(unittest.TestCase):
    def test_entries_give_the_estimate_else_the_named_files(self):
        self.assertEqual(plan_shape.estimate(10, 99)[0], 24)
        self.assertEqual(plan_shape.estimate(1, 4)[0], 6)
        self.assertEqual(plan_shape.estimate(1, 0), (0, ""))

    def test_the_advice_speaks_for_a_shape_and_says_what_counts(self):
        big, small, none = (plan_shape.advice(CFG, n, f) for n, f in ((10, 0), (3, 0), (0, 0)))
        self.assertIn("about 24 tasks", big)
        self.assertIn("speaks for phases", big)
        self.assertIn("speaks for one stage", small)
        self.assertIn("No size estimate", none)
        for text in (big, small, none):
            self.assertIn("at most 20 tasks (phase_size), a phase for at most 30 (max_tasks)", text)
            self.assertIn("a manual step (`ops-N`) does not", text)
            self.assertIn("A finished plan that is over a limit is kept", text)


if __name__ == "__main__":
    unittest.main()
