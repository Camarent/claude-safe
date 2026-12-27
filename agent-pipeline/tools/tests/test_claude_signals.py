"""pipeline/claude.py: stop signals (SIGHUP included, PID 1 excepted), a stopped session is no answer, and the stage pgid file (fake `claude` on a temp PATH, no model)."""

import json
import os
import signal
import stat
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, claude_proc, driver, session_totals
from pipeline.configuration import ENV_SCRATCH_DIR, PGID_FILE_NAME
from tests.support.tmpdirs import tracked_mkdtemp

OK_BODY = 'printf \'{"result":"ok"}\''


class FakeClaude(unittest.TestCase):
    def setUp(self):
        self.bin = tracked_mkdtemp()
        self.cwd = tracked_mkdtemp()
        patcher = mock.patch.dict(os.environ, {"PATH": self.bin + os.pathsep + os.environ["PATH"]})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name, value in (("POLL_S", 0.1), ("REPORT_GRACE_S", 0.2)):
            p = mock.patch.object(claude, name, value)
            p.start()
            self.addCleanup(p.stop)

    def fake(self, body):
        path = os.path.join(self.bin, "claude")
        with open(path, "w", encoding="utf-8") as f:
            f.write("#!/bin/sh\n" + body + "\n")
        os.chmod(path, os.stat(path).st_mode | stat.S_IEXEC)


class StopSignalTest(unittest.TestCase):
    def test_sighup_is_a_stop_signal_next_to_term_and_int(self):
        before = signal.getsignal(signal.SIGHUP)
        with claude.kill_on_signal():
            self.assertNotEqual(signal.getsignal(signal.SIGHUP), before)
            self.assertNotEqual(signal.getsignal(signal.SIGTERM), signal.SIG_DFL)
        self.assertEqual(signal.getsignal(signal.SIGHUP), before)  # restored on exit

    def test_pid_one_leaves_sighup_alone(self):
        before = signal.getsignal(signal.SIGHUP)
        with mock.patch.object(claude.os, "getpid", return_value=claude.INIT_PID), claude.kill_on_signal():
            self.assertEqual(signal.getsignal(signal.SIGHUP), before)
            self.assertNotEqual(signal.getsignal(signal.SIGTERM), before)


class StoppedSessionTest(FakeClaude):
    def test_no_session_starts_while_stopping(self):
        self.fake(OK_BODY)
        with mock.patch.object(claude_proc, "STOPPING", True):
            res = claude.run_claude(["-p", "x"], self.cwd, 5)
        self.assertTrue(res["stopped"])
        self.assertTrue(claude.usage(res)["stopped"])

    def test_session_killed_by_stop_is_stopped_not_an_answer(self):
        self.fake(OK_BODY)

        def stop_during_wait(p, timeout, done_file):
            claude_proc.STOPPING = True  # the stop handler ran while the session was live
            return None, None, False, False

        with mock.patch.object(claude, "_wait", side_effect=stop_during_wait):
            try:
                res = claude.run_claude(["-p", "x"], self.cwd, 5)
            finally:
                claude_proc.STOPPING = False
        self.assertTrue(res["stopped"])


class StoppedDispatchTest(unittest.TestCase):
    def test_stopped_dispatch_writes_no_report(self):
        stage = tracked_mkdtemp()
        c = types.SimpleNamespace(w=stage, dir=stage, stage="s", tasks=dict, log=os.path.join(stage, "orch.jsonl"))
        d = {"id": "a1", "agent": "dev", "model": "m", "prompt": "p", "effort": None}
        seen = {}

        def stopped_session(args, cwd, done_file=None, env_extra=None, pgid_file=None, role=None, tier=None):
            seen["pgid_file"] = pgid_file
            return claude.usage({"stopped": True, "is_error": True, "result": "wave: driver stopping"})

        with (
            mock.patch.object(driver.session_mod, "session", stopped_session),
            mock.patch.object(driver.claude, "claude_args", lambda *a, **k: ["-p", "x"]),
            mock.patch.object(driver, "scratch_env", lambda c: {ENV_SCRATCH_DIR: stage}),
            mock.patch.object(driver, "orch", lambda *a, **k: {}),
        ):
            _, u, rep = driver.run_one(c, d)
        self.assertTrue(u["stopped"])
        self.assertEqual(rep, {})
        self.assertEqual(seen["pgid_file"], os.path.join(stage, PGID_FILE_NAME))
        self.assertFalse(os.path.exists(os.path.join(stage, "reports", "report-a1.md")))
        self.assertFalse(os.path.exists(os.path.join(stage, "report-a1.md")))


class PgidFileTest(FakeClaude):
    def test_live_session_pgid_is_in_the_file_and_the_file_goes_at_the_end(self):
        self.fake(OK_BODY)
        path = os.path.join(self.cwd, "wave.pgid")
        seen = []
        real_record = claude.pgid_record

        def spy(p, pid):
            real_record(p, pid)
            with open(p, encoding="utf-8") as f:
                seen.append(f.read())

        with mock.patch.object(claude, "pgid_record", side_effect=spy):
            res = claude.run_claude(["-p", "x"], self.cwd, 5, pgid_file=path)
        self.assertEqual(res["result"], "ok")
        self.assertEqual(len(seen), 1)
        self.assertTrue(seen[0].strip().isdigit())
        self.assertFalse(os.path.exists(path))

    def test_forget_keeps_the_other_live_sessions(self):
        path = os.path.join(tracked_mkdtemp(), "wave.pgid")
        claude.pgid_record(path, 101)
        claude.pgid_record(path, 202)
        claude.pgid_forget(path, 101)
        with open(path, encoding="utf-8") as f:
            self.assertEqual(f.read(), "202\n")
        claude.pgid_forget(path, 202)
        self.assertFalse(os.path.exists(path))


def _assistant(msg_id, stamp, input_tokens, output_tokens):
    """One transcript record of an assistant message, as the claude transcript writes it."""
    usage = {"input_tokens": input_tokens, "output_tokens": output_tokens}
    return json.dumps({"type": "assistant", "timestamp": stamp, "message": {"id": msg_id, "usage": usage}})


class SegmentedSessionTotalsTest(unittest.TestCase):
    """usage(): a session of two segments takes its turns, tokens and seconds from the transcript, not the last segment's json."""

    SID = "seg-1234"

    def setUp(self):
        home = tracked_mkdtemp()
        proj = os.path.join(home, ".claude", "projects", "-work")
        os.makedirs(proj)
        self.transcript = os.path.join(proj, f"{self.SID}.jsonl")
        lines = [
            _assistant("m1", "2026-12-25T15:00:00.000Z", 10, 1),
            _assistant("m1", "2026-12-25T15:00:01.000Z", 10, 2),  # streamed again: the last usage of m1 counts once
            _assistant("m2", "2026-12-25T15:05:00.000Z", 20, 3),
            "not json",
        ]
        with open(self.transcript, "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        patcher = mock.patch.dict(os.environ, {"HOME": home})
        patcher.start()
        self.addCleanup(patcher.stop)

    def _res(self, **over):
        res = {
            "session_id": self.SID,
            "num_turns": 1,
            "duration_ms": 47200,
            "duration_api_ms": 308600,
            "usage": {"input_tokens": 5, "output_tokens": 6},
            "result": "ok",
        }
        res.update(over)
        return res

    def test_segmented_session_counts_the_whole_transcript(self):
        out = claude.usage(self._res())
        self.assertEqual(out["turns"], 2)
        self.assertEqual(out["input"], 30)
        self.assertEqual(out["output"], 5)
        self.assertEqual(out["seconds"], 300.0)
        self.assertEqual(out["seconds_api"], 308.6)

    def test_segmented_session_without_transcript_keeps_the_result_values(self):
        out = claude.usage(self._res(session_id="none-9999"))
        self.assertEqual(out["turns"], 1)
        self.assertEqual(out["input"], 5)
        self.assertEqual(out["seconds"], 47.2)

    def test_transcript_without_assistant_record_keeps_the_result_values(self):
        with open(self.transcript, "w", encoding="utf-8") as f:
            f.write("")
        out = claude.usage(self._res())
        self.assertEqual((out["turns"], out["input"], out["output"], out["seconds"]), (1, 5, 6, 47.2))

    def test_malformed_records_are_skipped(self):
        bad = [
            b"\xff\xfe broken bytes",
            json.dumps({"type": "assistant", "message": "text"}).encode(),
            json.dumps({"type": "assistant", "message": {"id": ["x"], "usage": {}}}).encode(),
            json.dumps({"type": "assistant", "message": {"id": "m8", "usage": "text"}}).encode(),
            json.dumps({"type": "assistant", "message": {"id": "m9", "usage": {"input_tokens": "many"}}}).encode(),
        ]
        with open(self.transcript, "ab") as f:
            f.write(b"\n".join(bad) + b"\n")
        out = session_totals.totals_of(self.SID)
        self.assertEqual((out["turns"], out["input"], out["output"]), (2, 30, 5))

    def test_normal_result_keeps_its_values(self):
        out = claude.usage(self._res(duration_ms=308600, duration_api_ms=47200))
        self.assertEqual(out["turns"], 1)
        self.assertEqual(out["input"], 5)
        self.assertEqual(out["output"], 6)
        self.assertEqual(out["seconds"], 308.6)
        self.assertIn("cache_write", out)
        self.assertEqual(out["result"], "ok")
