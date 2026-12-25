"""The notification sender: the secrets file, the Telegram post, the sender choice and the outbox delivery."""

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from urllib.parse import parse_qs

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline.backlog_send import deliver, http_post, make_sender, read_secrets, telegram_sender
from pipeline.backlog_state import LoopState
from pipeline.configuration import BACKLOG_SENDER_NONE, BACKLOG_SENDER_TELEGRAM, BACKLOG_TELEGRAM_API
from tests.support.tmpdirs import tracked_mkdtemp

TOKEN = "123:MARKER-TOKEN-XYZ"
CHAT = "MARKER-CHAT-42"
LOG_NAME = "pipeline.backlog_send"


class FakePost:
    """Records each call and answers with the preset status, or raises the preset error."""

    def __init__(self, status: int = 200, error: Exception | None = None):
        self.status = status
        self.error = error
        self.calls: list[tuple[str, bytes]] = []

    def __call__(self, url: str, body: bytes) -> int:
        self.calls.append((url, body))
        if self.error is not None:
            raise self.error
        return self.status


def _secrets_file(text: str) -> Path:
    path = Path(tracked_mkdtemp()) / "later-telegram.env"
    path.write_text(text, encoding="utf-8")
    return path


def _secrets() -> dict[str, str]:
    return {"TELEGRAM_BOT_TOKEN": TOKEN, "TELEGRAM_CHAT_ID": CHAT}


def _loop_state() -> LoopState:
    return LoopState(Path(tracked_mkdtemp()))


class ReadSecretsTest(unittest.TestCase):
    def test_reads_plain_export_and_quoted_values(self):
        path = _secrets_file(f'TELEGRAM_BOT_TOKEN={TOKEN}\nexport TELEGRAM_CHAT_ID="{CHAT}"\n')
        self.assertEqual(read_secrets(path), _secrets())

    def test_single_quotes_are_removed(self):
        path = _secrets_file(f"export TELEGRAM_BOT_TOKEN='{TOKEN}'\n")
        self.assertEqual(read_secrets(path), {"TELEGRAM_BOT_TOKEN": TOKEN})

    def test_returns_only_the_two_telegram_keys(self):
        path = _secrets_file(f"OTHER_KEY=1\n# comment\nTELEGRAM_CHAT_ID={CHAT}\nHOME_KEY=/x\n")
        self.assertEqual(read_secrets(path), {"TELEGRAM_CHAT_ID": CHAT})

    def test_runs_no_shell(self):
        path = _secrets_file("TELEGRAM_CHAT_ID=$(echo injected); touch /tmp/never\n")
        self.assertEqual(read_secrets(path), {"TELEGRAM_CHAT_ID": "$(echo injected); touch /tmp/never"})

    def test_missing_file_gives_no_keys(self):
        path = Path(tracked_mkdtemp()) / "absent.env"
        self.assertEqual(read_secrets(path), {})


class TelegramSenderTest(unittest.TestCase):
    def test_posts_chat_id_and_text_as_body(self):
        post = FakePost()
        sent = telegram_sender(_secrets(), post)("hello there")
        self.assertTrue(sent)
        self.assertEqual(len(post.calls), 1)
        _, body = post.calls[0]
        self.assertEqual(parse_qs(body.decode("utf-8")), {"chat_id": [CHAT], "text": ["hello there"]})

    def test_only_send_message_is_called(self):
        post = FakePost()
        telegram_sender(_secrets(), post)("one")
        telegram_sender(_secrets(), post)("two")
        urls = [url for url, _ in post.calls]
        self.assertEqual(urls, [f"{BACKLOG_TELEGRAM_API}/bot{TOKEN}/sendMessage"] * 2)

    def test_text_longer_than_telegram_limit_is_cut(self):
        post = FakePost()
        telegram_sender(_secrets(), post)("x" * 5000)
        _, body = post.calls[0]
        self.assertEqual(len(parse_qs(body.decode("utf-8"))["text"][0]), 4096)

    def test_tail_last_line_gets_one_pre_entity_in_utf16_units(self):
        post = FakePost()
        text = "🟡 proj\nTasks: 2\ntail -f /x/driver.log"
        telegram_sender(_secrets(), post)(text)
        _, body = post.calls[0]
        fields = parse_qs(body.decode("utf-8"))
        self.assertEqual(fields["text"], [text])
        self.assertNotIn("parse_mode", fields)
        # the emoji is 2 UTF-16 units: 2 + " proj" 5 + "\n" 1 + "Tasks: 2" 8 + "\n" 1 = 17; the tail line is 21 units
        self.assertEqual(json.loads(fields["entities"][0]), [{"type": "pre", "offset": 17, "length": 21}])

    def test_text_without_tail_last_line_posts_chat_and_text_only(self):
        post = FakePost()
        telegram_sender(_secrets(), post)("tail -f /x/driver.log\nlast body line")
        _, body = post.calls[0]
        self.assertEqual(set(parse_qs(body.decode("utf-8"))), {"chat_id", "text"})

    def test_outbox_text_flushed_later_gets_the_entity_too(self):
        post = FakePost()
        state = _loop_state()
        state.save_outbox(["🟡 proj batch b1: started\ntail -f /x/loop.log"])
        self.assertTrue(deliver("tail -f /y/loop.log", telegram_sender(_secrets(), post), state))
        self.assertEqual(len(post.calls), 2)
        for _, body in post.calls:
            self.assertIn("entities", parse_qs(body.decode("utf-8")))

    def test_environment_is_unchanged(self):
        before = dict(os.environ)
        telegram_sender(_secrets(), FakePost())("hello")
        self.assertEqual(dict(os.environ), before)

    def test_missing_key_returns_false_and_posts_nothing(self):
        post = FakePost()
        with self.assertLogs(LOG_NAME, level="ERROR") as logs:
            sent = telegram_sender({"TELEGRAM_BOT_TOKEN": TOKEN}, post)("hello")
        self.assertFalse(sent)
        self.assertEqual(post.calls, [])
        self.assertEqual(len(logs.records), 1)

    def test_network_error_returns_false_with_class_name_only(self):
        post = FakePost(error=OSError(f"connect {BACKLOG_TELEGRAM_API}/bot{TOKEN}/sendMessage failed"))
        with self.assertLogs(LOG_NAME, level="ERROR") as logs:
            sent = telegram_sender(_secrets(), post)("hello")
        self.assertFalse(sent)
        self.assertEqual(len(logs.records), 1)
        self.assertIn("OSError", logs.output[0])

    def test_non_200_status_returns_false_and_names_status(self):
        with self.assertLogs(LOG_NAME, level="ERROR") as logs:
            sent = telegram_sender(_secrets(), FakePost(status=401))("hello")
        self.assertFalse(sent)
        self.assertEqual(len(logs.records), 1)
        self.assertIn("401", logs.output[0])

    def test_failure_leaks_no_secret_to_logs_stdout_or_stderr(self):
        post = FakePost(error=OSError(f"{TOKEN} {CHAT}"))
        out, err = io.StringIO(), io.StringIO()
        with self.assertLogs(LOG_NAME, level="ERROR") as logs, redirect_stdout(out), redirect_stderr(err):
            telegram_sender(_secrets(), post)("hello")
        seen = " ".join([*logs.output, out.getvalue(), err.getvalue()])
        self.assertNotIn(TOKEN, seen)
        self.assertNotIn(CHAT, seen)


class MakeSenderTest(unittest.TestCase):
    def test_telegram_name_reads_the_secrets_file(self):
        path = _secrets_file(f"TELEGRAM_BOT_TOKEN={TOKEN}\nTELEGRAM_CHAT_ID={CHAT}\n")
        post = FakePost()
        self.assertTrue(make_sender(BACKLOG_SENDER_TELEGRAM, path, post)("hi"))
        self.assertEqual(len(post.calls), 1)

    def test_missing_secrets_file_returns_false_with_one_log_line(self):
        path = Path(tracked_mkdtemp()) / "absent.env"
        post = FakePost()
        with self.assertLogs(LOG_NAME, level="ERROR") as logs:
            sent = make_sender(BACKLOG_SENDER_TELEGRAM, path, post)("hi")
        self.assertFalse(sent)
        self.assertEqual(post.calls, [])
        self.assertEqual(len(logs.records), 1)

    def test_none_name_logs_the_text_and_sends_nothing(self):
        post = FakePost()
        with self.assertLogs(LOG_NAME, level="INFO") as logs:
            sent = make_sender(BACKLOG_SENDER_NONE, Path(tracked_mkdtemp()) / "x.env", post)("the note")
        self.assertTrue(sent)
        self.assertEqual(post.calls, [])
        self.assertIn("the note", logs.output[0])

    def test_unknown_name_raises_and_lists_valid_names(self):
        with self.assertRaises(ValueError) as ctx:
            make_sender("smoke-signal", Path(tracked_mkdtemp()) / "x.env", FakePost())
        message = str(ctx.exception)
        self.assertIn(BACKLOG_SENDER_TELEGRAM, message)
        self.assertIn(BACKLOG_SENDER_NONE, message)


class DeliverTest(unittest.TestCase):
    def test_success_leaves_outbox_empty(self):
        state = _loop_state()
        sent: list[str] = []
        self.assertTrue(deliver("first", lambda text: sent.append(text) or True, state))
        self.assertEqual(sent, ["first"])
        self.assertEqual(state.read_outbox(), [])

    def test_failed_text_stays_in_outbox(self):
        state = _loop_state()
        self.assertFalse(deliver("first", lambda _text: False, state))
        self.assertEqual(state.read_outbox(), ["first"])

    def test_outbox_text_is_sent_before_the_next_text(self):
        state = _loop_state()
        deliver("first", lambda _text: False, state)
        sent: list[str] = []
        self.assertTrue(deliver("second", lambda text: sent.append(text) or True, state))
        self.assertEqual(sent, ["first", "second"])
        self.assertEqual(state.read_outbox(), [])

    def test_stop_at_first_failure_keeps_the_rest_in_order(self):
        state = _loop_state()
        state.save_outbox(["a", "b"])
        sent: list[str] = []

        def send_first_only(text: str) -> bool:
            sent.append(text)
            return len(sent) == 1

        self.assertFalse(deliver("c", send_first_only, state))
        self.assertEqual(sent, ["a", "b"])
        self.assertEqual(state.read_outbox(), ["b", "c"])


class HttpPostTest(unittest.TestCase):
    def test_non_https_url_is_refused_before_any_connection(self):
        with self.assertRaisesRegex(ValueError, "must be https"):
            http_post("http://example.invalid/bot1/sendMessage", b"x=1")


if __name__ == "__main__":
    unittest.main()
