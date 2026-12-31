"""The blocked message of a final block: every block is delivered, a question with a sound; batch and fixer child stay silent, and the wiring sends it."""

import contextlib
import io
import itertools
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse
from collections.abc import Sequence
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # tools dir first, before the pipeline imports

from pipeline import blocked_notice, fixer_hook, fixer_launch, ops_preflight, stuck_reminder
from pipeline.configuration import (
    AGENT_SESSION_ON,
    BACKLOG_MANUAL_BLOCK,
    BACKLOG_SECRETS_PATH,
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
    FIX_PARTIAL,
    FIX_STATUSES,
    FIXES_DIR,
    LEAD_STEP_PREFIX,
    NO_FIX_ASK,
    NO_FIXER_FLAG,
    ORCH_LOG,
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

    def _notice(self, loud, quiet=None) -> bool:
        """The blocked message of the stage; what the terminal shows goes to self.err."""
        self.err = io.StringIO()
        with contextlib.redirect_stderr(self.err):
            return blocked_notice.blocked_notice(loud, quiet, self.state, self.stage, "proj / feat")

    def _report(self, cause, status, decision=""):
        """One open ask (the fallback ask of a block that names no step) with a fix report of CAUSE."""
        path = fixer_hook.report_path(self.stage, fixer_hook.read_open_asks(self.stage)[0])
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(f"ask id: a1\nstep: s1\ncause: {cause}\nstatus: {status}\nproof command: true\n{decision}\n\nbody\n")
        return path

    def test_every_block_is_delivered_and_only_a_question_makes_a_sound(self):
        for status in (*FIX_STATUSES, None):
            for cause in FIX_CAUSES:
                with self.subTest(status=status, cause=cause):
                    path = self._report(cause, status or FIX_FIXED, "decision: keep the old flag or drop it?" if status == FIX_NEEDS_OWNER else "")
                    if status is None:
                        os.remove(path)
                    loud, quiet = _Sender(), _Sender()
                    self.assertTrue(self._notice(loud, quiet))
                    text = (loud.texts + quiet.texts)[0]
                    self.assertTrue(text.startswith(f"{BLOCKED_NOTICE_TITLE}\nproj / feat\nBlock: first line of the block\n"), text)
                    self.assertNotIn("more detail", text)
                    if status == FIX_NEEDS_OWNER:
                        self.assertEqual((len(loud.texts), quiet.texts, self.err.getvalue()), (1, [], ""))
                        self.assertTrue(text.endswith("keep the old flag or drop it?"), text)
                    else:
                        self.assertEqual((loud.texts, len(quiet.texts)), ([], 1))
                        self.assertTrue(text.endswith(BLOCKED_NOTICE_TOOLING), text)
                        self.assertEqual(self.err.getvalue(), BLOCKED_NOTICE_TOOLING + "\n")

    def test_the_message_says_what_became_of_the_root_cause(self):
        self._report(FIX_CAUSES[0], FIX_NEEDS_LEAD, "root cause: task L7 in the pipeline project")
        quiet = _Sender()
        self._notice(None, quiet)
        self.assertRegex(quiet.texts[0], r"\nRoot cause after the fixer: \S+: task L7 in the pipeline project\n")

    def test_a_choice_the_fixer_made_itself_is_no_question(self):
        for status in (FIX_FIXED, FIX_PARTIAL):
            self._report("plan", status, "decision: took option B")
            self.assertEqual(blocked_notice.owner_question(self.stage), "")

    def test_a_mistyped_report_does_not_hide_its_question(self):
        for status, decision, shown in (
            ("needs_owner", "decision: A or B?", "A or B?"),
            ("Needs owner", "**Decision:** A or B?", "A or B?"),
            ("blocked", "decision: A or B?", "A or B?"),
            (FIX_NEEDS_LEAD, "decision: A or B?", "A or B?"),
            ("needs_owner", "", "has no decision line"),
            (FIX_NEEDS_OWNER, "", "has no decision line"),
        ):
            with self.subTest(status=status, decision=decision):
                self._report("other", status, decision)
                loud, quiet = _Sender(), _Sender()
                self._notice(loud, quiet)
                self.assertEqual(quiet.texts, [])
                self.assertTrue(loud.texts[0].endswith(shown), loud.texts[0])

    def test_a_run_that_blocks_again_is_told_again(self):
        """The same text can be another block: nothing sent earlier may silence it."""
        self._write_state({"started": "t"})
        loud, quiet = _Sender(), _Sender()
        for _ in range(2):
            self.assertTrue(self._notice(loud, quiet))
        self._report("plan", FIX_NEEDS_OWNER, "decision: keep it?")
        for _ in range(2):
            self.assertTrue(self._notice(loud, quiet))
        self.assertEqual((len(loud.texts), len(quiet.texts)), (2, 2))

    def test_a_damaged_stage_log_does_not_lose_the_block(self):
        with open(os.path.join(self.stage, ORCH_LOG), "w", encoding="utf-8") as fh:
            fh.write('{"ev": "retry", "t": 1.0}\n')  # a retry event that names no task
        loud = _Sender()
        with self.assertLogs("pipeline.blocked_notice", level="ERROR"):
            self.assertTrue(self._notice(loud))
        self.assertIn("cannot be read", loud.texts[0])

    def test_an_unsent_message_goes_to_the_terminal(self):
        for decision, status in (("", FIX_NEEDS_LEAD), ("decision: keep it?", FIX_NEEDS_OWNER)):
            for sender in (None, _Sender(sent=False)):
                with self.subTest(status=status, sender=sender):
                    self._write_state({"started": "t"})
                    self._report("plan", status, decision)
                    self.assertFalse(self._notice(sender, sender))
                    self.assertIn("first line of the block", self.err.getvalue())
                    self.assertNotIn(BLOCKED_NOTICE_KEY, self._stored())

    def test_a_message_is_plain_text_without_secrets(self):
        token = "123456789:" + "AAbbCCdd" * 4
        self._report("plan", FIX_NEEDS_OWNER, f"decision: use the token {token}?")
        loud = _Sender()
        self._notice(loud)
        self.assertIn("use the token", loud.texts[0])
        self.assertNotIn(token, loud.texts[0])

    def test_a_check_only_a_person_can_do_is_a_question(self):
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
                loud = _Sender()
                self.assertTrue(self._notice(loud))
                self.assertIn("Decision needed: ", loud.texts[0])

    def test_only_a_sent_question_stands_in_for_the_reminder(self):
        self._write_state({"started": "t"})
        self._notice(_Sender(), _Sender())
        self.assertFalse(stuck_reminder._blocked_notified(Path(self.project), "feat"))
        self._report("plan", FIX_NEEDS_OWNER, "decision: keep it?")
        self._notice(_Sender())
        self.assertTrue(stuck_reminder._blocked_notified(Path(self.project), "feat"))
        self.assertEqual(self._stored()["started"], "t")
        os.utime(self.blocked, (time.time() + 5, time.time() + 5))  # the block file is written again: another block
        self.assertFalse(stuck_reminder._blocked_notified(Path(self.project), "feat"))
        os.remove(self.state)
        self.assertFalse(stuck_reminder._blocked_notified(Path(self.project), "feat"))
        self._notice(_Sender())
        self.assertFalse(os.path.exists(self.state))  # a run that sent no start gets no state file

    def test_batch_notifier_sends_nothing(self):
        sender = _Sender()
        args = ["run", "feat", "--dir", self.project]
        notify = blocked_notice.blocked_notifier(args, {ENV_BACKLOG_BATCH: "1"}, lambda work_dir: sender, lambda work_dir: sender)
        notify()
        self.assertEqual(sender.texts, [])

    def test_a_run_of_an_agent_session_sends_no_blocked_message(self):
        sender = _Sender()
        args = ["run", "feat", "--dir", self.project]
        notify = blocked_notice.blocked_notifier(args, {ENV_AGENT_SESSION: AGENT_SESSION_ON}, lambda work_dir: sender, lambda work_dir: sender)
        notify()
        self.assertEqual(sender.texts, [])

    def test_fixer_child_notifier_sends_nothing(self):
        sender = _Sender()
        args = ["run", "feat", "--dir", self.project]
        notify = blocked_notice.blocked_notifier(args, {ENV_FIXER_CHILD: "1"}, lambda work_dir: sender, lambda work_dir: sender)
        notify()
        self.assertEqual(sender.texts, [])

    def test_launch_wiring_sends_one_message_for_final_block(self):
        # the real wiring: fixer_launch.launch with a fake child and a fake sender; a blank BLOCKED.md has no open ask, so the block is final at once
        self._write_state({"started": "t"})
        with open(self.blocked, "w", encoding="utf-8") as fh:
            fh.write("")
        sender = _Sender()
        args = ["run", "feat", "--dir", self.project]
        notify = blocked_notice.blocked_notifier(args, {}, lambda work_dir: sender, lambda work_dir: sender)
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
        notify = blocked_notice.blocked_notifier(args, {}, lambda work_dir: sender, lambda work_dir: sender)
        self.assertIsNone(fixer_launch.launch(args, "wave.py", {}, notify=notify))
        notify()  # the in-process run exits blocked, so its own driver reports the block
        self.assertEqual(len(sender.texts), 1)

    def test_a_phase_block_is_read_in_its_phase_folder(self):
        phase = os.path.join(self.stage, PHASES_DIR, "01")
        os.makedirs(phase)
        with open(self.blocked, "w", encoding="utf-8") as fh:
            fh.write(BLOCKED_PHASE_HEADER.format(phase="01") + "\n")
        with open(os.path.join(phase, BLOCKED_FILE), "w", encoding="utf-8") as fh:
            fh.write(f"{LEAD_STEP_PREFIX} ops-1: sign the key\n")
        self._write_state({"started": "t"})
        loud = _Sender()
        blocked_notice.blocked_notifier(["run", "feat", "--dir", self.project], {}, lambda _dir: loud, lambda _dir: None)()
        self.assertIn("sign the key", loud.texts[0])
        self.assertTrue(stuck_reminder._blocked_notified(Path(self.project), "feat"))


class WaveWiringTest(unittest.TestCase):
    """The real wave.py entry in a child process with a temp home; only the network post is a fake that writes each body to a file."""

    CHILD = """
import json, runpy, sys
tools, out, *argv = sys.argv[1:]
sys.path.insert(0, tools)
from pipeline import backlog_send, cli_wave, fixer_launch
from pipeline.configuration import EXIT_BLOCKED, NO_FIXER_FLAG

def post(url, body):
    with open(out, "a", encoding="utf-8") as fh:
        fh.write(body.decode() + chr(10))
    return 200

backlog_send.http_post = post
cli_wave.main = lambda **_kwargs: EXIT_BLOCKED
if NO_FIXER_FLAG not in argv:  # the supervised run: the real launch starts no driver here, its final block calls the port
    fixer_launch.launch = lambda *_args, notify, **_kwargs: notify() or EXIT_BLOCKED
sys.argv = [tools + "/wave.py", *argv]
runpy.run_path(sys.argv[0], run_name="__main__")
"""

    def _run(self, root: Path, block: str, flags: Sequence[str]) -> list[dict[str, list[str]]]:
        """One blocked run with the extra FLAGS. -> the posted fields of its blocked messages."""
        stage = root / "proj" / WORK_DIR / "feat"
        stage.mkdir(parents=True, exist_ok=True)
        (stage / BLOCKED_FILE).write_text(block + "\n", encoding="utf-8")
        secrets = root / "home" / BACKLOG_SECRETS_PATH
        secrets.parent.mkdir(parents=True, exist_ok=True)
        secrets.write_text("TELEGRAM_BOT_TOKEN=x\nTELEGRAM_CHAT_ID=x\n", encoding="utf-8")
        out = root / "posts"
        out.write_text("", encoding="utf-8")
        args = ["run", "feat", "--dir", str(root / "proj"), *flags]
        done = subprocess.run(
            [sys.executable, "-I", "-c", self.CHILD, str(Path(blocked_notice.__file__).parents[1]), str(out), *args],
            env={"HOME": str(root / "home"), "PATH": os.environ["PATH"]},
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )
        self.assertEqual(done.returncode, EXIT_BLOCKED, done.stderr)
        posts = [urllib.parse.parse_qs(line) for line in out.read_text(encoding="utf-8").splitlines()]
        return [post for post in posts if BLOCKED_NOTICE_TITLE in post["text"][0]]

    def test_a_blocked_run_posts_a_question_with_sound_and_any_other_block_without(self):
        with tempfile.TemporaryDirectory() as tmp:
            cases = ((f"{LEAD_STEP_PREFIX} ops-1: sign the key", None), ("env preflight failed", ["true"]))
            for (block, silent), flags in itertools.product(cases, ((), (NO_FIXER_FLAG,))):
                with self.subTest(block=block, flags=flags):
                    (post,) = self._run(Path(tmp), block, flags)
                    self.assertIn(block, post["text"][0])
                    self.assertEqual(post.get("disable_notification"), silent)
