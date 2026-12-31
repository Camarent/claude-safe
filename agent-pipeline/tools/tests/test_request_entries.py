"""A feature that starts from a prompt file gets its entries from the request, so the entry text in the briefs and the examiners run for it too."""

import argparse
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, cli_feature, examiner, plan_run, request_entries
from pipeline.backlog_file import parse_line
from pipeline.entry_cards import entries_of_text, folder_entries, task_entries

L7 = "- L7 2026-12-30 [bug] a cut run loses its rows | done: a cut run keeps every row | src: docs/a.md | from: demo"
L8 = "- L8 2026-12-30 [change] the total is wrong | done: the total counts each row | from: demo"
HELD = "- L9 2026-12-30 [bug] waits for a key | done: the key works | from: demo | blocked: no key yet"
PROSE = "# Build the side panel | fast\n\nThe panel opens on a click and keeps its width.\n"


class RequestEntriesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1", "ORCH_NO_INDEX": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.root = tmp.name
        self.folder = os.path.join(self.root, ".work", "f")
        self.setting()

    def setting(self, **values):
        Path(self.root, "pipeline.json").write_text(json.dumps(values), encoding="utf-8")

    def ensure(self, goal):
        return request_entries.ensure(self.root, "f", self.folder, goal, today="2026-12-31")

    def file_text(self):
        path = Path(request_entries.entries_path(self.folder))
        return path.read_text(encoding="utf-8") if path.exists() else None

    def entry_lines(self):
        return [line for line in (self.file_text() or "").splitlines() if parse_line(line)]

    def test_entry_lines_of_the_request_are_kept_unchanged_in_its_order(self):
        goal = f"Close these entries.\n\n  {L8}\n* {L7[2:]}\n{L8}\n{HELD}\nnot an entry | done: x\n"
        self.assertEqual([e.id for e in self.ensure(goal)], ["L8", "L7"])
        self.assertEqual(self.entry_lines(), [L8, L7])

    def test_a_request_without_entry_lines_gives_one_entry_that_names_the_stored_request(self):
        (entry,) = self.ensure(PROSE)
        self.assertEqual((entry.id, entry.kind, entry.date), ("L0", "feature", "2026-12-31"))
        self.assertEqual(entry.problem, "Build the side panel / fast")
        self.assertEqual(entry.src, (".work/f/request.md",))
        self.assertEqual(entry.origin, os.path.basename(self.root))
        self.assertEqual([parse_line(line) for line in self.entry_lines()], [entry])

    def test_a_request_without_a_line_of_text_gives_the_named_request(self):
        (entry,) = self.ensure("###\n")
        self.assertEqual(entry.problem, "the request of feature f")
        self.assertEqual(folder_entries(self.folder), [entry])

    def test_a_file_of_the_backlog_loop_is_never_rewritten(self):
        path = Path(request_entries.entries_path(self.folder))
        path.parent.mkdir(parents=True)
        path.write_text(f"{L7}\n", encoding="utf-8")
        self.assertEqual(self.ensure(PROSE), [])
        self.assertEqual(self.file_text(), f"{L7}\n")

    def test_a_changed_request_refreshes_the_file_it_gave_and_the_same_request_leaves_it(self):
        self.ensure(f"{L7}\n")
        self.assertEqual([e.id for e in self.ensure(f"{L8}\n")], ["L8"])
        self.assertEqual(self.entry_lines(), [L8])
        before = self.file_text()
        self.assertEqual(request_entries.ensure(self.root, "f", self.folder, f"{L8}\n", today="2027-01-05"), [])
        self.assertEqual(self.file_text(), before)

    def test_an_entry_line_in_a_prose_request_leaves_an_entry_for_the_rest(self):
        entries = self.ensure(f"{L7}\n{PROSE}")
        self.assertEqual([e.id for e in entries], ["L7", "L0"])
        self.assertEqual(entries[1].problem, "Build the side panel / fast")
        self.assertIn("outside the entries listed", entries[1].done)

    def test_the_text_that_counts_as_a_request_of_its_own_is_a_setting_and_a_held_entry_is_no_text(self):
        self.assertEqual([e.id for e in self.ensure(f"Close it.\n{L7}\n{HELD}\n")], ["L7"])
        self.setting(request_rest_min_chars=5)
        self.assertEqual([e.id for e in self.ensure(f"Close it now.\n{L7}\n{HELD}\n")], ["L7", "L0"])

    def test_the_plan_of_one_phase_is_not_told_to_plan_every_entry(self):
        self.ensure(f"{L7}\n{L8}\n")
        a = argparse.Namespace(dir=self.root, feature="f", stage="f")
        phase = {"dir": "01-x", "goal": "close L7", "paths": ["a"], "done_when": "true", "name": "x"}
        prompt = cli_feature.plan_prompt(a, phase)
        self.assertNotIn("Plan every entry", prompt)
        self.assertIn("Plan only the entries that the goal of this phase covers", prompt)
        self.assertIn("L7, L8", prompt)
        self.assertIn("Plan every entry", request_entries.planner_rules(self.root, self.folder))

    def test_an_id_like_word_in_a_title_that_is_no_entry_does_not_count(self):
        self.ensure(f"{L7}\n")
        entries = folder_entries(self.folder)
        self.assertEqual(entries_of_text(entries, "# task-1: fill the L2 cache\n"), entries)
        self.assertEqual(entries_of_text(entries, "# task-1: x\nEntry: L2\n"), [])
        self.ensure(f"{L7}\n{L8}\n")
        entries = folder_entries(self.folder)
        self.assertEqual([e.id for e in entries_of_text(entries, "# task-1: L8 fill the L2 cache\n")], ["L8"])
        self.assertEqual(entries_of_text(entries, "# task-1: fill the L2 cache\n"), [])

    def test_an_empty_request_and_the_setting_off_write_nothing(self):
        self.assertEqual(self.ensure(" \n"), [])
        self.setting(request_entries=False)
        self.assertEqual(self.ensure(PROSE), [])
        self.assertIsNone(self.file_text())

    def test_each_entry_of_the_request_gets_an_examiner_in_the_last_phase(self):
        self.ensure(f"{L7}\n{L8}\n")
        a = argparse.Namespace(dir=self.root, stage="f")
        self.assertEqual([k for k, _ in examiner.examiner_kinds(a, {"entry_examiner": True})], ["audit-exam-L7", "audit-exam-L8"])

    def test_the_one_entry_of_a_prose_request_belongs_to_every_task_and_gets_one_examiner(self):
        (entry,) = self.ensure(PROSE)
        Path(self.folder, "task-1.md").write_text("# task-1: open the panel\n\nTest: x\nDone: it opens\n", encoding="utf-8")
        self.assertEqual(task_entries(self.root, "f", "task-1"), [entry])
        a = argparse.Namespace(dir=self.root, stage="f")
        self.assertEqual(examiner.examiner_kinds(a, {"entry_examiner": True}), [("audit-exam-L0", "examiner")])
        self.assertIn(".work/f/request.md", examiner.exam_prompt(a, {"branch_release": "master", "branch_work": "work"}, "audit-exam-L0", ""))

    def test_the_planner_is_told_to_name_the_entry_of_each_task_only_when_there_are_two(self):
        self.ensure(PROSE)
        self.assertEqual(request_entries.planner_rules(self.root, self.folder), "")
        os.remove(request_entries.entries_path(self.folder))
        self.ensure(f"{L7}\n{L8}\n")
        rules = request_entries.planner_rules(self.root, self.folder)
        self.assertIn("L7, L8", rules)
        self.assertIn(".work/f/feedback/entries.md", rules)
        self.assertIn("in the title of each task", rules)


class PlanRunWritesEntriesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1", "ORCH_NO_INDEX": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.root = tmp.name
        Path(self.root, "pipeline.json").write_text("{}", encoding="utf-8")
        self.prompt = Path(self.root, "p")
        self.seen = []

    def session(self, args, cwd, **options):
        self.seen.append((args[args.index("--agent") + 1], args[-1]))
        return {**dict.fromkeys(claude.SUMS, 0), "cost_usd": 0.1, "error": False, "result": "VERDICT: DONE"}

    def plan(self, goal, dry_run=False):
        self.prompt.write_text(goal, encoding="utf-8")
        a = argparse.Namespace(
            dir=self.root, stage="f", feature="f", session=self.session, usage="", prompt_file=str(self.prompt), dry_run=dry_run, model="sonnet"
        )
        with (
            mock.patch.object(plan_run, "code_context", return_value=""),
            mock.patch.object(plan_run, "check_now", return_value=(1, [])),
            mock.patch.object(plan_run, "testrun_problems", return_value=[]),
            mock.patch.object(plan_run, "review_plan", return_value=(1, [], [])),
            mock.patch("builtins.print"),
        ):
            return plan_run.run(a)

    def test_a_plan_run_from_a_prompt_file_writes_the_entries_before_the_architect_and_starts_no_probe(self):
        self.assertEqual(self.plan(f"Close them.\n{L7}\n{L8}\n"), 0)
        self.assertEqual([e.id for e in folder_entries(os.path.join(self.root, ".work", "f"))], ["L7", "L8"])
        self.assertEqual([agent for agent, _ in self.seen], ["architect"])  # the probe is off by default
        self.assertIn("The request holds the entries L7, L8", self.seen[0][1])

    def test_a_dry_run_writes_nothing(self):
        self.assertEqual(self.plan(PROSE, dry_run=True), 0)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".work", "f", "feedback")))


if __name__ == "__main__":
    unittest.main()
