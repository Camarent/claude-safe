"""The backlog-loop notification text: batch cost, the self-fed chain, the end and skip messages and the cut to the limit."""

import dataclasses
import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import backlog_message
from pipeline.backlog_file import Entry
from pipeline.backlog_state import HistoryRow
from pipeline.configuration import EV_FIXER_RUN, METRICS_LOG
from tests.support.tmpdirs import tracked_mkdtemp

PAUSE = "cs-backlog pause"
LIMIT = 4096


def entry(entry_id: str, problem: str, origin: str = "proj-batch-0", blocked: str | None = None) -> Entry:
    return Entry(id=entry_id, date="2026-01-01", kind="bug", problem=problem, done="fixed", src=(), origin=origin, blocked=blocked)


def row(batch: str, self_fed: int, cost: float) -> HistoryRow:
    return HistoryRow(batch=batch, result="synced", ids=(), self_fed=self_fed, cost=cost, chain_cost=cost)


def write_metrics(folder: Path, rows: list[dict]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / METRICS_LOG).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


def end_of(**changes) -> backlog_message.BatchEnd:
    base = backlog_message.BatchEnd(
        batch="backlog-auto-1",
        project="proj",
        seconds=0.0,
        result="synced",
        failure=None,
        outcomes=(),
        filed=(),
        self_fed=0,
        chain_cost=0.0,
        run_cost=0.0,
        stale=(),
        unparsed=0,
        pause_command=PAUSE,
    )
    return dataclasses.replace(base, **changes)


class BatchCostTest(unittest.TestCase):
    def setUp(self):
        self.batch_dir = Path(tracked_mkdtemp())

    def test_sums_session_and_fixer_run_costs_over_every_metrics_file(self):
        write_metrics(self.batch_dir / "stage-a", [{"ev": "session", "cost_usd": 1.0}, {"ev": "other", "cost_usd": 9.0}])
        write_metrics(self.batch_dir / "deep" / "stage-b", [{"ev": "session", "cost_usd": 0.5}, {"ev": EV_FIXER_RUN, "cost_usd": 0.25}])
        self.assertAlmostEqual(backlog_message.batch_cost(self.batch_dir), 1.75)

    def test_missing_files_and_costs_count_as_zero(self):
        self.assertEqual(backlog_message.batch_cost(self.batch_dir), 0)
        write_metrics(self.batch_dir / "stage-a", [{"ev": "session", "cost_usd": None}, {"ev": EV_FIXER_RUN}])
        self.assertEqual(backlog_message.batch_cost(self.batch_dir), 0)


PROJECT = "proj"


class SelfFedTest(unittest.TestCase):
    def test_first_batch_on_earlier_batches_is_one(self):
        self.assertEqual(backlog_message.self_fed(PROJECT, ["proj@backlog-auto-1"], [row("backlog-auto-1", 0, 1.0)]), 1)

    def test_previous_value_plus_one_when_every_origin_is_in_history(self):
        history = [row("b1", 0, 1.0), row("b2", 1, 1.0), row("b3", 2, 1.0)]
        self.assertEqual(backlog_message.self_fed(PROJECT, ["proj@b2", "proj@b3"], history), 3)

    def test_entry_from_outside_the_loop_gives_zero(self):
        history = [row("b1", 0, 1.0), row("b2", 1, 1.0)]
        self.assertEqual(backlog_message.self_fed(PROJECT, ["proj@b2", "proj"], history), 0)

    def test_other_project_at_a_history_batch_gives_zero(self):
        self.assertEqual(backlog_message.self_fed(PROJECT, ["other@b1"], [row("b1", 0, 1.0)]), 0)

    def test_bare_project_without_batch_gives_zero(self):
        self.assertEqual(backlog_message.self_fed(PROJECT, ["proj"], [row("b1", 0, 1.0)]), 0)

    def test_batch_not_in_history_gives_zero(self):
        self.assertEqual(backlog_message.self_fed(PROJECT, ["proj@b9"], [row("b1", 0, 1.0)]), 0)

    def test_no_origins_or_empty_history_gives_zero(self):
        self.assertEqual(backlog_message.self_fed(PROJECT, [], [row("b1", 0, 1.0)]), 0)
        self.assertEqual(backlog_message.self_fed(PROJECT, ["proj@b1"], []), 0)


class ChainCostTest(unittest.TestCase):
    def test_batch_outside_a_chain_costs_only_itself(self):
        self.assertEqual(backlog_message.chain_cost(3.0, [row("b1", 0, 5.0)], 0), 3.0)

    def test_value_one_adds_the_last_history_row(self):
        self.assertEqual(backlog_message.chain_cost(3.0, [row("b1", 0, 5.0)], 1), 8.0)

    def test_chain_adds_the_last_value_history_rows(self):
        history = [row("b1", 0, 5.0), row("b2", 1, 2.0)]
        self.assertEqual(backlog_message.chain_cost(3.0, history, 2), 10.0)
        self.assertEqual(backlog_message.chain_cost(3.0, history, 1), 5.0)


class EndMessageTest(unittest.TestCase):
    def setUp(self):
        self.closed = backlog_message.Outcome(
            entry("L1", "The gate `check` stayed red.\nSecond line."),
            backlog_message.CLOSED,
            "",
            ("Fix the gate",),
        )
        self.blocked = backlog_message.Outcome(entry("L2", "Lint warning in parser"), backlog_message.BLOCKED, "the fixer gave up", ())
        self.left = backlog_message.Outcome(entry("L3", "Docs typo"), backlog_message.LEFT, "not picked this batch", ())
        self.filed = entry("L4", "New follow-up item", origin="backlog-auto-1")

    def test_result_counts_ids_and_titles_are_listed(self):
        text = backlog_message.end_message(
            end_of(outcomes=(self.closed, self.blocked, self.left), filed=(self.filed,)),
            LIMIT,
        )
        self.assertIn("batch backlog-auto-1: synced", text)
        self.assertIn("Closed: 1, blocked: 1, left open: 1", text)
        self.assertIn("Closed L1: The gate check stayed red.", text)
        self.assertIn("Blocked L2: Lint warning in parser", text)
        self.assertIn("- 🆕 L4: New follow-up item", text)

    def test_summary_gives_problem_and_landed_titles_for_closed_and_why_for_left(self):
        text = backlog_message.end_message(end_of(outcomes=(self.closed, self.blocked, self.left)), LIMIT)
        self.assertEqual(text.splitlines()[3], "Landed 1 task: Fix the gate.")
        self.assertIn("Landed 1 task: Fix the gate.", text)
        self.assertIn("Landed: Fix the gate.", text)
        self.assertIn("Why: the fixer gave up.", text)
        self.assertIn("Why: not picked this batch.", text)

    def test_long_first_sentence_is_shown_whole_in_the_item_line(self):
        long_problem = "Fix the parser, " + "w" * 80 + " in the module."
        text = backlog_message.end_message(end_of(outcomes=(backlog_message.Outcome(entry("L7", long_problem), backlog_message.LEFT, "", ()),)), LIMIT)
        self.assertIn(f"Left L7: {long_problem}\n", text)

    def test_unbreakable_problem_and_reason_keep_a_whole_title_and_a_log_pointer(self):
        long_word = "w" * 300 + " in the module."
        outcomes = tuple(
            backlog_message.Outcome(entry(f"L{i}", long_word), status, long_word, ())
            for i, status in enumerate((backlog_message.CLOSED, backlog_message.BLOCKED, backlog_message.LEFT))
        )
        text = backlog_message.end_message(end_of(outcomes=outcomes, filed=(entry("L9", long_word),)), LIMIT)
        lines = text.splitlines()
        for prefix in ("✅ Closed L0: w", "⛔ Blocked L1: w", "Left L2: w", "- 🆕 L9: w"):
            self.assertTrue([line for line in lines if line.startswith(prefix) and line.endswith(" in the module.")], prefix)
        self.assertEqual(lines.count("Why: see the batch log."), 2)
        self.assertFalse([line for line in lines if line.endswith(": ")])

    def test_summary_has_no_code_marks(self):
        text = backlog_message.end_message(end_of(outcomes=(self.closed,)), LIMIT)
        self.assertNotIn("`", text)

    def test_summary_keeps_no_log_lines_of_a_failure_or_reason(self):
        log = 'gate red\n  File "x.py", line 3, in check\nTraceback (most recent call last):\n    raise SystemExit(1)'
        blocked = backlog_message.Outcome(entry("L5", "Lint warning"), backlog_message.BLOCKED, log, ())
        text = backlog_message.end_message(end_of(failure=log, outcomes=(blocked,)), LIMIT)
        self.assertIn("Failure: gate red", text)
        self.assertIn("Why: gate red.", text)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("SystemExit", text)

    def test_long_failure_is_its_first_sentence_and_the_counts_and_entries_stay(self):
        outcomes = (self.closed, self.left)
        text = backlog_message.end_message(end_of(failure="Gate red. " + "x" * 5000, outcomes=outcomes), LIMIT)
        self.assertLessEqual(len(text), LIMIT)
        self.assertIn("Failure: Gate red.", text)
        self.assertNotIn("x" * 10, text)
        self.assertIn("Closed: 1, blocked: 0, left open: 1", text)
        self.assertIn("Closed L1: The gate check stayed red.", text)

    def test_unbreakable_long_failure_is_replaced_by_a_log_pointer_and_the_counts_and_entries_stay(self):
        outcomes = (self.closed, self.left)
        text = backlog_message.end_message(end_of(failure="x" * 5000, outcomes=outcomes), LIMIT)
        self.assertLessEqual(len(text), LIMIT)
        self.assertNotIn("x" * 10, text)
        self.assertIn("Failure: see the batch log.", text)
        self.assertIn("Closed: 1, blocked: 0, left open: 1", text)
        self.assertIn("Closed L1: The gate check stayed red.", text)

    def test_give_up_block_names_the_failure_once_and_drops_the_finished_batch_lines(self):
        text = backlog_message.end_message(
            end_of(
                result="giving_up",
                failure="gate red after two retries",
                self_fed=3,
                chain_cost=4.5,
                run_cost=1.25,
                stale=("agents/x.md",),
                unparsed=2,
            ),
            LIMIT,
        )
        self.assertIn("Failure: gate red after two retries.", text.split("\n"))
        self.assertIn("Closed: 0, blocked: 0, left open: 0", text)
        self.assertNotIn("Self-fed", text)
        self.assertNotIn("Stale files", text)
        self.assertNotIn("Unparsed lines", text)
        self.assertIn(backlog_message.BACKLOG_GIVE_UP_DECISION, text)

    def test_many_long_landed_titles_fall_back_to_a_count_and_keep_counts_and_entries(self):
        outcomes = tuple(backlog_message.Outcome(entry(f"L{i}", f"Problem {i}"), backlog_message.CLOSED, "", (f"Fix item {i} " + "w" * 80,)) for i in range(40))
        text = backlog_message.end_message(end_of(outcomes=outcomes), LIMIT)
        lines = text.splitlines()
        self.assertLessEqual(len(text), LIMIT)
        self.assertEqual(lines[3], "Landed 40 tasks.")
        self.assertEqual(lines[4], "Closed: 40, blocked: 0, left open: 0")
        self.assertIn("✅ Closed L0: Problem 0", text)
        self.assertRegex(text, r"\.\.\. \d+ more lines left out")
        self.assertNotIn("Landed 40 tasks: ", text)

    def test_over_limit_cuts_body_at_a_line_end_and_keeps_result_cost_and_pause(self):
        outcomes = tuple(backlog_message.Outcome(entry(f"L{i}", f"Problem number {i}"), backlog_message.LEFT, "waiting", ()) for i in range(200))
        text = backlog_message.end_message(end_of(outcomes=outcomes, run_cost=2.0), 600)
        self.assertLessEqual(len(text), 600)
        self.assertIn("batch backlog-auto-1: synced", text)
        self.assertIn("Run cost $2.00 (list-price estimate)", text)
        self.assertIn(f"Pause: {PAUSE}", text)
        self.assertRegex(text, r"\.\.\. \d+ more lines left out")
        self.assertTrue(text.splitlines()[-2].startswith("Self-fed:"))


TOKEN = "123456789:" + "AAbbCCdd" * 4
SECRET_URL = f"https://api.telegram.org/bot{TOKEN}/sendMessage"


class GiveUpMessageTest(unittest.TestCase):
    def give_up(self, **changes) -> str:
        base = {
            "result": "giving_up",
            "step": "driver",
            "root_cause": "driver exit 1\nTraceback: ignored\n",
            "built": (("01-pipeline", 3), ("02-speed", 2)),
            "report": "/work/backlog-auto-1/BLOCKED.md",
        }
        base.update(changes)
        return backlog_message.end_message(end_of(**base), LIMIT)

    def test_prompt_block_names_repo_batch_step_root_cause_built_decision_and_report(self):
        text = self.give_up()

        self.assertEqual(
            text.split("\n"),
            [
                "⛔ proj batch backlog-auto-1: giving_up",
                "Repo: proj",
                "Batch: backlog-auto-1",
                "Step: driver",
                "Root cause: driver exit 1.",
                "Built: 01-pipeline (3 landed); 02-speed (2 landed)",
                "Closed: 0, blocked: 0, left open: 0",
                backlog_message.BACKLOG_GIVE_UP_DECISION,
                "Report: /work/backlog-auto-1/BLOCKED.md",
            ],
        )

    def test_thirty_entries_and_two_built_phases_list_no_id_and_name_the_failure_once(self):
        outcomes = tuple(backlog_message.Outcome(entry(f"L{n}", f"Problem {n}"), backlog_message.LEFT, "driver exit 1", ()) for n in range(1, 31))

        text = self.give_up(outcomes=outcomes, failure="gate red after two retries")

        self.assertNotIn("L1", text)
        self.assertNotIn("Problem", text)
        self.assertNotIn("No task landed", text)
        self.assertEqual(text.count("gate red after two retries"), 1)
        self.assertIn("Closed: 0, blocked: 0, left open: 30", text)

    def test_no_done_phase_says_nothing_built_and_no_root_cause_gives_unknown(self):
        text = self.give_up(built=(), root_cause="")

        self.assertIn("Built: nothing built", text.split("\n"))
        self.assertIn("Root cause: unknown", text.split("\n"))

    def test_secret_in_root_cause_is_removed(self):
        text = self.give_up(root_cause="push refused at https://user:hunter2@example.com/repo.git\n")

        self.assertNotIn("hunter2", text)
        self.assertIn(backlog_message.REMOVED, text)

    def test_root_cause_with_no_fitting_sentence_gives_unknown_within_the_limit(self):
        long_line = "word " * 80 + "end."
        text = backlog_message.end_message(end_of(result="giving_up", root_cause=long_line), LIMIT)

        self.assertLessEqual(len(text), LIMIT)
        self.assertIn("Root cause: unknown", text.split("\n"))


class ShortTitleTest(unittest.TestCase):
    def test_area_prefix_is_dropped_before_the_first_sentence(self):
        self.assertEqual(backlog_message.short_title("plan: Fix the gate. Then rerun."), "Fix the gate.")
        self.assertEqual(backlog_message.short_title("code: Fix the gate"), "Fix the gate")

    def test_text_that_only_looks_like_a_prefix_is_kept(self):
        self.assertEqual(backlog_message.short_title("Plan: Fix the gate"), "Plan: Fix the gate")
        self.assertEqual(backlog_message.short_title("plan:fix the gate"), "plan:fix the gate")

    def test_long_first_sentence_is_shown_whole(self):
        sentence = "Make the cut of every long batch title land on a whole word here now, so no reader guesses the rest."
        self.assertEqual(backlog_message.short_title(f"{sentence} Then rerun."), sentence)

    def test_word_longer_than_sixty_characters_is_not_cut(self):
        self.assertEqual(backlog_message.short_title("w" * 200), "w" * 200)

    def test_dot_inside_a_file_name_does_not_end_the_title(self):
        problem = "Keys in settings.json and backlog_message.py differ. Then rerun."
        self.assertEqual(backlog_message.short_title(problem), "Keys in settings.json and backlog_message.py differ.")
        self.assertEqual(backlog_message.short_title("Edit pkg/tool.py now"), "Edit pkg/tool.py now")

    def test_title_is_never_empty_for_a_non_empty_problem(self):
        self.assertTrue(backlog_message.short_title("x" * 5000))
        self.assertTrue(backlog_message.short_title(", " * 100))

    def test_punctuation_only_problem_gives_a_non_empty_title(self):
        self.assertEqual(backlog_message.short_title(","), ",")
        self.assertEqual(backlog_message.short_title("code: ,"), ",")


class SecretTest(unittest.TestCase):
    def assert_clean(self, text: str, secret: str) -> None:
        self.assertNotIn(secret, text)
        self.assertNotIn("://", text)

    def test_url_with_token_in_failure_reason_problem_and_title_is_removed(self):
        failure = f"HTTPError 401 for url {SECRET_URL}"
        blocked = backlog_message.Outcome(entry("L1", f"Sender fails on {SECRET_URL}"), backlog_message.BLOCKED, failure, ())
        closed = backlog_message.Outcome(entry("L2", "Sender"), backlog_message.CLOSED, "", (f"Post to {SECRET_URL}",))
        filed = entry("L3", SECRET_URL)
        text = backlog_message.end_message(end_of(failure=failure, outcomes=(blocked, closed), filed=(filed,)), LIMIT)
        self.assert_clean(text, TOKEN)
        self.assertIn("Failure: HTTPError 401 for url [removed]", text)
        self.assertIn("Why: HTTPError 401 for url [removed].", text)

    def test_bare_token_and_named_secret_are_removed(self):
        for secret, reason in (
            (TOKEN, f"bad token {TOKEN}"),
            ("hunter2", "login failed, password=hunter2"),
            ("abc.def", "Bearer abc.def refused"),
            ("abc123secret", '{"token": "abc123secret"}'),
            ("hunter2", "password = hunter2"),
            ("dXNlcjpwYXNz", "Authorization: Basic dXNlcjpwYXNz"),
        ):
            with self.subTest(reason=reason):
                self.assertNotIn(secret, backlog_message.skip_message("proj", reason, 1, PAUSE, LIMIT))

    def test_skip_reason_url_is_removed(self):
        self.assert_clean(backlog_message.skip_message("proj", f"cannot reach {SECRET_URL}", 1, PAUSE, LIMIT), TOKEN)

    def assert_plain_removes(self, secret: str) -> None:
        text = backlog_message.plain(f"git error near {secret} here")
        self.assertNotIn(secret, text)
        self.assertIn(backlog_message.REMOVED, text)

    def test_github_app_and_user_tokens_are_removed(self):
        self.assert_plain_removes("ghs_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8")
        self.assert_plain_removes("ghu_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8")

    def test_gitlab_personal_access_token_is_removed(self):
        self.assert_plain_removes("glpat-" + "aB3dE5fG7hI9jK1lM3nO")

    def test_aws_access_key_id_is_removed(self):
        self.assert_plain_removes("AKIA" + "IOSFODNN7EXAMPLE")

    def test_google_api_key_is_removed(self):
        self.assert_plain_removes("AIza" + "0123456789abcdefghijklmnopqrstuvwxy")


class TracebackTest(unittest.TestCase):
    def test_traceback_shows_its_last_line_only(self):
        trace = 'Traceback (most recent call last):\n  File "x.py", line 3, in check\n    run()\nValueError: no route\n'
        blocked = backlog_message.Outcome(entry("L1", "Lint"), backlog_message.BLOCKED, trace, ())
        text = backlog_message.end_message(end_of(failure=trace, outcomes=(blocked,)), LIMIT)
        self.assertIn("Failure: ValueError: no route", text)
        self.assertIn("Why: ValueError: no route.", text)
        self.assertNotIn("Traceback", text)
        self.assertNotIn("x.py", text)


class EmptyReasonTest(unittest.TestCase):
    def test_left_entry_without_reason_says_so(self):
        left = backlog_message.Outcome(entry("L1", "Docs"), backlog_message.LEFT, "", ())
        self.assertIn("Why: no reason recorded.", backlog_message.end_message(end_of(outcomes=(left,)), LIMIT))


class EndItemTitleTest(unittest.TestCase):
    def test_end_message_item_lines_show_the_whole_first_sentence_of_each_title(self):
        problem = "Lint runs on every batch, so one failing check in a task blocks the whole batch until the gate is green."
        left = backlog_message.Outcome(entry("L4", problem), backlog_message.LEFT, "", ())
        filed = entry("L5", "Keys in settings.json differ. Then rerun.")
        text = backlog_message.end_message(end_of(outcomes=(left,), filed=(filed,)), LIMIT)
        self.assertIn(f"Left L4: {problem}", text)
        self.assertIn("- 🆕 L5: Keys in settings.json differ.", text)


class SkipMessageTest(unittest.TestCase):
    def test_unbreakable_reason_is_replaced_by_a_log_pointer(self):
        text = backlog_message.skip_message("proj", "x" * 5000, 1, PAUSE, LIMIT)
        self.assertIn("Reason: see the batch log.", text)

    def test_long_multi_line_reason_shows_its_first_whole_sentence_and_no_log_line(self):
        text = backlog_message.skip_message("proj", "Gate red. " + "x" * 5000 + "\nlog line", 1, PAUSE, LIMIT)
        self.assertIn("Reason: Gate red.", text)
        self.assertNotIn("x" * 10, text)
        self.assertNotIn("log line", text)

    def test_abbreviation_period_does_not_end_the_reason_sentence(self):
        text = backlog_message.skip_message("proj", "Fails e.g. when the gate is red. Try again.", 1, PAUSE, LIMIT)
        self.assertIn("Reason: Fails e.g. when the gate is red. Try again.", text)

    def test_word_ending_in_an_abbreviation_still_ends_the_title_sentence(self):
        self.assertEqual(backlog_message.short_title("Fix the cvs. Then rerun."), "Fix the cvs.")

    def test_skip_gives_reason_open_count_and_pause(self):
        text = backlog_message.skip_message("proj", "working tree is dirty", 4, PAUSE, LIMIT)
        self.assertIn("Reason: working tree is dirty", text)
        self.assertIn("Open entries: 4", text)
        self.assertIn(f"Pause: {PAUSE}", text)


class HeaderTest(unittest.TestCase):
    def test_end_message_opens_with_the_header(self):
        text = backlog_message.end_message(end_of(), LIMIT)
        self.assertTrue(text.startswith("✅ proj batch backlog-auto-1: synced\n"), text)

    def test_skip_message_opens_with_the_header(self):
        text = backlog_message.skip_message("proj", "working tree is dirty", 1, PAUSE, LIMIT)
        self.assertTrue(text.startswith("⛔ proj backlog loop: skipped\n"), text)

    def test_start_message_opens_with_the_header(self):
        text = backlog_message.start_message("proj", "planner", 2, LIMIT)
        self.assertTrue(text.startswith("🟡 proj planner: started\n"), text)

    def test_run_end_message_opens_with_the_header(self):
        end = backlog_message.RunEnd(project="proj", name="planner", result="failed", seconds=5, cost=0.5, summary=())
        self.assertTrue(backlog_message.run_end_message(end, LIMIT).startswith("⛔ proj planner: failed\n"))


class StartMessageTest(unittest.TestCase):
    def test_start_message_gives_project_name_and_task_count(self):
        text = backlog_message.start_message("proj", "planner", 3, LIMIT)
        self.assertEqual(text, "🟡 proj planner: started\nTasks: 3")

    def test_start_message_with_log_path_ends_with_the_tail_command(self):
        text = backlog_message.start_message("proj", "planner", 3, LIMIT, "/work/driver.log")
        self.assertEqual(text, "🟡 proj planner: started\nTasks: 3\ntail -f /work/driver.log")

    def test_log_path_with_a_space_is_quoted_and_not_plained(self):
        text = backlog_message.start_message("proj", "planner", 3, LIMIT, "/work/my logs/driver.log")
        self.assertEqual(text.splitlines()[-1], "tail -f '/work/my logs/driver.log'")


class BatchStartMessageTest(unittest.TestCase):
    def test_long_first_sentence_of_an_entry_is_shown_whole_not_its_bare_id(self):
        problem = "Lint runs on every batch, so one failing check in a task blocks the whole batch until the gate is green."
        text = backlog_message.batch_start_message("proj", "b1", ["L4"], [backlog_message.short_title(problem)], PAUSE, LIMIT)
        self.assertIn(f"- L4: {problem}", text)

    def test_many_long_entries_stay_within_the_limit_and_count_the_lines_left_out(self):
        ids = [f"L{i}" for i in range(30)]
        titles = [f"Entry {i} says " + "a long thing about the gate " * 6 + "end." for i in range(30)]
        text = backlog_message.batch_start_message("proj", "b1", ids, titles, PAUSE, LIMIT)
        self.assertLessEqual(len(text), LIMIT)
        self.assertRegex(text, r"\.\.\. \d+ more lines left out")
        self.assertIn("Entries: 30", text)

    def test_entry_with_an_empty_title_is_its_id_alone(self):
        text = backlog_message.batch_start_message("proj", "b1", ["e1"], [""], PAUSE, LIMIT)
        self.assertEqual(text.splitlines()[1], "- e1")

    def test_batch_start_message_lists_each_entry_then_count_and_pause(self):
        text = backlog_message.batch_start_message("proj", "b1", ["e1", "e2"], ["first bug", "second bug"], PAUSE, LIMIT)
        self.assertEqual(text, f"🟡 proj batch b1: started\n- e1: first bug\n- e2: second bug\nEntries: 2\nPause: {PAUSE}")

    def test_batch_start_message_with_log_path_ends_with_the_tail_command(self):
        text = backlog_message.batch_start_message("proj", "b1", ["e1"], ["first bug"], PAUSE, LIMIT, "/work/loop.log")
        self.assertEqual(text.splitlines()[-1], "tail -f /work/loop.log")
        self.assertEqual(text.splitlines()[-2], f"Pause: {PAUSE}")

    def test_trimmed_body_keeps_the_tail_command(self):
        ids = [f"e{i}" for i in range(40)]
        titles = ["a long title of an entry that takes room " * 3] * 40
        text = backlog_message.batch_start_message("proj", "b1", ids, titles, PAUSE, 800, "/work/loop.log")
        self.assertLessEqual(len(text), 800)
        self.assertIn(" more lines left out", text)
        self.assertEqual(text.splitlines()[-1], "tail -f /work/loop.log")


class RunEndMessageTest(unittest.TestCase):
    def test_run_end_message_gives_result_duration_cost_and_summary(self):
        end = backlog_message.RunEnd(project="proj", name="planner", result="done", seconds=3661, cost=1.5, summary=("Plan written",))
        text = backlog_message.run_end_message(end, LIMIT)
        self.assertEqual(text, "✅ proj planner: done\nPlan written.\nDuration: 1h 1m\nRun cost $1.50 (list-price estimate)")

    def test_summary_drops_urls_and_tokens(self):
        token = "123456:" + "A" * 35
        url = "https://api.example.test/bot123"
        end = backlog_message.RunEnd(project="proj", name="planner", result="failed", seconds=1, cost=0.0, summary=(f"sent to {url} with {token}",))
        text = backlog_message.run_end_message(end, LIMIT)
        self.assertNotIn(token, text)
        self.assertNotIn(url, text)

    def test_over_long_summary_stays_within_limit(self):
        end = backlog_message.RunEnd(project="proj", name="planner", result="done", seconds=1, cost=0.0, summary=("word " * 2000,))
        text = backlog_message.run_end_message(end, 600)
        self.assertLessEqual(len(text), 600)
        self.assertIn("Duration: 1s", text)

    def test_unbreakable_long_summary_line_is_dropped_whole_and_the_count_says_so(self):
        summary = ("x" * 5000, *(f"note number {i} with some detail" for i in range(50)))
        end = backlog_message.RunEnd(project="proj", name="planner", result="done", seconds=1, cost=0.0, summary=summary)
        text = backlog_message.run_end_message(end, 600)
        self.assertLessEqual(len(text), 600)
        self.assertNotIn("x" * 10, text)
        self.assertIn("note number 0 with some detail.", text)
        self.assertRegex(text, r"\.\.\. \d+ more lines left out")


class DurationLineTest(unittest.TestCase):
    def test_duration_reads_as_seconds_minutes_or_hours_and_minutes(self):
        cases = ((0, "Duration: 0s"), (59, "Duration: 59s"), (60, "Duration: 1m"), (3661, "Duration: 1h 1m"))
        for seconds, expected in cases:
            with self.subTest(seconds=seconds):
                self.assertEqual(backlog_message.duration_line(seconds), expected)


class HeldLineTest(unittest.TestCase):
    def test_held_line_is_listed_only_when_a_feature_is_held(self):
        text = backlog_message.end_message(end_of(), LIMIT)
        self.assertNotIn("Held back", text)
        text = backlog_message.end_message(end_of(held=("L4", "L5")), LIMIT)
        self.assertIn("Held back: L4, L5", text)

    def test_end_message_adds_the_duration(self):
        text = backlog_message.end_message(end_of(seconds=125), LIMIT)
        self.assertIn("Duration: 2m", text)


class FitTest(unittest.TestCase):
    def test_fits_whole_when_under_limit(self):
        self.assertEqual(backlog_message.fit(["h"], ["b1", "b2"], ["t"], 100), "h\nb1\nb2\nt")

    def test_keeps_leading_body_lines_and_names_the_count_left_out(self):
        first, second, third = "a" * 40, "b" * 40, "c" * 40
        text = backlog_message.fit(["h"], [first, second, third], ["t"], 120)
        self.assertEqual(text, f"h\n{first}\n{second}\n... 1 more lines left out\nt")

    def test_head_and_tail_longer_than_limit_raise(self):
        with self.assertRaises(ValueError):
            backlog_message.fit(["h" * 30], [], ["t"], 10)


if __name__ == "__main__":
    unittest.main()
