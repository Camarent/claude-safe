"""The second look of an examiner (exam_again): the scripts run again without a model, then one session that reads only what the fix round brought."""

import argparse
import contextlib
import io
import json
import shlex
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline import exam_again, exam_rerun, exam_scripts, examiner, merged_tests, open_findings, plan_start_gate, sandbox_host, verdicts
from pipeline.configuration import project
from pipeline.configuration.entry_flow import EXAM_DIFF_INLINE_MAX, RERUN_FIXED, RERUN_NOT_RUN, RERUN_THERE
from pipeline.exam_scripts import Shown
from pipeline.util import read_jsonl
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import FAULT, L7, L8, THERE, FixRoundDrive, report, sha_of
from tests.support.tmpdirs import tracked_mkdtemp

LOOK, AGAIN = "audit-exam-L7", "audit-exam-L7-2"
PROVED = {**FAULT, "script_sha256": sha_of(THERE)}  # as `cs-report write` leaves it in the report
FIX = ("task-2", "L7: keep the rows", "Origin: fix-plan\nAnswers: audit-exam-L7/E1")


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


class SecondLookTest(FixRoundDrive, unittest.TestCase):
    """The stage driven to its end; the steps of the second look run their real command."""

    def setUp(self):
        super().setUp()
        self.plans = {"fix-plan-1": [FIX]}
        self.stage = Path(self.d, ".work/s")
        self.ran: dict[str, dict] = {}
        scripts = self.stage / "exam" / "L7"
        scripts.mkdir(parents=True)
        (scripts / "E1.sh").write_text(THERE, encoding="utf-8")
        off = mock.patch.object(exam_again, "_off_branch", return_value="")  # the stage is no repo; BranchTest has one
        off.start()
        self.addCleanup(off.stop)

    def answer(self, d, text):
        judged = [look for look in self.looks(d) or [self.step_of(d)] if "exam_blocks.py" not in d["prompt"]]
        self.ran |= dict.fromkeys(judged, d)
        if "exam_rerun.py" in d["prompt"] and d["agent"] == "script":
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                exam_rerun.main(shlex.split(d["prompt"])[3:])
            text = out.getvalue()
        return super().answer(d, text)

    def look(self, finding=None, answers=None):
        return self.drive({LOOK: [report("partly met", finding or PROVED, word="FIXES")], **(answers or {})})

    def event(self, step):
        log = (self.stage / "orch.jsonl").read_text(encoding="utf-8").splitlines()
        return next(e for e in map(json.loads, reversed(log)) if e["ev"] == "report" and e["task"] == step)

    def test_a_fixed_finding_gets_one_session_after_the_rerun(self):
        order, _ = self.look()
        self.assertLess(order.index("task-2"), order.index("exam-rerun-2"))
        self.assertLess(order.index("exam-rerun-2"), order.index(AGAIN))
        again = self.ran[AGAIN]
        self.assertEqual(again["agent"], "examiner")
        self.assertIn("its script on the fixed code: fixed (GONE: 3 rows out)", again["prompt"])
        self.assertIn(FAULT["text"], again["prompt"])
        self.assertIn("- task-2: y", again["prompt"])
        self.assertNotIn("...stage/", again["prompt"])  # no diff of the whole stage
        self.assertEqual(self.event(AGAIN)["verdict"], "CLEAN")

    def test_the_fix_task_must_answer_the_examiners_finding(self):
        """The brief of the fix plan asks for the finding by its id, and a task that names none is refused."""
        self.look()
        evs = read_jsonl(str(self.stage / "orch.jsonl"))
        plan = next(e for e in evs if e["ev"] == "dispatch" and e["task"] == "fix-plan-1")
        self.assertTrue(plan["findings_only"])
        self.assertEqual([open_findings.ref(row) for row in plan["findings_asked"]], [f"{LOOK}/E1"])
        before = evs[: evs.index(plan) + 1]  # as the start check sees it: no task of the round has started
        (self.stage / "TASKS.md").write_text("## Tasks\n- task-1 t - review: task\n- task-2 t - review: task\n", encoding="utf-8")
        for answers, want in (("Answers: audit-exam-L7/E1\n", []), ("", ["fix-cover:", "fix-extra:"])):
            with self.subTest(answers):
                (self.stage / "task-2.md").write_text(f"# task-2: t\nOrigin: fix-plan\nEntry: L7\n{answers}\nDone: y\n", encoding="utf-8")
                found = plan_start_gate.fix_round_problems(str(self.stage), before, "fix-plan-1")
                self.assertEqual([p.split()[0] for p in found], want, found)

    def test_a_finding_still_there_files_nothing_and_opens_no_second_round(self):
        Path(self.d, "broken").touch()
        order, _ = self.look()
        self.assertFalse([s for s in order if s.startswith(("file-findings", "fix-plan-2"))], order)

    def test_a_skipped_second_look_opens_no_second_round_and_files_nothing(self):
        """Its FIXES stays the last verdict in the log after the owner's skip."""
        Path(self.d, "broken").touch()
        self.look()
        self.go("skip", "--step", AGAIN)
        order, _ = self.drive()
        self.assertTrue(order)
        self.assertFalse([s for s in order if s.startswith(("file-findings", "fix-plan", "audit-exam"))], order)

    def test_a_finding_still_there_is_fixes_without_a_model_and_goes_to_the_lead(self):
        Path(self.d, "broken").touch()
        order, message = self.look()
        self.assertEqual(self.ran[AGAIN]["agent"], "script")
        event = self.event(AGAIN)
        self.assertEqual((event["role"], event["verdict"]), ("examiner", "FIXES"))
        self.assertIn(FAULT["text"], event["reason"])
        self.assertEqual((order[-1], order.count("fix-plan-1")), ("ask_main", 1))
        self.assertIn(AGAIN, message)
        self.assertIn(f"delete it in {self.stage.resolve()}/exam/L7, and an examiner judges the case. Then retry {AGAIN}", message)
        self.assertIn(FAULT["text"], (self.stage / "audits" / f"{AGAIN}.md").read_text(encoding="utf-8"))

    def test_the_lead_fixes_it_and_the_scripts_run_again_on_the_new_head(self):
        Path(self.d, "broken").touch()
        heads = mock.patch.object(exam_again, "_head", side_effect=lambda *_: "new" if not Path(self.d, "broken").exists() else "old")
        with heads:
            self.look()
            Path(self.d, "broken").unlink()
            self.go("retry", "--step", AGAIN)
            order, _ = self.drive()
        self.assertEqual(order[:3], ["exam-rerun-2", "exam-s1-2", AGAIN])
        self.assertEqual(self.ran[AGAIN]["agent"], "examiner")

    def test_a_retry_runs_the_scripts_again_on_the_same_head(self):
        Path(self.d, "broken").touch()
        self.look()
        self.go("retry", "--step", AGAIN)
        order, _ = self.drive()
        self.assertEqual(order[:2], ["exam-rerun-2", AGAIN])  # still there: the script ends it again
        self.assertEqual(self.ran[AGAIN]["agent"], "script")
        (self.stage / "exam/L7/E1.sh").unlink()  # what the message says to do with a wrong script
        self.go("retry", "--step", AGAIN)
        order, _ = self.drive()
        self.assertEqual(order[:3], ["exam-rerun-2", "exam-s1-2", AGAIN])
        self.assertEqual(self.ran[AGAIN]["agent"], "examiner")
        self.assertIn("E1 needs one script", self.ran[AGAIN]["prompt"])

    def test_a_script_that_changed_after_the_report_does_not_run(self):
        (self.stage / "exam/L7/E1.sh").write_text("#!/bin/sh\ntouch ran\necho 'GONE: x'\n", encoding="utf-8")
        self.look()
        self.assertFalse(Path(self.d, "ran").exists())
        self.assertIn(
            f"its script on the fixed code: {RERUN_NOT_RUN} (proof changed: the script or its helper folder is not the one", self.ran[AGAIN]["prompt"]
        )

    def test_a_new_finding_of_the_second_look_is_asked_and_its_script_runs_on_a_retry(self):
        new = THERE.replace("broken", "broken7").replace("3 rows out", "7 gone")
        (self.stage / "exam/L7/E7.sh").write_text(new, encoding="utf-8")
        seven = {**FAULT, "id": "E7", "text": "total: 7 rows lost", "script_sha256": sha_of(new)}
        second = report("partly met", seven, word="FIXES", earlier=[{"id": "E1", "answer": "fixed", "reason": "ran"}])
        self.look(answers={AGAIN: [second]})
        self.go("retry", "--step", AGAIN)
        self.drive()
        prompt = self.ran[AGAIN]["prompt"]
        self.assertIn("total: 7 rows lost\n  its script on the fixed code: fixed (GONE: 7 gone)", prompt)
        self.assertIn(FAULT["text"], prompt)

    def test_a_script_that_cannot_run_is_left_to_the_examiner(self):
        text = "#!/bin/sh\nexit 3\n"
        (self.stage / "exam/L7/E1.sh").write_text(text, encoding="utf-8")
        self.look({**FAULT, "script_sha256": sha_of(text)})
        self.assertEqual(self.ran[AGAIN]["agent"], "examiner")
        self.assertIn(f"its script on the fixed code: {RERUN_NOT_RUN} (exit 3", self.ran[AGAIN]["prompt"])

    def test_an_entry_without_a_blocking_finding_gets_no_second_look(self):
        order, _ = self.look()
        self.assertIn("audit-exam-L8", order)
        self.assertNotIn("audit-exam-L8-2", order)
        self.assertNotIn("audit-exam-L8", self.ran["exam-rerun-2"]["prompt"])
        self.plans = {}

    def test_no_blocking_finding_at_all_gives_no_rerun(self):
        order, _ = self.drive()
        self.assertFalse([s for s in order if s.startswith(("exam-rerun", "fix-plan")) or s.endswith("-2")], order)

    def test_a_scenario_the_first_look_could_not_run_is_asked_again(self):
        first = report("partly met", FAULT, word="FIXES", unchecked=["the phone: no device"])
        self.drive({LOOK: [first]})
        self.assertIn("could not check these: (1) the phone: no device", self.ran[AGAIN]["prompt"])


class DropTest(unittest.TestCase):
    def test_a_finding_the_plan_dropped_as_wrong_is_judged_by_the_examiner(self):
        d = tracked_mkdtemp()
        stage = Path(d, ".work", "s")
        (stage / "feedback").mkdir(parents=True)
        (stage / "feedback" / "entries.md").write_text(L7 + "\n", encoding="utf-8")
        (stage / "audits").mkdir()
        (stage / "audits" / f"{LOOK}.md").write_text(report("partly met", FAULT, word="FIXES"), encoding="utf-8")
        (stage / "audits" / "exam-rerun-L7.json").write_text(json.dumps({"head": "", "findings": {"E1": {"state": RERUN_THERE, "said": "FAULT: x"}}}), "utf-8")
        a = argparse.Namespace(dir=d, stage="s")
        row = {"id": "E1", "audit": LOOK, "severity": "high", "place": "", "text": "x"}
        drop = {"ev": "report", "task": "fix-plan-1", "findings_dropped": [{"id": f"{LOOK}/E1", "reason": "the base does it too"}]}
        for evs, agent in (([], "script"), ([drop], "examiner")):
            with self.subTest(agent):
                found = exam_again.second_steps(a, project(d), evs, [(LOOK, [row])], "why")[0]
                self.assertEqual(found["agent"], agent)
        self.assertIn("the fix plan left it out as wrong: the base does it too", found["prompt"])

    def test_a_long_fix_diff_counts_for_what_the_session_reads(self):
        d = tracked_mkdtemp()
        audits = Path(d, ".work", "s", "audits")
        audits.mkdir(parents=True)
        (audits / f"{LOOK}.md").write_text(report("partly met", FAULT, word="FIXES"), encoding="utf-8")
        (audits / "exam-rerun-L7.json").write_text(json.dumps({"head": "", "findings": {"E1": {"state": RERUN_FIXED, "said": "GONE: x"}}}), "utf-8")
        row = {"id": "E1", "audit": LOOK, "severity": "high", "place": "", "text": "x"}
        seen = []
        for size in (EXAM_DIFF_INLINE_MAX, EXAM_DIFF_INLINE_MAX + 1):
            (audits / "exam-fix-L7.diff").write_text("x" * size, encoding="utf-8")
            with mock.patch.object(exam_again.exam_looks, "steps", side_effect=lambda _a, _c, _e, looks, *_: seen.extend(looks) or []):
                exam_again.second_steps(argparse.Namespace(dir=d, stage="s"), project(d), [], [(LOOK, [row])], "why")
        for look in seen:
            self.assertGreater(look.chars, EXAM_DIFF_INLINE_MAX)
        self.assertEqual(seen[1].chars, len(seen[1].text) + EXAM_DIFF_INLINE_MAX + 1)


class VerdictTest(unittest.TestCase):
    """The report the script writes when a fault is still there: E1 is, E2 is fixed, E3 is there and the plan dropped it as wrong."""

    def setUp(self):
        self.d = tracked_mkdtemp()
        self.stage = Path(self.d, ".work", "s")
        (self.stage / "audits").mkdir(parents=True)
        (self.stage / "reports").mkdir()
        found = [{**FAULT, "id": f"E{n}", "text": f"fault {n}"} for n in (1, 2, 3)]
        (self.stage / "audits" / f"{LOOK}.md").write_text(report("partly met", *found, word="FIXES"), encoding="utf-8")
        states = {"E1": (RERUN_THERE, "FAULT: 1"), "E2": (RERUN_FIXED, "GONE: 2"), "E3": (RERUN_THERE, "FAULT: 3")}
        record = {"head": "x", "findings": {name: {"state": state, "said": said} for name, (state, said) in states.items()}}
        (self.stage / "audits" / "exam-rerun-L7.json").write_text(json.dumps(record), encoding="utf-8")
        asked = [{"id": f["id"], "audit": LOOK, "severity": "high", "place": "", "text": f["text"]} for f in found]
        events = [
            {"ev": "report", "id": "a1", "task": "fix-plan-1", "findings_dropped": [{"id": f"{LOOK}/E3", "reason": "the base does it too"}]},
            {"ev": "dispatch", "id": "a2", "task": AGAIN, "findings_asked": asked},
        ]
        (self.stage / "orch.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")

    def test_the_command_writes_it_and_exits_0(self):
        path = self.stage / "reports" / "report-a2.md"
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(exam_rerun.main(["verdict", "--dir", self.d, "--stage", "s", "--report", str(path), LOOK]), 0)
        text = path.read_text(encoding="utf-8")
        self.assertEqual(out.getvalue().strip(), text.strip())
        self.assertEqual(verdicts.verdict("examiner", text)[0], "FIXES")
        self.assertEqual([f["id"] for f in examiner.blocking_findings(text)], ["E1"])
        self.assertEqual(open_findings.answers(text), {"E1": "open", "E2": "fixed", "E3": "open"})


class FixDiffTest(unittest.TestCase):
    """The diff of a fix round with two entries, in a real repo."""

    def git(self, *args):
        done = subprocess.run(["git", "-C", self.d, "-c", "user.name=t", "-c", "user.email=t@t", *args], check=True, capture_output=True, text=True)
        return done.stdout.strip()

    def commit(self, **files):
        for name, text in files.items():
            Path(self.d, f"{name}.txt").write_text(text, encoding="utf-8")
        self.git("add", "-A", "--", "*.txt")
        self.git("commit", "-qm", "x")
        return self.git("rev-parse", "HEAD")

    def setUp(self):
        self.d = tracked_mkdtemp()
        self.git("init", "-q", "-b", "stage/s")
        self.commit(a="1\n")
        self.head = self.commit(stage="what the first look judged\n")
        self.stage = Path(self.d, ".work", "s")
        for name in ("feedback", "audits"):
            (self.stage / name).mkdir(parents=True)
        (self.stage / "feedback" / "entries.md").write_text(f"{L7}\n{L8}\n", encoding="utf-8")
        (self.stage / "TASKS.md").write_text("".join(f"- task-{n} t - review: task\n" for n in (1, 2, 3, 4)).join(("## Tasks\n", "\n")), encoding="utf-8")
        for tid, entry in (("task-2", "L7"), ("task-3", "L8"), ("task-4", "")):
            head = f"Entry: {entry}\n" if entry else ""
            (self.stage / f"{tid}.md").write_text(f"# {tid}: t\nOrigin: fix-plan\n{head}\nDone: {tid} holds\n", encoding="utf-8")
        text = report("partly met", FAULT, word="FIXES").replace("abcdef1", self.head[:12])
        (self.stage / "audits" / f"{LOOK}.md").write_text(text, encoding="utf-8")
        self.commit(mine="fix of L7\n", both="both\n", other="fix of L8\n", sweep="a note\n")
        record = {"tasks": {"task-2": ["mine.txt", "both.txt"], "task-3": ["other.txt", "both.txt"], "task-4": ["sweep.txt", "other.txt"]}, "green": {}}
        (self.stage / merged_tests.MERGED_FILES_LOG).write_text(json.dumps(record), encoding="utf-8")
        self.evs = [{"ev": "dispatch", "id": "a1", "task": "fix-plan-1", "role": "architect", "known": ["task-1"]}]
        self.a = argparse.Namespace(dir=self.d, stage="s")
        self.cfg = {**project(self.d), "branch_work": "stage/s"}

    def diff(self):
        self.record()
        return (self.stage / "audits" / "exam-fix-L7.diff").read_text(encoding="utf-8")

    def record(self, **runs):
        """The record of L7 with `run_again` faked, its keywords RUNS."""
        runs = runs or {"return_value": Shown(RERUN_NOT_RUN, "x")}
        with mock.patch.object(exam_again, "run_again", **runs) as run:
            return exam_again.record(self.a, self.cfg, LOOK, self.evs, time.monotonic() + 60), run

    def test_it_starts_at_the_first_look_and_leaves_out_what_only_the_other_entry_changed(self):
        text = self.diff()
        for name in ("mine.txt", "both.txt", "sweep.txt"):
            self.assertIn(f"+++ b/{name}", text)
        for name in ("other.txt", "stage.txt", "a.txt"):
            self.assertNotIn(name, text)

    def test_the_scripts_run_again_when_only_the_branch_moved(self):
        self.evs += [{"ev": "dispatch", "id": "a2", "task": "exam-rerun-2"}, {"ev": "report", "id": "a2", "task": "exam-rerun-2", "verdict": "DONE"}]
        self.record()
        before = len(self.evs)
        exam_again.rerun_steps(self.a, self.cfg, self.evs, [LOOK])
        self.assertEqual(len(self.evs), before)
        self.commit(mine="a fix by hand\n")
        exam_again.rerun_steps(self.a, self.cfg, self.evs, [LOOK])
        self.assertEqual([(e["ev"], e["task"]) for e in self.evs[before:]], [("retry", "exam-rerun-2")])

    def test_the_brief_says_how_the_scripts_ran(self):
        row = {"id": "E1", "audit": LOOK, "severity": "high", "place": "", "text": "x"}
        for state, want in (
            (sandbox_host.BOXED, None),
            (sandbox_host.OPEN_NETWORK, "the network of the user open"),
            (sandbox_host.UNBOXED, "without a sandbox"),
        ):
            with self.subTest(state), mock.patch.object(exam_scripts, "host", return_value=sandbox_host.Host(state, "the reason")):
                prompt = exam_again.prompt(self.a, self.evs, LOOK, [row], {})
                self.assertEqual("(the reason)" in prompt, want is not None)
                self.assertIn(want or "", prompt)

    def test_on_another_commit_no_script_runs(self):
        for args, ran in ((("checkout", "-q", "stage/s"), True), (("checkout", "-q", "-b", "other", "HEAD~1"), False)):
            with self.subTest(args):
                self.git(*args)
                found, run = self.record(return_value=Shown(RERUN_THERE, "FAULT: x"))
                self.assertEqual(run.called, ran)
                self.assertEqual(found["E1"].state, RERUN_THERE if ran else RERUN_NOT_RUN)
        self.assertIn("not at the head of stage/s", found["E1"].said)

    def test_the_brief_holds_the_diff_or_names_its_file(self):
        path = self.stage / "audits" / "exam-fix-L7.diff"
        self.record()
        row = {"id": "E1", "audit": LOOK, "severity": "high", "place": "", "text": "x"}
        prompt = exam_again.prompt(self.a, self.evs, LOOK, [row], {})
        self.assertIn("+++ b/mine.txt", prompt)
        self.assertIn("only the fix tasks of other entries changed: other.txt. A commit by hand", prompt)
        self.assertIn("- task-2: task-2 holds", prompt)
        self.assertNotIn("task-3 holds", prompt)
        path.write_text("x" * 40000, encoding="utf-8")
        self.assertIn(f"is in the file {path} (40000 characters)", exam_again.prompt(self.a, self.evs, LOOK, [row], {}))
        path.write_text("", encoding="utf-8")
        (self.stage / "audits" / "exam-rerun-L7.json").unlink()
        self.assertIn("could not be made", exam_again.prompt(self.a, self.evs, LOOK, [row], {}))


if __name__ == "__main__":
    unittest.main()
