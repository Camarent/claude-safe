"""Pause hook of the auto-fixer: the supervise loop with stub driver, fixer, ask reader and recorder."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import entry, fixer_hook, fixer_metrics
from pipeline.configuration import (
    BLOCKED_FILE,
    EV_FIXER_RUN,
    EXIT_BLOCKED,
    EXIT_OK,
    FIX_FIXED,
    FIX_NEEDS_LEAD,
    FIX_PARTIAL,
    FIX_REPORT_NAME,
    FIX_RUN_FAILED,
    FIXER_FALLBACK_ASK,
    FIXES_DIR,
    METRICS_LOG,
    ORCH_LOG,
    PHASES_DIR,
    TASKS_FILE,
)
from pipeline.fixer_hook import (
    FixerSettings,
    _close_covers,
    block_digest,
    blocked_dir,
    read_open_asks,
    record_to_stage,
    report_path,
    supervise,
)
from pipeline.fixer_report import uncommitted_note
from pipeline.util import read_jsonl

ON = FixerSettings(enabled=True, max_runs=2)


def _header(ask_id, status):
    return f"ask id: {ask_id}\nstep: s1\ncause: code\nstatus: {status}\nproof command: pytest\n\nbody\n"


class Stub:
    """Scripted driver exit codes and open asks; a fixer that writes one report per ask with the given status."""

    def __init__(self, stage, driver_codes, asks_per_pause, status=FIX_FIXED, write_reports=True, usage=None):
        self.stage = stage
        self.usage = usage  # the usage dict the fixer session returns; None: the stub reports no usage
        self.driver_codes = list(driver_codes)
        self.asks_per_pause = list(asks_per_pause)
        self.status = status
        self.write_reports = write_reports
        self.calls = []
        self.active = None  # "driver" while the driver stub runs; the fixer stub asserts it is None
        self.records = []
        self.overlap = False

    def run_driver(self):
        self.calls.append("driver")
        if self.active is not None:
            self.overlap = True
        self.active = "driver"
        code = self.driver_codes.pop(0)
        self.active = None
        return code

    def run_fixer(self, stage, asks, reports, brief=""):
        self.calls.append("fixer")
        if self.active is not None:
            self.overlap = True
        self.active = "fixer"
        self.fixer_args = (stage, list(asks), list(reports))
        if self.write_reports:
            os.makedirs(os.path.join(stage, FIXES_DIR), exist_ok=True)
            for ask in asks:
                with open(report_path(stage, ask), "w", encoding="utf-8") as fh:
                    fh.write(_header(ask, self.status))
        self.active = None
        return self.usage

    def read_asks(self, stage):
        self.calls.append("asks")
        return self.asks_per_pause.pop(0) if self.asks_per_pause else []

    def record(self, stage, asks, start, end, status, usage=None, block_digest="", extra=False):
        self.calls.append("record")
        self.records.append((stage, list(asks), start, end, status))
        record_to_stage(stage, asks, start, end, status, usage, block_digest, extra)

    def supervise(self, settings=ON):
        return supervise(self.stage, self.stage, self.run_driver, self.run_fixer, self.read_asks, settings, self.record)


class FixerHookTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stage = os.path.join(tmp.name, "stage-x")
        os.makedirs(self.stage)

    def test_block_runs_one_fixer_then_relaunches_driver(self):
        stub = Stub(self.stage, [EXIT_BLOCKED, EXIT_OK], [["a1"]])
        self.assertEqual(stub.supervise(), EXIT_OK)
        self.assertEqual(stub.calls, ["driver", "asks", "fixer", "record", "driver"])
        self.assertEqual(stub.fixer_args[0], self.stage)
        self.assertEqual(stub.fixer_args[1], ["a1"])
        self.assertEqual(stub.fixer_args[2], [os.path.join(self.stage, FIXES_DIR, FIX_REPORT_NAME.format(ask_id="a1"))])

    def test_record_once_per_fixer_run_with_status(self):
        stub = Stub(self.stage, [EXIT_BLOCKED, EXIT_OK], [["a1"]])
        stub.supervise()
        self.assertEqual(len(stub.records), 1)
        recorded_stage, asks, start, end, status = stub.records[0]
        self.assertEqual((recorded_stage, asks, status), (self.stage, ["a1"], FIX_FIXED))
        self.assertLessEqual(start, end)

    def test_fixer_row_carries_session_tokens_and_cost(self):
        usage = {"input": 10, "output": 5, "cache_read": 3, "cache_write": 2, "cost_usd": 0.5}
        stub = Stub(self.stage, [EXIT_BLOCKED, EXIT_OK], [["a1"]], usage=usage)
        supervise(self.stage, self.stage, stub.run_driver, stub.run_fixer, stub.read_asks, ON, record_to_stage)
        rows = [r for r in read_jsonl(os.path.join(self.stage, METRICS_LOG)) if r["ev"] == EV_FIXER_RUN]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["tokens"], rows[0]["cost_usd"]), (20, 0.5))

    def test_partial_same_ask_reruns_fixer_up_to_max_runs(self):
        stub = Stub(self.stage, [EXIT_BLOCKED, EXIT_BLOCKED, EXIT_BLOCKED], [["a1"], ["a1"], ["a1"]], status=FIX_PARTIAL)
        self.assertEqual(stub.supervise(FixerSettings(enabled=True, max_runs=2)), EXIT_BLOCKED)
        self.assertEqual(stub.calls.count("fixer"), 2)
        self.assertEqual(stub.calls.count("driver"), 3)

    def test_partial_same_ask_stops_after_one_run_when_max_runs_one(self):
        stub = Stub(self.stage, [EXIT_BLOCKED, EXIT_BLOCKED], [["a1"], ["a1"]], status=FIX_PARTIAL)
        self.assertEqual(stub.supervise(FixerSettings(enabled=True, max_runs=1)), EXIT_BLOCKED)
        self.assertEqual(stub.calls.count("fixer"), 1)
        self.assertEqual(stub.calls.count("driver"), 2)

    def test_needs_lead_stops_without_relaunch(self):
        stub = Stub(self.stage, [EXIT_BLOCKED], [["a1"]], status=FIX_NEEDS_LEAD)
        self.assertEqual(stub.supervise(), EXIT_BLOCKED)
        self.assertEqual(stub.calls, ["driver", "asks", "fixer", "record"])

    def test_missing_report_counts_failed_and_stops(self):
        stub = Stub(self.stage, [EXIT_BLOCKED], [["a1"]], write_reports=False)
        self.assertEqual(stub.supervise(), EXIT_BLOCKED)
        self.assertEqual(stub.records[0][4], "failed")
        self.assertEqual(stub.calls, ["driver", "asks", "fixer", "record"])

    def test_disabled_never_runs_fixer(self):
        stub = Stub(self.stage, [EXIT_BLOCKED], [["a1"]])
        self.assertEqual(stub.supervise(FixerSettings(enabled=False, max_runs=2)), EXIT_BLOCKED)
        self.assertNotIn("fixer", stub.calls)
        self.assertNotIn("asks", stub.calls)

    def test_max_runs_zero_never_runs_fixer(self):
        stub = Stub(self.stage, [EXIT_BLOCKED], [["a1"]])
        self.assertEqual(stub.supervise(FixerSettings(enabled=True, max_runs=0)), EXIT_BLOCKED)
        self.assertNotIn("fixer", stub.calls)

    def test_other_exit_code_returned_without_fixer(self):
        stub = Stub(self.stage, [3], [["a1"]])
        self.assertEqual(stub.supervise(), 3)
        self.assertEqual(stub.calls, ["driver"])

    def test_a_usage_error_or_an_interrupt_is_not_relaunched_and_a_crash_is(self):
        for code in (2, 130, 143, -2, -15, EXIT_OK):
            with self.subTest(code=code):
                self.assertFalse(fixer_hook.is_crash(code))
        for code in (1, -9, -11, 137):
            with self.subTest(code=code):
                self.assertTrue(fixer_hook.is_crash(code))

    def test_block_without_open_asks_returns_code(self):
        stub = Stub(self.stage, [EXIT_BLOCKED], [[]])
        self.assertEqual(stub.supervise(), EXIT_BLOCKED)
        self.assertEqual(stub.calls, ["driver", "asks"])

    def test_driver_and_fixer_never_overlap(self):
        stub = Stub(self.stage, [EXIT_BLOCKED, EXIT_BLOCKED, EXIT_OK], [["a1"], ["a2"]])
        self.assertEqual(stub.supervise(), EXIT_OK)
        self.assertFalse(stub.overlap)
        self.assertEqual(stub.calls.count("fixer"), 2)
        self.assertEqual(stub.calls[:5], ["driver", "asks", "fixer", "record", "driver"])

    def _write_block(self, text):
        with open(os.path.join(self.stage, BLOCKED_FILE), "w", encoding="utf-8") as fh:
            fh.write(text)

    def _stored_rows(self):
        return [r for r in read_jsonl(os.path.join(self.stage, METRICS_LOG)) if r["ev"] == EV_FIXER_RUN]

    def test_needs_lead_block_gets_no_new_session_after_relaunch(self):
        self._write_block("a1: dev BLOCKED\n")
        Stub(self.stage, [EXIT_BLOCKED], [["a1"]], status=FIX_NEEDS_LEAD).supervise()
        again = Stub(self.stage, [EXIT_BLOCKED], [["a1"]], status=FIX_FIXED)
        self.assertEqual(again.supervise(), EXIT_BLOCKED)
        self.assertNotIn("fixer", again.calls)

    def test_changed_block_text_after_needs_lead_gets_a_session(self):
        self._write_block("a1: dev BLOCKED\n")
        Stub(self.stage, [EXIT_BLOCKED], [["a1"]], status=FIX_NEEDS_LEAD).supervise()
        self._write_block("a1: dev BLOCKED again, with a new reason\n")
        again = Stub(self.stage, [EXIT_BLOCKED, EXIT_OK], [["a1"]], status=FIX_FIXED)
        self.assertEqual(again.supervise(), EXIT_OK)
        self.assertIn("fixer", again.calls)

    def test_max_runs_counts_stored_runs_across_a_relaunch(self):
        self._write_block("a1: dev BLOCKED\n")
        first = Stub(self.stage, [EXIT_BLOCKED] * 3, [["a1"]] * 3, status=FIX_PARTIAL)
        first.supervise(FixerSettings(enabled=True, max_runs=2))
        self.assertEqual(first.calls.count("fixer"), 2)
        again = Stub(self.stage, [EXIT_BLOCKED], [["a1"]], status=FIX_PARTIAL)
        self.assertEqual(again.supervise(FixerSettings(enabled=True, max_runs=2)), EXIT_BLOCKED)
        self.assertNotIn("fixer", again.calls)

    def test_fixer_that_raises_is_recorded_as_failed_and_reraised(self):
        self._write_block("a1: dev BLOCKED\n")
        stub = Stub(self.stage, [EXIT_BLOCKED], [["a1"]])

        def crashing_fixer(stage, asks, reports, brief=""):
            raise RuntimeError("fixer session died")

        with self.assertRaises(RuntimeError):
            supervise(self.stage, self.stage, stub.run_driver, crashing_fixer, stub.read_asks, ON, record_to_stage)
        self.assertEqual([r["status"] for r in self._stored_rows()], [FIX_RUN_FAILED])

    def test_no_session_states_its_reason_in_one_stderr_line(self):
        self._write_block("a1: dev BLOCKED\n")
        Stub(self.stage, [EXIT_BLOCKED], [["a1"]], status=FIX_NEEDS_LEAD).supervise()
        again = Stub(self.stage, [EXIT_BLOCKED], [["a1"]])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(again.supervise(), EXIT_BLOCKED)
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("a1", lines[0])
        self.assertIn(FIX_NEEDS_LEAD, lines[0])

    def test_fix_report_needs_lead_on_same_block_gets_no_new_session(self):
        self._write_block("a1: dev BLOCKED\n")
        fixer_metrics.record_run(self.stage, ask_ids=["a1"], start=0, end=1, status=FIX_PARTIAL, block_digest=block_digest(self.stage))
        os.makedirs(os.path.join(self.stage, FIXES_DIR), exist_ok=True)
        with open(report_path(self.stage, "a1"), "w", encoding="utf-8") as fh:
            fh.write(_header("a1", FIX_NEEDS_LEAD))
        again = Stub(self.stage, [EXIT_BLOCKED], [["a1"]])
        self.assertEqual(again.supervise(), EXIT_BLOCKED)
        self.assertNotIn("fixer", again.calls)

    def test_stuck_ask_does_not_block_a_new_ask_in_the_same_pause(self):
        self._write_block("a1: dev BLOCKED\nb2: dev BLOCKED\n")
        Stub(self.stage, [EXIT_BLOCKED], [["a1"]], status=FIX_NEEDS_LEAD).supervise()
        again = Stub(self.stage, [EXIT_BLOCKED, EXIT_OK], [["a1", "b2"]], status=FIX_FIXED)
        self.assertEqual(again.supervise(), EXIT_OK)
        self.assertEqual(again.fixer_args[1], ["b2"])
        self.assertEqual(again.records[-1][1], ["b2"])


def _decision_fixer(decision):
    """A fixer stub whose fixed reports carry one decision line after the header."""

    def run_fixer(stage, asks, reports, brief=""):
        os.makedirs(os.path.join(stage, FIXES_DIR), exist_ok=True)
        for ask, path in zip(asks, reports, strict=True):
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(f"ask id: {ask}\nstep: s1\ncause: code\nstatus: fixed\nproof command: pytest\ndecision: {decision}\n\nbody\n")
        return

    return run_fixer


class DecisionNoticeTest(unittest.TestCase):
    """Each decision line of a fixer run is sent once, naming project, stage and ask; a send error never changes the run."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stage = os.path.join(tmp.name, "stage-x")
        os.makedirs(self.stage)

    def _supervise(self, fixer, notify):
        stub = Stub(self.stage, [EXIT_BLOCKED, EXIT_OK], [["a1"]])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = supervise(self.stage, self.stage, stub.run_driver, fixer, stub.read_asks, ON._replace(notify=notify), stub.record)
        return code, err.getvalue()

    def test_decision_sent_once_naming_project_stage_and_ask(self):
        sent = []
        code, err = self._supervise(_decision_fixer("took option B, it keeps the check"), lambda text: sent.append(text) or True)
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(len(sent), 1)
        for part in ("stage-x", "a1", "took option B, it keeps the check"):
            self.assertIn(part, sent[0])
        self.assertNotIn("decision", err)

    def test_report_without_decision_sends_nothing(self):
        sent = []
        _, err = self._supervise(Stub(self.stage, [], []).run_fixer, lambda text: sent.append(text) or True)
        self.assertEqual(sent, [])
        self.assertEqual(err, "")

    def test_no_sender_writes_decision_to_stderr(self):
        code, err = self._supervise(_decision_fixer("needs a rule change"), None)
        self.assertEqual(code, EXIT_OK)
        self.assertIn("needs a rule change", err)

    def test_send_error_does_not_change_run(self):
        def down(text):
            raise OSError("network down")

        code, err = self._supervise(_decision_fixer("keep the gate"), down)
        self.assertEqual(code, EXIT_OK)
        self.assertIn("keep the gate", err)

    def test_decision_with_bot_token_is_redacted_before_send(self):
        token = "123456789:" + "AAbbCCdd" * 4
        sent = []
        self._supervise(_decision_fixer(f"set the token to {token} and retry"), lambda text: sent.append(text) or True)
        self.assertEqual(len(sent), 1)
        self.assertNotIn(token, sent[0])
        self.assertIn("set the token to", sent[0])


def _fixed_report(ask_id, files):
    return f"ask id: {ask_id}\nstep: s1\ncause: code\nstatus: fixed\nproof command: pytest\nfiles: {files}\n\nbody\n"


class CommitCheckTest(unittest.TestCase):
    """A fixed report names the files it changed; supervise checks they are committed before it counts the run fixed."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stage = os.path.join(tmp.name, "stage-x")
        os.makedirs(self.stage)
        subprocess.run(["git", "init", "-q", self.stage], check=True)

    def _fixer_naming(self, files):
        def run(stage, asks, reports, brief=""):
            os.makedirs(os.path.join(stage, FIXES_DIR), exist_ok=True)
            for ask, path in zip(asks, reports, strict=True):
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(_fixed_report(ask, files))
            return

        return run

    def test_fixed_report_naming_uncommitted_file_is_partial_and_noted(self):
        with open(os.path.join(self.stage, "dirty.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        stub = Stub(self.stage, [EXIT_BLOCKED, EXIT_BLOCKED], [["a1"], ["a1"]])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = supervise(
                self.stage, self.stage, stub.run_driver, self._fixer_naming("dirty.py"), stub.read_asks, FixerSettings(enabled=True, max_runs=1), stub.record
            )
        self.assertEqual(code, EXIT_BLOCKED)
        self.assertEqual([r[4] for r in stub.records], [FIX_PARTIAL])
        self.assertIn(uncommitted_note(["dirty.py"]), err.getvalue().splitlines())
        with open(report_path(self.stage, "a1"), encoding="utf-8") as fh:
            self.assertIn(uncommitted_note(["dirty.py"]), fh.read().splitlines())

    def test_work_dir_not_a_git_repo_is_partial_and_supervise_returns(self):
        plain = tempfile.TemporaryDirectory()
        self.addCleanup(plain.cleanup)
        with open(os.path.join(self.stage, "dirty.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        stub = Stub(self.stage, [EXIT_BLOCKED, EXIT_BLOCKED], [["a1"], ["a1"]])
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = supervise(
                self.stage, plain.name, stub.run_driver, self._fixer_naming("dirty.py"), stub.read_asks, FixerSettings(enabled=True, max_runs=1), stub.record
            )
        self.assertEqual(code, EXIT_BLOCKED)
        self.assertEqual([r[4] for r in stub.records], [FIX_PARTIAL])
        check_lines = [line for line in err.getvalue().splitlines() if plain.name in line]
        self.assertEqual(len(check_lines), 1)
        self.assertTrue(check_lines[0].startswith("commit check failed"))

    def test_fixed_report_naming_committed_file_stays_fixed(self):
        with open(os.path.join(self.stage, "clean.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        git = ["git", "-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"]
        subprocess.run([*git, "add", "clean.py"], cwd=self.stage, check=True)
        subprocess.run([*git, "commit", "-q", "-m", "add clean"], cwd=self.stage, check=True)
        stub = Stub(self.stage, [EXIT_BLOCKED, EXIT_OK], [["a1"]])
        code = supervise(self.stage, self.stage, stub.run_driver, self._fixer_naming("clean.py"), stub.read_asks, ON, stub.record)
        self.assertEqual(code, EXIT_OK)
        self.assertEqual([r[4] for r in stub.records], [FIX_FIXED])


class ReadOpenAsksTest(unittest.TestCase):
    STEP = "task-1"  # fixture data of this test's own stage, not a path of the checkout

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stage = tmp.name

    def _write(self, name, text):
        with open(os.path.join(self.stage, name), "w", encoding="utf-8") as fh:
            fh.write(text)

    def test_status_words_of_blocked_md_are_not_asks(self):
        self._write(TASKS_FILE, f"- {self.STEP} first step\n")
        self._write(BLOCKED_FILE, f"VERDICT: FAIL\nERROR: boom\nsuggested: retry it\nnote: x\nptest: y\n{self.STEP}: review failed\n")
        self.assertEqual(read_open_asks(self.stage), [self.STEP])

    def test_step_named_in_orch_log_is_an_ask(self):
        self._write(BLOCKED_FILE, "merge-w1: FAIL no conflict\nnote: skip\n")
        self._write(ORCH_LOG, json.dumps({"ev": "dispatch", "task": "merge-w1"}) + "\n")
        self.assertEqual(read_open_asks(self.stage), ["merge-w1"])

    def test_text_without_known_step_gives_fallback_ask(self):
        self._write(TASKS_FILE, f"- {self.STEP} first step\n")
        self._write(BLOCKED_FILE, "dispatch a119 was never reported; retry it\n")
        self.assertEqual(read_open_asks(self.stage), [FIXER_FALLBACK_ASK])

    def test_no_blocked_file_gives_no_asks(self):
        self.assertEqual(read_open_asks(self.stage), [])

    def test_blank_blocked_file_gives_no_asks(self):
        self._write(BLOCKED_FILE, "\n  \n")
        self.assertEqual(read_open_asks(self.stage), [])


class PhaseBlockTest(unittest.TestCase):
    """A feature folder whose BLOCKED.md copies a phase block: the fixer reads the phase folder, not the feature folder."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.feature = os.path.join(tmp.name, "feat")
        os.makedirs(self.feature)

    def _block_phase(self, name, step):
        """Write a BLOCKED report into phase folder NAME (its orch log names STEP) and return the phase folder."""
        phase = os.path.join(self.feature, PHASES_DIR, name)
        entry.write_blocked(phase, f"{step}: dev BLOCKED: boom\n")
        with open(os.path.join(phase, ORCH_LOG), "w", encoding="utf-8") as fh:
            fh.write(json.dumps({"task": step}) + "\n")
        return phase

    def test_blocked_dir_is_the_phase_named_by_the_feature_block(self):
        phase = self._block_phase("01-first", "task-1")
        self.assertEqual(blocked_dir(self.feature), phase)

    def test_blocked_dir_is_stage_without_feature_block(self):
        self.assertEqual(blocked_dir(self.feature), self.feature)

    def test_phase_block_gives_its_step_not_the_fallback(self):
        phase = self._block_phase("01-first", "task-1")
        stub = Stub(self.feature, [EXIT_BLOCKED, EXIT_OK], [])
        supervise(self.feature, self.feature, stub.run_driver, stub.run_fixer, read_open_asks, ON, stub.record)
        self.assertEqual(stub.fixer_args[0], phase)
        self.assertEqual(stub.fixer_args[1], ["task-1"])

    def test_two_phase_blocks_each_get_one_fixer_run_with_max_runs_one(self):
        first_step, second_step = "task-1", "task-2"
        first = self._block_phase("01-first", first_step)
        second = self._block_phase("02-second", second_step)
        # the driver blocks in the first phase, then in the second phase, then passes
        script = [(first, first_step, EXIT_BLOCKED), (second, second_step, EXIT_BLOCKED), (second, second_step, EXIT_OK)]
        stub = Stub(self.feature, [], [])
        fixed_folders = []

        def run_driver():
            folder, step, code = script.pop(0)
            entry.write_blocked(folder, f"{step}: dev BLOCKED: boom\n")
            return code

        def run_fixer(folder, asks, reports, brief=""):
            fixed_folders.append((folder, list(asks)))
            return stub.run_fixer(folder, asks, reports)

        code = supervise(self.feature, self.feature, run_driver, run_fixer, read_open_asks, FixerSettings(enabled=True, max_runs=1), stub.record)
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(fixed_folders, [(first, [first_step]), (second, [second_step])])


class CloseCoversTest(unittest.TestCase):
    """_close_covers: a late fix-gate ask (fix-gate-w<N>-late<k>) is covered by the DONE of its own ladder (merge-w<N>-late<k>), not by the wave merge report alone."""

    def test_wave_merge_done_does_not_cover_late_fix_gate_ask(self):
        self.assertFalse(_close_covers("fix-gate-w1-late1", {"merge-w1"}))

    def test_late_merge_done_covers_late_fix_gate_ask(self):
        self.assertTrue(_close_covers("fix-gate-w1-late1", {"merge-w1-late1"}))

    def test_wave_merge_done_still_covers_wave_fix_gate_ask(self):
        self.assertTrue(_close_covers("fix-gate-w1", {"merge-w1"}))
        self.assertTrue(_close_covers("fix-gate-w1-2", {"merge-w1"}))


if __name__ == "__main__":
    unittest.main()
