"""The blocked message of a final block: one send per block text, a failed send stores nothing, batch and fixer child stay silent, and the launch wiring sends it."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # tools dir first, before the pipeline imports

from pipeline import blocked_notice, fixer_hook, fixer_launch, stuck_reminder
from pipeline.configuration import (
    AGENT_SESSION_ON,
    BLOCKED_FILE,
    BLOCKED_PHASE_HEADER,
    ENV_AGENT_SESSION,
    ENV_BACKLOG_BATCH,
    ENV_FIXER_CHILD,
    EXIT_BLOCKED,
    EXIT_OK,
    FIX_CAUSES,
    FIX_FIXED,
    FIX_NEEDS_LEAD,
    FIXES_DIR,
    NO_FIXER_FLAG,
    PHASES_DIR,
    RUN_NOTICE_FILE,
    WORK_DIR,
)
from pipeline.configuration.blocked_notice import BLOCKED_NOTICE_KEY, BLOCKED_NOTICE_TITLE
from pipeline.supervise_ports import SuperviseHooks


class _Sender:
    """A fake sender: records every text and answers with SENT."""

    def __init__(self, sent: bool = True):
        self.texts: list[str] = []
        self.answer = sent

    def __call__(self, text: str) -> bool:
        self.texts.append(text)
        return self.answer


class _Proc:
    """A fake driver process that exits with CODE."""

    def __init__(self, code: int):
        self.code = code

    def wait(self) -> int:
        return self.code

    def send_signal(self, signum: int) -> None:
        return None


def _no_fixer(*_args, **_kwargs):
    """A fixer runner that is never reached: the block has no open ask."""
    raise AssertionError("no fixer session expected")


class BlockedNoticeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = os.path.join(tmp.name, "proj")
        self.stage = os.path.join(self.project, WORK_DIR, "feat")
        os.makedirs(self.stage)
        self.state = os.path.join(self.stage, RUN_NOTICE_FILE)
        self.blocked = os.path.join(self.stage, BLOCKED_FILE)
        with open(self.blocked, "w", encoding="utf-8") as fh:
            fh.write("first line of the block\nmore detail\n")

    def _write_state(self, value: dict) -> None:
        with open(self.state, "w", encoding="utf-8") as fh:
            json.dump(value, fh)

    def _stored(self) -> dict:
        with open(self.state, encoding="utf-8") as fh:
            return json.load(fh)

    def test_an_ask_with_a_decision_line_carries_it_and_another_is_its_id(self):
        path = fixer_hook.report_path(self.stage, "a1")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("ask id: a1\nstep: task-1\ncause: plan\nstatus: needs-lead\nproof command: true\ndecision: keep the old flag or drop it\n")
        self.assertEqual(fixer_hook.read_decision(path), "keep the old flag or drop it")
        last = blocked_notice.blocked_text(self.stage, ["a1", "a2"]).splitlines()[-1]
        self.assertTrue(last.endswith("a1: keep the old flag or drop it; a2"), last)

    def test_same_block_text_sends_once(self):
        self._write_state({"started": "t"})
        sender = _Sender()
        self.assertTrue(blocked_notice.blocked_notice(sender, self.state, self.stage))
        self.assertFalse(blocked_notice.blocked_notice(sender, self.state, self.stage))
        self.assertEqual(len(sender.texts), 1)

    def test_changed_block_text_sends_again(self):
        self._write_state({"started": "t"})
        sender = _Sender()
        blocked_notice.blocked_notice(sender, self.state, self.stage)
        with open(self.blocked, "w", encoding="utf-8") as fh:
            fh.write("another block\n")
        self.assertTrue(blocked_notice.blocked_notice(sender, self.state, self.stage))
        self.assertEqual(len(sender.texts), 2)

    def test_message_holds_first_line_of_block_file_and_title(self):
        self._write_state({"started": "t"})
        sender = _Sender()
        blocked_notice.blocked_notice(sender, self.state, self.stage)
        self.assertTrue(sender.texts[0].startswith(BLOCKED_NOTICE_TITLE))
        self.assertIn("first line of the block", sender.texts[0])
        self.assertNotIn("more detail", sender.texts[0])

    def test_digest_is_kept_under_blocked_key_and_start_survives(self):
        self._write_state({"started": "t"})
        blocked_notice.blocked_notice(_Sender(), self.state, self.stage)
        stored = self._stored()
        self.assertEqual(stored["started"], "t")
        self.assertEqual(stored[BLOCKED_NOTICE_KEY], fixer_hook.block_digest(self.stage))

    def test_failed_send_stores_no_digest(self):
        self._write_state({"started": "t"})
        self.assertFalse(blocked_notice.blocked_notice(_Sender(sent=False), self.state, self.stage))
        self.assertNotIn(BLOCKED_NOTICE_KEY, self._stored())

    def test_missing_state_file_sends_and_creates_nothing(self):
        sender = _Sender()
        self.assertTrue(blocked_notice.blocked_notice(sender, self.state, self.stage))
        self.assertFalse(os.path.exists(self.state))

    def _report(self, cause, status):
        """One open ask (the fallback ask of a block that names no step) with a fix report of CAUSE."""
        path = fixer_hook.report_path(self.stage, fixer_hook.read_open_asks(self.stage)[0])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"ask id: a1\nstep: s1\ncause: {cause}\nstatus: {status}\nproof command: true\n\nthe owner must renew the login\n")

    def test_a_needs_lead_block_is_sent_whatever_its_cause(self):
        """The fixer puts the decision in the body of the report, so no cause may hold the message back."""
        for cause in FIX_CAUSES:
            with self.subTest(cause=cause):
                self._report(cause, FIX_NEEDS_LEAD)
                sender = _Sender()
                self.assertTrue(blocked_notice.blocked_notice(sender, self.state, self.stage))
                self.assertIn(cause, sender.texts[0])

    def test_the_report_of_an_earlier_block_does_not_silence_a_new_one(self):
        self._report("environment", FIX_FIXED)
        os.utime(fixer_hook.report_path(self.stage, fixer_hook.read_open_asks(self.stage)[0]), (1, 1))
        self.assertTrue(blocked_notice.blocked_notice(_Sender(), self.state, self.stage))

    def test_batch_notifier_sends_nothing(self):
        sender = _Sender()
        args = ["run", "feat", "--dir", self.project]
        notify = blocked_notice.blocked_notifier(args, {ENV_BACKLOG_BATCH: "1"}, lambda work_dir: sender)
        notify()
        self.assertEqual(sender.texts, [])

    def test_a_run_of_an_agent_session_sends_no_blocked_message(self):
        sender = _Sender()
        args = ["run", "feat", "--dir", self.project]
        notify = blocked_notice.blocked_notifier(args, {ENV_AGENT_SESSION: AGENT_SESSION_ON}, lambda work_dir: sender)
        notify()
        self.assertEqual(sender.texts, [])

    def test_fixer_child_notifier_sends_nothing(self):
        sender = _Sender()
        args = ["run", "feat", "--dir", self.project]
        notify = blocked_notice.blocked_notifier(args, {ENV_FIXER_CHILD: "1"}, lambda work_dir: sender)
        notify()
        self.assertEqual(sender.texts, [])

    def test_launch_wiring_sends_one_message_for_final_block(self):
        # the real wiring: fixer_launch.launch with a fake child and a fake sender; a blank BLOCKED.md has no open ask, so the block is final at once
        self._write_state({"started": "t"})
        with open(self.blocked, "w", encoding="utf-8") as fh:
            fh.write("")
        sender = _Sender()
        args = ["run", "feat", "--dir", self.project]
        notify = blocked_notice.blocked_notifier(args, {}, lambda work_dir: sender)
        code = fixer_launch.launch(
            args,
            "wave.py",
            {},
            spawn=lambda cmd, cwd, env: _Proc(EXIT_BLOCKED),
            make_fixer=lambda work_dir: _no_fixer,
            make_retry=lambda work_dir: None,
            notify=notify,
        )
        self.assertEqual(code, EXIT_BLOCKED)
        self.assertEqual(len(sender.texts), 1)

    def test_supervise_with_a_successful_fixer_sends_nothing(self):
        # a runnable fixer that succeeds and a rerun still follow, so supervise sends no blocked message
        self._write_state({"started": "t"})
        with open(self.blocked, "w", encoding="utf-8") as fh:
            fh.write("blocked: ask a1\n")
        calls = {"driver": 0, "fixer": 0, "notify": 0}

        def run_driver() -> int:
            calls["driver"] += 1
            return EXIT_BLOCKED if calls["driver"] == 1 else EXIT_OK

        def run_fixer(stage, asks, reports, brief=""):
            calls["fixer"] += 1
            os.makedirs(os.path.join(stage, FIXES_DIR), exist_ok=True)
            for path in reports:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(f"ask id: {asks[0]}\nstep: s1\ncause: code\nstatus: {FIX_FIXED}\nproof command: pytest\n\nbody\n")
            return

        def notify() -> None:
            calls["notify"] += 1

        code = fixer_hook.supervise(
            self.stage,
            self.stage,
            run_driver,
            run_fixer,
            lambda stage: ["a1"],
            fixer_hook.FixerSettings(enabled=True, max_runs=2),
            lambda *args, **kwargs: None,
            hooks=SuperviseHooks(notify=notify),
        )
        self.assertEqual(code, EXIT_OK)
        self.assertEqual(calls["fixer"], 1)
        self.assertEqual(calls["notify"], 0)

    def test_fixer_off_in_process_path_sends_the_same_message_once(self):
        # the fixer off: launch returns None, the run goes in process, and wave.py run_driver calls the port once on EXIT_BLOCKED
        self._write_state({"started": "t"})
        sender = _Sender()
        args = ["run", "feat", "--dir", self.project, NO_FIXER_FLAG]
        notify = blocked_notice.blocked_notifier(args, {}, lambda work_dir: sender)
        self.assertIsNone(fixer_launch.launch(args, "wave.py", {}, notify=notify))
        notify()  # the in-process run exits blocked, so its own driver reports the block
        self.assertEqual(len(sender.texts), 1)
        self.assertEqual(self._stored()[BLOCKED_NOTICE_KEY], fixer_hook.block_digest(self.stage))

    def test_stuck_reminder_silent_for_a_stored_digest(self):
        self._write_state({BLOCKED_NOTICE_KEY: fixer_hook.block_digest(self.stage)})
        self.assertTrue(stuck_reminder._blocked_notified(Path(self.project), "feat"))

    def test_stuck_reminder_sends_for_another_digest_or_no_state_file(self):
        self._write_state({BLOCKED_NOTICE_KEY: "0" * 64})
        self.assertFalse(stuck_reminder._blocked_notified(Path(self.project), "feat"))
        os.remove(self.state)
        self.assertFalse(stuck_reminder._blocked_notified(Path(self.project), "feat"))

    def test_stuck_reminder_digests_a_phase_block_like_blocked_notice(self):
        # the feature block file names a phase: the stored digest is of the phase BLOCKED.md, the way blocked_notice stores it
        phase = os.path.join(self.stage, PHASES_DIR, "01")
        os.makedirs(phase)
        with open(self.blocked, "w", encoding="utf-8") as fh:
            fh.write(BLOCKED_PHASE_HEADER.format(phase="01") + "\n")
        with open(os.path.join(phase, BLOCKED_FILE), "w", encoding="utf-8") as fh:
            fh.write("phase block\n")
        self._write_state({BLOCKED_NOTICE_KEY: fixer_hook.block_digest(phase)})
        self.assertTrue(stuck_reminder._blocked_notified(Path(self.project), "feat"))
