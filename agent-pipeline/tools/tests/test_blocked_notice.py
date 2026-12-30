"""The blocked message of a final block: a question at once, tooling only when no reminder follows, one send per block, a failed send stores nothing, batch and fixer child stay silent, and the launch wiring sends it."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # tools dir first, before the pipeline imports

from pipeline import blocked_notice, fixer_hook, fixer_launch, ops_preflight, stuck_reminder
from pipeline.configuration import (
    AGENT_SESSION_ON,
    BACKLOG_MANUAL_BLOCK,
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
    FIX_NEEDS_OWNER,
    FIX_STATUSES,
    FIXES_DIR,
    LEAD_STEP_PREFIX,
    NO_FIX_ASK,
    NO_FIXER_FLAG,
    PHASES_DIR,
    RUN_NOTICE_FILE,
    WORK_DIR,
)
from pipeline.configuration.blocked_notice import BLOCKED_NOTICE_KEY, BLOCKED_NOTICE_TITLE, BLOCKED_NOTICE_TOOLING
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

    def _notice(self, sender, reminded: bool = False) -> bool:
        """The blocked message of the stage; the tooling line goes to self.err."""
        self.err = io.StringIO()
        with contextlib.redirect_stderr(self.err):
            return blocked_notice.blocked_notice(sender, self.state, self.stage, "proj / feat", lambda: reminded)

    def test_same_block_text_sends_once(self):
        self._write_state({"started": "t"})
        sender = _Sender()
        self.assertTrue(self._notice(sender))
        self.assertFalse(self._notice(sender))
        self.assertEqual(len(sender.texts), 1)

    def test_changed_block_text_sends_again(self):
        self._write_state({"started": "t"})
        sender = _Sender()
        self._notice(sender)
        with open(self.blocked, "w", encoding="utf-8") as fh:
            fh.write("another block\n")
        self.assertTrue(self._notice(sender))
        self.assertEqual(len(sender.texts), 2)

    def test_message_holds_first_line_of_block_file_and_title(self):
        self._write_state({"started": "t"})
        sender = _Sender()
        self._notice(sender)
        self.assertTrue(sender.texts[0].startswith(BLOCKED_NOTICE_TITLE))
        self.assertIn("first line of the block", sender.texts[0])
        self.assertNotIn("more detail", sender.texts[0])

    def test_digest_is_kept_under_blocked_key_and_start_survives(self):
        self._write_state({"started": "t"})
        self._notice(_Sender())
        stored = self._stored()
        self.assertEqual(stored["started"], "t")
        self.assertEqual(stored[BLOCKED_NOTICE_KEY], fixer_hook.block_digest(self.stage))

    def test_failed_send_stores_no_digest(self):
        self._write_state({"started": "t"})
        self.assertFalse(self._notice(_Sender(sent=False)))
        self.assertNotIn(BLOCKED_NOTICE_KEY, self._stored())

    def test_missing_state_file_sends_and_creates_nothing(self):
        sender = _Sender()
        self.assertTrue(self._notice(sender))
        self.assertFalse(os.path.exists(self.state))

    def _report(self, cause, status, decision=""):
        """One open ask (the fallback ask of a block that names no step) with a fix report of CAUSE."""
        path = fixer_hook.report_path(self.stage, fixer_hook.read_open_asks(self.stage)[0])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"ask id: a1\nstep: s1\ncause: {cause}\nstatus: {status}\nproof command: true\n{decision}\n\nbody\n")
        return path

    def test_only_a_question_is_sent_at_once_when_a_reminder_follows(self):
        for status in (*FIX_STATUSES, None):
            for cause in FIX_CAUSES:
                with self.subTest(status=status, cause=cause):
                    path = self._report(cause, status or FIX_FIXED, "decision: keep the old flag or drop it?")
                    if status is None:
                        os.remove(path)
                    sender = _Sender()
                    self.assertEqual(self._notice(sender, reminded=True), status == FIX_NEEDS_OWNER)
                    if status == FIX_NEEDS_OWNER:
                        self.assertIn("proj / feat", sender.texts[0])
                        self.assertTrue(sender.texts[0].endswith("keep the old flag or drop it?"), sender.texts[0])
                        self.assertEqual(self.err.getvalue(), "")
                    else:
                        self.assertEqual(sender.texts, [])
                        self.assertIn(BLOCKED_NOTICE_TOOLING, self.err.getvalue())

    def test_a_tooling_block_without_a_reminder_is_sent_at_once_and_says_so(self):
        self._report("environment", FIX_NEEDS_LEAD)
        sender = _Sender()
        self.assertTrue(self._notice(sender))
        self.assertTrue(sender.texts[0].endswith(BLOCKED_NOTICE_TOOLING))
        self.assertNotIn("Decision needed", sender.texts[0])

    def test_a_held_back_message_leaves_the_reminder_on(self):
        self._write_state({"started": "t"})
        self.assertFalse(self._notice(_Sender(), reminded=True))
        self.assertFalse(stuck_reminder._blocked_notified(Path(self.project), "feat"))

    def test_a_question_without_a_decision_line_names_the_report(self):
        path = self._report("plan", FIX_NEEDS_OWNER)
        sender = _Sender()
        self.assertTrue(self._notice(sender, reminded=True))
        self.assertIn(path, sender.texts[0])

    def test_a_question_that_cannot_be_sent_goes_to_the_terminal(self):
        self._report("plan", FIX_NEEDS_OWNER, "decision: keep it?")
        self.assertFalse(self._notice(None, reminded=True))
        self.assertIn("keep it?", self.err.getvalue())

    def test_a_question_is_plain_text_without_secrets(self):
        token = "123456789:" + "AAbbCCdd" * 4
        self._report("plan", FIX_NEEDS_OWNER, f"decision: use the token {token}?")
        sender = _Sender()
        self._notice(sender, reminded=True)
        self.assertIn("use the token", sender.texts[0])
        self.assertNotIn(token, sender.texts[0])

    def test_a_new_question_on_the_same_block_text_is_sent(self):
        self._write_state({"started": "t"})
        sender = _Sender()
        self._notice(sender)
        for question in ("keep it?", "drop it?"):
            self._report("plan", FIX_NEEDS_OWNER, f"decision: {question}")
            self.assertTrue(self._notice(sender, reminded=True))
            self.assertFalse(self._notice(sender, reminded=True))
        self.assertEqual(len(sender.texts), 3)

    def test_a_check_only_a_person_can_do_is_sent_at_once(self):
        lines = (
            f"phase p1: {BACKLOG_MANUAL_BLOCK} (not run by the driver): look at the page",
            f"{LEAD_STEP_PREFIX} ops-1: sign the key.",
            f"task-1: {NO_FIX_ASK}: no fixed version",
            ops_preflight.blocked_text([{"id": "ops-2", "text": "renew the login", "dependents": [], "skip": "x"}]),
        )
        for text in lines:
            with self.subTest(text=text):
                with open(self.blocked, "w", encoding="utf-8") as fh:
                    fh.write(text + "\n")
                sender = _Sender()
                self.assertTrue(self._notice(sender, reminded=True))
                self.assertIn("Decision needed: ", sender.texts[0])

    def test_the_notifier_asks_the_reminder_check_about_the_blocked_phase(self):
        phase = os.path.join(self.stage, PHASES_DIR, "01")
        os.makedirs(phase)
        with open(self.blocked, "w", encoding="utf-8") as fh:
            fh.write(BLOCKED_PHASE_HEADER.format(phase="01") + "\n")
        asked = []

        def yes(folder, stage):
            asked.append((folder, stage))
            return True

        def broken(folder, stage):
            raise OSError("cannot tell")

        sender = _Sender()
        args = ["run", "feat", "--dir", self.project]
        with contextlib.redirect_stderr(io.StringIO()):
            blocked_notice.blocked_notifier(args, {}, lambda work_dir: sender, yes)()
            self.assertEqual((asked, sender.texts), ([(Path(self.project), f"feat/{PHASES_DIR}/01")], []))
            with self.assertLogs("pipeline.blocked_notice", level="ERROR"):
                blocked_notice.blocked_notifier(args, {}, lambda work_dir: sender, broken)()
        self.assertEqual(len(sender.texts), 1)  # a check that fails never silences a block

    def test_the_report_of_an_earlier_block_does_not_silence_a_new_one(self):
        self._report("environment", FIX_FIXED)
        os.utime(fixer_hook.report_path(self.stage, fixer_hook.read_open_asks(self.stage)[0]), (1, 1))
        self.assertTrue(self._notice(_Sender()))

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
