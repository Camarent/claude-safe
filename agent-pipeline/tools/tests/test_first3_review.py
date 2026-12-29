"""Review fixes: manual retry resets the script repeat count, task rows are read from the task sections only, and a green
record is reused only for a state its key describes."""

import contextlib
import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "audit"))

import taskgates
from pipeline import backlog_outcomes, cli_orch, gate_record, graph_legacy, graph_problems, pr_body, script_repeat, worktree_check
from pipeline.configuration import EV_DISPATCH, EV_REPORT, EV_RETRY, MANUAL_RETRY_KEY, SCRIPT_REPEAT_MAX, TASKS_FILE
from pipeline.tasks import duplicate_problem, parse_tasks, stray_problem

WHY = "job check"
STEP = {"agent": "script", "task": "task-1", "why": WHY}
NOTES = "Goal: g\n\n## Tasks\n- task-1 real - review\n## Carried\n- task-1 changed a count\n"


def scratch(case) -> Path:
    d = tempfile.TemporaryDirectory()
    case.addCleanup(d.cleanup)
    return Path(d.name)


class ManualRetryTest(unittest.TestCase):
    def evs(self, *tail):
        return [{"ev": EV_DISPATCH, "task": "task-1", "role": "script", "why": WHY}] * SCRIPT_REPEAT_MAX + list(tail)

    def test_manual_retry_resets_the_count(self):
        retry = {"ev": EV_RETRY, "task": "task-1", MANUAL_RETRY_KEY: True}
        self.assertFalse(script_repeat.repeating(self.evs(retry), STEP, None))

    def test_automatic_retry_does_not_reset_the_count(self):
        self.assertTrue(script_repeat.repeating(self.evs({"ev": EV_RETRY, "task": "task-1", "auto": True}), STEP, None))

    def test_agent_report_still_resets(self):
        self.assertFalse(script_repeat.repeating(self.evs({"ev": EV_REPORT, "task": "task-1", "role": "dev"}), STEP, None))

    def test_stop_message_names_retry_and_skip(self):
        a = type("A", (), {"stage": "feat"})()
        with patch.object(cli_orch, "_log_ask"):
            out = cli_orch._dispatch_action(a, "log", self.evs(), {"dispatches": [STEP]})
        self.assertIn("retry feat --step task-1", out["message"])
        self.assertIn("skip feat --step task-1", out["message"])


class TaskSectionReadersTest(unittest.TestCase):
    def folder(self, text):
        d = scratch(self)
        (d / TASKS_FILE).write_text(text, encoding="utf-8")
        return d

    def test_new_form_ignores_a_note_under_another_heading(self):
        rows = graph_legacy._new_form_tasks("Graph: depends\n" + NOTES, str(scratch(self)))
        self.assertEqual([r["id"] for r in rows], ["task-1"])

    def test_backlog_and_pr_body_ignore_the_note(self):
        d = self.folder(NOTES)
        self.assertEqual(backlog_outcomes._task_count(d / TASKS_FILE), 1)
        self.assertEqual(backlog_outcomes._landed_titles(backlog_outcomes._task_lists(d), "count"), ())
        self.assertEqual(pr_body._goal_and_tasks(str(d)), ("g", [("task-1", "real")]))

    def test_row_appended_after_a_later_section_is_reported(self):
        p = str(self.folder(NOTES + "- task-2 fix - review\n") / TASKS_FILE)
        self.assertIn("task-2", stray_problem(p) or "")
        self.assertIsNone(duplicate_problem(p))

    def test_driver_stops_on_a_stray_row(self):
        tm = str(self.folder(NOTES + "- task-2 fix - review\n") / TASKS_FILE)
        out = graph_problems.task_list_problem(None, tm, parse_tasks(tm), [])
        self.assertIn("task-2", out["message"])

    def test_note_naming_a_known_task_is_not_stray(self):
        self.assertIsNone(stray_problem(str(self.folder(NOTES + "- task-1 done - review\n") / TASKS_FILE)))


class ReuseKeyTest(unittest.TestCase):
    def setUp(self):
        self.repo = scratch(self)
        self.init(self.repo)

    def git(self, repo, *args):
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True)

    def init(self, repo):
        repo.mkdir(exist_ok=True)
        self.git(repo, "init", "-q")
        (repo / "a.txt").write_text("1", encoding="utf-8")
        self.git(repo, "add", "a.txt")
        self.git(repo, "commit", "-qm", "a")

    def test_tracked_but_ignored_file_is_in_the_key(self):
        (self.repo / "cfg.json").write_text("1", encoding="utf-8")
        self.git(self.repo, "add", "cfg.json")
        (self.repo / ".git" / "info" / "exclude").write_text("cfg.json\n", encoding="utf-8")
        before = gate_record.tree_hash(str(self.repo))
        (self.repo / "cfg.json").write_text("2", encoding="utf-8")
        self.assertNotEqual(gate_record.tree_hash(str(self.repo)), before)

    def test_untracked_file_means_no_record_and_no_reuse(self):
        gate_record.record(str(self.repo), gate_record.shell_argv("make check"), 0)
        (self.repo / "new.py").write_text("x", encoding="utf-8")
        self.assertIsNone(gate_record.tree_hash(str(self.repo)))
        self.assertEqual(gate_record.passed_gates(str(self.repo), ["make check"]), {})

    def test_change_in_an_ignored_nested_repo_changes_the_key(self):
        (self.repo / ".git" / "info" / "exclude").write_text("sub/\n", encoding="utf-8")
        self.init(self.repo / "sub")
        before = gate_record.tree_hash(str(self.repo))
        (self.repo / "sub" / "a.txt").write_text("2", encoding="utf-8")
        dirty = gate_record.tree_hash(str(self.repo))
        self.git(self.repo / "sub", "commit", "-qam", "b")
        self.assertNotEqual(dirty, before)
        self.assertEqual(gate_record.tree_hash(str(self.repo)), dirty)
        (self.repo / "sub" / "new.py").write_text("x", encoding="utf-8")
        self.assertIsNone(gate_record.tree_hash(str(self.repo)))

    def test_wt_link_to_a_shared_folder_does_not_block_reuse(self):
        (self.repo / "node_modules").symlink_to(scratch(self))
        self.assertIsNotNone(gate_record.tree_hash(str(self.repo)))

    def test_shell_syntax(self):
        for cmd in ("a && b", "a | b", "ls *.py", 'test -z "$X"', "X=1 make", "cs-qrun -- a; b"):
            self.assertTrue(gate_record.needs_shell(cmd), cmd)
        for cmd in ("make check", "cs-qrun -- bash -c 'a | b'", 'pytest -k "a or (b)"'):
            self.assertFalse(gate_record.needs_shell(cmd), cmd)

    def test_job_check_with_an_operator_is_never_recorded_or_reused(self):
        cfg = {"job_check_cmd": "true && false", "gate_reuse": True}
        gate_record.record(str(self.repo), gate_record.shell_argv(cfg["job_check_cmd"]), 0)
        out = io.StringIO()
        with patch.object(worktree_check, "project", return_value=cfg), contextlib.redirect_stdout(out):
            worktree_check.main(["--dir", str(self.repo), "--worktree", str(self.repo)])
        self.assertNotIn("not rerun", out.getvalue())
        self.assertEqual(len(gate_record.records(str(self.repo))), 1)

    def test_task_gate_reuses_a_record_keyed_on_the_raw_test_env(self):
        cfg = {"test_env": {"ROOT": "."}}
        gate_record.record(str(self.repo), gate_record.shell_argv("make check"), 0, env=cfg["test_env"])
        ran = []
        res = taskgates._run_or_reuse(cfg, str(self.repo), str(self.repo), ["make check"], lambda fresh: (ran.extend(fresh) or [], [], {}, {}, []))[0]
        self.assertEqual((ran, res[0][1]), ([], 0))


if __name__ == "__main__":
    unittest.main()
