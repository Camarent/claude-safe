"""A long notification goes out as numbered parts: every line arrives, no sentence is cut, and a failed part alone is sent again."""

import os
import sys
import unittest
import urllib.parse
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import backlog_send
from pipeline.backlog_state import LoopState
from pipeline.configuration import BACKLOG_TELEGRAM_MAX_CHARS, BACKLOG_TELEGRAM_OK_STATUS
from pipeline.message_split import split_message, text_units
from tests.support.tmpdirs import tracked_mkdtemp

LIMIT = 200
BLOCKS = [f"L{i}: entry number {i}\n- its first task landed\n- its second task landed" for i in range(20)]


def bodies(parts):
    """-> the parts without their `Part n/m` lines; asserts nothing."""
    return [part.split("\n", 1)[1] for part in parts]


class SplitTest(unittest.TestCase):
    def test_a_text_within_the_limit_is_one_part_as_it_is(self):
        self.assertEqual(split_message("a\n\nb", LIMIT), ["a\n\nb"])

    def test_parts_are_numbered_and_hold_whole_blocks(self):
        parts = split_message("\n\n".join(BLOCKS), LIMIT)
        self.assertEqual([p.split("\n", 1)[0] for p in parts], [f"Part {n}/{len(parts)}" for n in range(1, len(parts) + 1)])
        self.assertLessEqual(max(map(text_units, parts)), LIMIT)
        self.assertEqual([block for body in bodies(parts) for block in body.split("\n\n")], BLOCKS)

    def test_a_long_block_ends_at_a_line_and_a_long_line_at_a_sentence(self):
        lines = [f"- task {i} landed on the branch" for i in range(20)]
        self.assertEqual([line for body in bodies(split_message("\n".join(lines), LIMIT)) for line in body.split("\n")], lines)
        sentences = [f"Sentence number {i} says a thing." for i in range(20)]
        parts = bodies(split_message(" ".join(sentences), LIMIT))
        self.assertEqual(" ".join(parts), " ".join(sentences))
        self.assertTrue(all(part.endswith(".") for part in parts), parts)

    def test_emoji_count_as_telegram_counts_them_and_a_huge_word_still_arrives(self):
        for text in ("🆕" * 500, "x" * 1000):
            parts = split_message(text, LIMIT)
            self.assertLessEqual(max(map(text_units, parts)), LIMIT)
            self.assertEqual("".join(bodies(parts)), text)


class DeliverTest(unittest.TestCase):
    def setUp(self):
        self.state = LoopState(Path(tracked_mkdtemp()))
        self.text = "\n\n".join(BLOCKS * 10)
        self.parts = split_message(self.text, BACKLOG_TELEGRAM_MAX_CHARS)
        self.assertGreater(len(self.parts), 1)

    def test_only_the_parts_that_failed_wait_in_the_outbox(self):
        sent = []

        def send(text):
            sent.append(text)
            return len(sent) != 2  # the second send fails

        self.assertFalse(backlog_send.deliver(self.text, send, self.state))
        self.assertEqual(self.state.read_outbox(), self.parts[1:])
        self.assertTrue(backlog_send.flush(lambda text: sent.append(text) is None, self.state))
        self.assertEqual([sent[0], *sent[2:]], self.parts)

    def test_the_telegram_sender_posts_every_part_of_a_direct_send(self):
        posted = []

        def post(_url, body):
            posted.append(urllib.parse.parse_qs(body.decode("utf-8"))["text"][0])
            return BACKLOG_TELEGRAM_OK_STATUS

        secrets = dict.fromkeys(backlog_send.SECRET_KEYS, "x")
        self.assertTrue(backlog_send.telegram_sender(secrets, post)(self.text))
        self.assertEqual(posted, self.parts)


if __name__ == "__main__":
    unittest.main()
