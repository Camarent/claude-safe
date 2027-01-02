"""retro/run_numbers.py (cs-numbers): every number of a feature from small run records, one feature or two side by side."""

import contextlib
import io
import json
import os
import sys
import types
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_orch, plan_criteria, steps_dispatch
from pipeline.backlog_file import parse_line
from pipeline.configuration import DEV, REVIEWER
from pipeline.configuration.handoff import HANDOFF_ASKED_KEY
from pipeline.util import read_jsonl
from retro import run_numbers, run_numbers_table
from tests.support.tmpdirs import tracked_mkdtemp

MINUTE = 60.0


def step(step_id, task, role, start, end, verdict="DONE", **fields):
    """One step that ran from minute START to minute END: its dispatch and its report event."""
    extra = {k: fields.pop(k) for k in ("marks", "late_findings") if k in fields}
    return [
        {"ev": "dispatch", "id": step_id, "task": task, "role": role, "t": start * MINUTE, **fields},
        {"ev": "report", "id": step_id, "task": task, "role": role, "verdict": verdict, "t": end * MINUTE, **extra},
    ]


def session(step_id, agent, model, usd, **fields):
    return {"ev": "session", "id": step_id, "agent": agent, "model": model, "provider": "claude", "cost_usd": usd, **fields}


def gate(minutes, kind):
    return {"ev": "gate_cmd", "kind": kind, "gate": "check", "seconds": minutes * MINUTE}


TASKS = """# Stage: demo
Graph: depends

## Tasks
- task-1 First - review: task
- task-2 Second - review: task - depends: task-1
- task-3 Apart - review: task
- task-4 Fix a finding - review: task - depends: task-2, task-3
- task-5 Dropped fix - review: task
- ops-1 manual: Turn the key
"""
EVENTS = [
    *step("a1", "task-1", "dev", 0, 10),
    *step("a2", "task-1", "reviewer", 10, 20, "FAIL"),
    *step("a3", "task-3", "dev", 15, 25),
    *step("a4", "task-1", "reviewer", 20, 30, "ESCALATE"),
    *step("a5", "task-1", "reviewer", 30, 35, "PASS", cause="e1c", late_findings=2),
    *step("a6", "merge-b1", "script", 35, 50, "FAIL", kind="merge"),
    *step("a7", "merge-b1-g1", "script", 50, 65, kind="merge"),
    {"ev": "ask", "message": "task-2: review failed 2 rounds (limit 2); findings /w/r.md", "t": 66 * MINUTE},
    {"ev": "ask", "message": "task-3: review failed 2 rounds (limit 2); findings /w/s.md", "t": 67 * MINUTE},
    {"ev": "ask", "message": "fix plan fix-plan-1, fix-plan-2 still fails the plan check; no start: x", "t": 68 * MINUTE},
    *step("a8", "audit-sec", "sec-auditor", 70, 80, "FIXES", marks={"counts": {"wrong": 2, "risky": 1, "nit": 4}}),
    *step("a9", "fix-plan-1", "architect", 80, 85, known=["task-1", "task-2", "task-3"]),
    {"ev": "skip", "task": "task-5", "t": 86 * MINUTE},
    {"ev": "skip", "task": "fix-plan-2", "t": 87 * MINUTE},
    *step("a10", "task-4", "dev", 90, 100),
    {"ev": "dispatch", "id": "a11", "task": "task-2", "role": "dev", "t": 100 * MINUTE},  # still running
]
METRICS = [
    session("plan", "architect", "sonnet", 0.5, verdict="ESCALATE"),
    session("plan-opus", "architect", "opus", 4.0, verdict="DONE"),
    session("a1", "dev", "haiku", 0.1, sid="dev-one", provider_skipped="vibe"),
    session("a3", "dev", "haiku", 0.2, sid="dev-two", provider_skipped="vibe"),
    session("a10", "dev", "sonnet", 0.3, provider="vibe"),
    session("a5", "reviewer", "sonnet", 0.4),
    session("a6", "script", None, 0),
    {"ev": "fixer_run", "ask_ids": ["task-2"], "start": 0, "end": 1, "cost_usd": 1.0},
    {"ev": "lead", "sid": "l", "cost_usd": 7.0},
    {"ev": "plan-step", "step": "plan", "usd": 0.5},
    gate(5, "merge"),
    gate(1, "merge"),
    gate(9, "task"),
]


def write_stage(stage: Path, events=EVENTS, metrics=METRICS, tasks=TASKS) -> Path:
    stage.mkdir(parents=True)
    for name, rows in (("orch.jsonl", events), ("metrics.jsonl", metrics)):
        (stage / name).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    (stage / "TASKS.md").write_text(tasks, encoding="utf-8")
    return stage


def write_transcript(path: Path, calls) -> Path:
    """Each call twice, as Claude Code logs it: in the assistant message and in the copy of a request record."""
    rows = [
        {"type": kind, "message": {"content": [{"type": "tool_use", "id": f"t{n}", "name": name, "input": call}]}}
        for n, (name, call) in enumerate(calls)
        for kind in ("assistant", "api-request-blob")
    ]
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return path


class RunNumbersTest(unittest.TestCase):
    """The numbers of the demo stage, with a transcript of two of its dev sessions."""

    def setUp(self):
        self.folder = Path(tracked_mkdtemp())
        report = f"{self.folder}/.work/demo/reports/report-a1.md"
        first = [
            ("Read", {"file_path": "/p/a.x"}),
            ("Bash", {"command": "lp find where is the key"}),
            ("Grep", {"pattern": "key"}),
            ("Edit", {"file_path": "/p/a.x"}),
            ("Write", {"file_path": report + ".in"}),
        ]
        second = [("Grep", {"pattern": "key"}), ("Write", {"file_path": report}), ("Write", {"file_path": "/p/new.x"})]
        transcripts = {sid: str(write_transcript(self.folder / f"{sid}.jsonl", calls)) for sid, calls in (("dev-one", first), ("dev-two", second))}
        self.found = run_numbers.numbers("demo", run_numbers.load(str(write_stage(self.folder / ".work" / "demo"))), transcripts.get)

    def printed(self, *args, code=0):
        """-> (stdout, stderr) of the command on ARGS."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            self.assertEqual(run_numbers.main([str(a) for a in args], lambda _sid: None), code)
        return out.getvalue(), err.getvalue()

    def test_cost_counts_sessions_and_fixer_once_and_leaves_the_lead_out(self):
        cost = self.found["cost"]
        self.assertEqual(cost["total_usd"], 6.5)
        self.assertEqual(cost["lead_usd_not_in_total"], 7.0)
        self.assertEqual(
            cost["by_role"],
            {
                "architect": {"usd": 4.5, "sessions": 2},
                "fixer": {"usd": 1.0, "sessions": 1},
                "dev": {"usd": 0.6, "sessions": 3},
                "reviewer": {"usd": 0.4, "sessions": 1},
            },
        )
        self.assertEqual(list(cost["by_model"]), ["opus", "fixer, model not recorded", "sonnet", "haiku", "sonnet on vibe"])

    def test_sessions_skipped_at_a_usage_limit_are_counted_by_provider(self):
        self.assertEqual(self.found["skipped_at_usage_limit"], {"vibe": 2})
        folder = Path(tracked_mkdtemp())
        out, _ = self.printed(write_stage(folder / ".work" / "demo"))
        self.assertRegex(out, r"Skipped at a usage limit(.|\n)*vibe\W+2 sessions")

    def test_the_retro_of_a_batch_is_paid_but_no_fixer_run(self):
        folder = self.folder / "batch"
        folder.mkdir()
        rows = [{"ev": "retro_run", "status": "ran", "start": 0, "end": 1, "cost_usd": 0.5}]
        (folder / "metrics.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        cost = run_numbers.numbers("batch", run_numbers.load(str(folder)), lambda _sid: None)["cost"]
        self.assertEqual((cost["total_usd"], list(cost["by_role"])), (0.5, ["retro"]))

    def test_time_counts_finished_steps_and_the_share_with_two_tasks(self):
        self.assertEqual(self.found["time"]["wall_hours"], round(100 / 60, 2))
        self.assertEqual(self.found["time"]["steps_running_average"], 1.0)  # 100 minutes of steps, 10 of them beside another
        self.assertEqual(self.found["time"]["two_tasks_share"], 0.1)  # task-3 beside task-1 from minute 15 to 25

    def test_merges_split_into_gate_commands_and_the_rest(self):
        self.assertEqual(self.found["merges"], {"merges": 2, "red": 1, "minutes": 30, "gate_minutes": 6, "test_line_minutes": 24, "test_line_share": 0.8})

    def test_red_merge_and_final_checks_are_listed_by_name_with_the_task_tree_count(self):
        red = [
            {"ev": "gate_cmd", "kind": "merge", "gate": "test", "rc": 1, "seconds": 1, "task_red": True},
            {"ev": "gate_cmd", "kind": "merge", "gate": "test", "rc": 1, "seconds": 1, "task_red": False},
            {"ev": "gate_cmd", "kind": "merge", "gate": "test", "rc": 1, "seconds": 1},
            {"ev": "gate_cmd", "kind": "full", "gate": "ci", "rc": 1, "seconds": 1},
            {"ev": "gate_cmd", "kind": "merge", "gate": "test", "rc": 0, "seconds": 1, "task_red": True},
            {"ev": "gate_cmd", "kind": "merge", "gate": "lint", "rc": 1, "seconds": 1, "skipped": True},
            {"ev": "gate_cmd", "kind": "task", "gate": "unit", "rc": 1, "seconds": 1, "task_red": True},
        ]
        stage = write_stage(self.folder / ".work" / "red", metrics=METRICS + red)
        found = run_numbers.numbers("red", run_numbers.load(str(stage)), lambda _sid: None)
        self.assertEqual(
            found["red_checks"],
            {
                "merge": {"test": {"red": 3, "task_red": 1, "unchecked": 1, "not_run": 0}},
                "final": {"ci": {"red": 1, "task_red": 0, "unchecked": 1, "not_run": 0}},
            },
        )
        self.assertEqual(
            run_numbers_table.cells(found)["Red checks"],
            {
                "merge: test": "3 red, 1 already red on the task tree, 1 not checked, 1 green on the task tree",
                "final: ci": "1 red, 0 already red on the task tree, 1 not checked",
            },
        )

    def test_a_red_final_check_goes_by_the_last_task_gate_run_of_the_same_check(self):
        def task(gate, name, rc):
            return {"ev": "gate_cmd", "kind": "task", "gate": gate, "task": name, "rc": rc, "seconds": 1}

        runs = [task("lint", "t1", 1), task("lint", "t1", 0), task("lint", "t2", 0), task("types", "t1", 0), task("types", "t2", 1), task("slow", "t1", 127)]
        final = [{"ev": "gate_cmd", "kind": "full", "gate": gate, "rc": 1, "seconds": 1} for gate in ("lint", "types", "slow", "madge")]
        stage = write_stage(self.folder / ".work" / "last", metrics=METRICS + runs + final)
        found = run_numbers.numbers("last", run_numbers.load(str(stage)), lambda _sid: None)
        self.assertEqual(
            {gate: text for gate, text in run_numbers_table.cells(found)["Red checks"].items() if gate.startswith("final")},
            {
                "final: lint": "1 red, 0 already red on the task tree, 0 not checked, 1 green on the task tree",
                "final: types": "1 red, 1 already red on the task tree, 0 not checked",
                "final: slow": "1 red, 0 already red on the task tree, 1 not checked",
                "final: madge": "1 red, 0 already red on the task tree, 1 not checked",
            },
        )

    def test_the_checks_that_did_not_run_are_counted_with_the_time_they_saved(self):
        def skipped(kind, **more):
            return {"ev": "gate_cmd", "kind": kind, "gate": "test", "rc": 0, "seconds": 0, "skipped": True, **more}

        rows = [
            skipped("merge", why="kept", kept_at=1.0, kept_seconds=500.0),
            skipped("full", why="kept", kept_at=1.0, kept_seconds=100.0),
            skipped("full", why="kept", kept_at=1.0, kept_seconds=None),
            skipped("task"),  # an older version gave no reason
            skipped("merge", why="contained", by="all"),
            {"ev": "gate_cmd", "kind": "merge", "gate": "test", "rc": 0, "seconds": 9, "skipped": False},
        ]
        stage = write_stage(self.folder / ".work" / "kept", metrics=rows)
        found = run_numbers.numbers("kept", run_numbers.load(str(stage)), lambda _sid: None)
        self.assertEqual(
            found["checks_not_run"],
            {"kept": 4, "seconds": 600, "without_seconds": 2, "kept_by_kind": {"full": 2, "merge": 1, "task": 1}, "contained": 1},
        )
        self.assertEqual(
            run_numbers_table.cells(found)["Checks not run"],
            {
                "passed on the same tree before": "4 check runs (full 2, merge 1, task 1), 10 min saved, time of 2 not recorded",
                "contained in another check": "1 check run",
            },
        )
        self.assertEqual(run_numbers_table.cells(self.found)["Checks not run"]["passed on the same tree before"], "0 check runs, 0 min saved")

    def test_a_check_that_could_not_start_is_no_red(self):
        rows = [{"ev": "gate_cmd", "kind": kind, "gate": "test", "rc": rc, "seconds": 0} for kind, rc in (("merge", 127), ("merge", 1), ("full", 126))]
        stage = write_stage(self.folder / ".work" / "start", metrics=rows)
        found = run_numbers.numbers("start", run_numbers.load(str(stage)), lambda _sid: None)
        self.assertEqual(
            run_numbers_table.cells(found)["Red checks"],
            {
                "merge: test": "1 red, 0 already red on the task tree, 1 not checked; 1 could not start",
                "final: test": "0 red, 0 already red on the task tree, 0 not checked; 1 could not start",
            },
        )

    def test_no_red_merge_or_final_check_shows_none(self):
        self.assertEqual(self.found["red_checks"], {"merge": {}, "final": {}})
        self.assertEqual(run_numbers_table.cells(self.found)["Red checks"], {"none": "0 red"})

    def test_red_checks_of_two_features_keep_their_rows_apart(self):
        red = [{"ev": "gate_cmd", "kind": "full", "gate": "ci", "rc": 1, "seconds": 1}]
        one = write_stage(self.folder / "one", metrics=METRICS + red)
        two = write_stage(self.folder / "two")
        out, _ = self.printed(one, two)
        rows = {" ".join(line.split()) for line in out.splitlines()}
        self.assertIn("final: ci 1 red, 0 already red on the task tree, 1 not checked -", rows)
        self.assertIn("none - 0 red", rows)
        (first, second) = json.loads(self.printed(one, two, "--json")[0])
        self.assertEqual(first["red_checks"]["final"], {"ci": {"red": 1, "task_red": 0, "unchecked": 1, "not_run": 0}})
        self.assertEqual(second["red_checks"], {"merge": {}, "final": {}})

    def test_tasks_planned_are_those_before_the_first_fix_plan(self):
        self.assertEqual(self.found["tasks"], {"planned": 3, "final": 4, "fix_tasks_per_planned": 0.33, "longest_chain": 2})

    def test_reviews_by_round_of_their_task(self):
        reviews = self.found["reviews"]
        self.assertEqual((reviews["failed"], reviews["escalated"], reviews["all"], reviews["failed_share"]), (1, 1, 3, 0.333))
        self.assertEqual(reviews["by_round"]["1"], {"all": 1, "failed": 1, "escalated": 0, "late_findings": 0})
        self.assertEqual(reviews["by_round"]["3"], {"all": 1, "failed": 0, "escalated": 0, "late_findings": 2})
        self.assertEqual(reviews["late_findings"], 2)

    def test_stops_of_one_cause_count_together(self):
        self.assertEqual(self.found["stops"], {"all": 3, "by_cause": {"review failed 2 rounds": 2, "fix plan <step> still fails the plan check": 1}})

    def test_fixer_sessions_go_by_the_cause_of_their_report(self):
        runs = [
            {"ev": "fixer_run", "ask_ids": [ask], "start": 0, "end": 1, "cost_usd": usd} for ask, usd in (("x", 1.0), ("y", 2.0), ("z", 3.0), ("none", 0.5))
        ]
        stage = write_stage(self.folder / ".work" / "fixed", metrics=runs)
        (stage / "fixes").mkdir()
        for ask, cause in (("x", "code"), ("y", "pipeline"), ("z", "plan")):
            (stage / "fixes" / f"fix-{ask}.md").write_text(f"ask id: {ask}\nstep: s\ncause: {cause}\nstatus: fixed\nproof command: true\n", encoding="utf-8")
        found = run_numbers.numbers("fixed", run_numbers.load(str(stage)), lambda _sid: None)["fixer_by_cause"]
        self.assertEqual({cause: row["usd"] for cause, row in found.items()}, {"other": 3.0, "pipeline": 2.0, "code": 1.0, "no report": 0.5})
        out, _ = self.printed(stage)
        self.assertRegex(out, r"Fixer sessions by cause\n(?:.*\n)*?  code \(routing fault: work of a dev\) +\$1\.00, 1 session")

    def test_escalations_are_e1_sessions_and_the_planner_after_an_escalate(self):
        self.assertEqual(
            self.found["escalations"], {"all": 2, "usd": 4.4, "by_role": {"architect": {"usd": 4.0, "sessions": 1}, "reviewer": {"usd": 0.4, "sessions": 1}}}
        )

    def test_audit_findings_by_role(self):
        self.assertEqual(self.found["audits"]["by_role"], {"sec-auditor": {"steps": 1, "wrong": 2, "risky": 1, "nit": 4, "steps_without_counts": 0}})

    def test_the_script_step_that_takes_the_report_of_an_entry_is_no_audit(self):
        events = [
            *step("s1", "exam-s1", "examiner", 0, 9),
            *step("t1", "audit-exam-L7", "examiner", 9, 9, "FIXES", agent="script", marks={"counts": {"wrong": 1}}),
        ]
        row = {"end_context": 90000, "files_read": 1, "missed": [], "looks": [{"look": "audit-exam-L7", "verdict": "FIXES", "answers": 9, "usd": 0.5}]}
        metrics = [session("s1", "examiner", "sonnet", 0.5, exam=row), session("t1", "script", None, 0)]
        found = run_numbers.numbers("x", run_numbers.load(str(write_stage(self.folder / ".work" / "x", events, metrics))), lambda _sid: None)
        self.assertNotIn("examiner", found["audits"]["by_role"])
        self.assertEqual(found["examiners"]["usd_per_entry"], 0.5)
        self.assertIn("1 sessions, 1 entries; $0.50 per entry", self.printed(self.folder / ".work" / "x")[0])

    def test_a_call_logged_twice_counts_once_and_a_report_is_no_edit(self):
        dev = self.found["sessions"]["dev"]
        self.assertEqual((dev["sessions"], dev["transcripts"], dev["calls_median"]), (3, 2, 4))
        self.assertEqual(dev["calls_before_first_edit_median"], 2.5)  # 3 in the first session, 2 in the second
        self.assertEqual((dev["first_search_lp"], dev["sessions_with_search"]), (1, 2))

    def test_fix_plan_of_an_older_version_leaves_planned_unknown(self):
        events = [{k: v for k, v in e.items() if k != "known"} for e in EVENTS]
        tasks = run_numbers.numbers("old", run_numbers.load(str(write_stage(self.folder / "old", events))), lambda _sid: None)["tasks"]
        self.assertEqual(tasks, {"planned": None, "final": 4, "fix_tasks_per_planned": None, "longest_chain": None})

    def test_phases_of_a_feature_add_up(self):
        for phase in ("01-a", "02-b"):
            write_stage(self.folder / "big" / "phases" / phase)
        n = run_numbers.numbers("big", run_numbers.load(str(self.folder / "big")), lambda _sid: None)
        self.assertEqual((n["cost"]["total_usd"], n["tasks"]["planned"], n["reviews"]["all"]), (13.0, 6, 6))
        self.assertEqual(n["reviews"]["by_round"]["1"]["all"], 2)  # task-1 of one phase is not task-1 of the other

    def test_the_criteria_that_fix_rounds_changed_add_up_over_the_phases(self):
        feature = self.folder / "crit"
        entry = parse_line("- L7 2026-12-30 [bug] rows | done: a cut run keeps every row | from: demo")
        assert entry is not None
        rounds = {
            "01-a": "C1: the run keeps no row. C2: the total is 6.",
            "02-b": "C1: the run keeps every row. C2: the total is 5. C3: a log.",
            "03-c": "C1: the run keeps every row. C2: the total is 7.",
        }
        for name, done in rounds.items():
            stage = write_stage(feature / "phases" / name)
            task = stage / "task-1.md"
            task.write_text("# task-1: L7 rows\nDone: C1: the run keeps every row. C2: the total is 5.\n", encoding="utf-8")
            before = plan_criteria.snapshot(str(stage))
            task.write_text(f"# task-1: L7 rows\nDone: {done}\n", encoding="utf-8")
            plan_criteria.note(str(stage), [entry], before)  # the record as a fix round of the plan review writes it
        n = run_numbers.numbers("crit", run_numbers.load(str(feature)), lambda _sid: None)
        row = "criteria changed by fix rounds"
        self.assertEqual((n["criteria_changed"], run_numbers_table.cells(n)["Plan review"][row]), (3, "3"))
        only_longer = run_numbers.numbers("b", run_numbers.load(str(feature / "phases" / "02-b")), lambda _sid: None)
        self.assertEqual(run_numbers_table.cells(only_longer)["Plan review"][row], "0")
        self.assertIsNone(self.found["criteria_changed"])
        self.assertEqual(run_numbers_table.cells(self.found)["Plan review"][row], "no fix round recorded")

    def test_events_as_the_driver_writes_them_are_read(self):
        stage = write_stage(self.folder / ".work" / "live", [], [session("a1", "dev", "haiku", 0.1), session("a2", "reviewer", "haiku", 0.2)])
        for tid in ("task-1", "task-2"):
            (stage / f"{tid}.md").write_text(f"# {tid}: x\nPredicted paths: a.x\nTest: true\nDone: it works\n", encoding="utf-8")
        log = str(stage / "orch.jsonl")
        for step_id, role, verdict in (("a1", DEV, "DONE"), ("a2", REVIEWER, "FAIL")):
            a = types.SimpleNamespace(dir=str(self.folder), stage="live", orch_events=read_jsonl(log))
            cli_orch._record_dispatch(a, log, a.orch_events, steps_dispatch.dispatch_task(a, {"id": "task-1"}, step_id, role))
            with open(log, "a", encoding="utf-8") as f:
                f.write(
                    json.dumps({"ev": "report", "id": step_id, "task": "task-1", "role": role, "verdict": verdict, "t": read_jsonl(log)[-1]["t"] + MINUTE})
                    + "\n"
                )
        self.assertIs(read_jsonl(log)[0][HANDOFF_ASKED_KEY], True)
        found = run_numbers.numbers("live", run_numbers.load(str(stage)), lambda _sid: None)
        self.assertEqual((found["reviews"]["failed"], found["reviews"]["all"]), (1, 1))
        self.assertEqual({r: v["sessions"] for r, v in found["cost"]["by_role"].items()}, {"dev": 1, "reviewer": 1})
        self.assertGreater(found["time"]["steps_running_average"], 0)
        self.assertEqual((found["escalations"]["all"], found["tasks"]["final"]), (0, 5))

    def test_two_features_print_side_by_side(self):
        one = write_stage(self.folder / "one")
        two = write_stage(self.folder / "two", EVENTS[:2], [session("a1", "ops", "haiku", 0.25)], "")
        out, _ = self.printed(one, two)
        rows = {" ".join(line.split()) for line in out.splitlines()}
        self.assertLessEqual(
            {"one two", "total $6.50 $0.25", "ops - $0.25, 1 session", "planned -> final 3 -> 4 0 -> 0", "round 3, failed 0 of 1, 2 late findings -"}, rows
        )

    def test_json_holds_one_object_per_feature(self):
        out, _ = self.printed(write_stage(self.folder / "one"), "--json")
        (feature,) = json.loads(out)
        self.assertEqual((feature["feature"], feature["merges"]["merges"]), ("one", 2))

    def test_a_folder_without_records_is_an_error(self):
        out, err = self.printed(self.folder, code=2)
        self.assertEqual(out, "")
        self.assertIn("no run records", err)


if __name__ == "__main__":
    unittest.main()
