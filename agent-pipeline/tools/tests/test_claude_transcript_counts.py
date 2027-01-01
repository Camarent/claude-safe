"""claude.tool_counts / search_counts: parse a session transcript under ~/.claude/projects."""

import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude
from tests.support.tmpdirs import tracked_mkdtemp


def _use(name, **inp):
    return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": name, "input": inp}]}}


class Counts(unittest.TestCase):
    def setUp(self):
        self.home = tracked_mkdtemp()
        os.makedirs(f"{self.home}/.claude/projects/p")
        p = mock.patch.dict(os.environ, {"HOME": self.home})
        p.start()
        self.addCleanup(p.stop)

    def _write(self, sid, rows, raw=()):
        with open(f"{self.home}/.claude/projects/p/{sid}.jsonl", "w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r) + "\n")
            for x in raw:
                fh.write(x + "\n")

    def test_tool_counts_counts_tool_use_blocks_and_skips_bad_lines(self):
        self._write(
            "abc-1", [_use("Read", file_path="a"), _use("Read", file_path="b"), _use("Bash", command="ls"), {"message": {"content": "text"}}], raw=["not json"]
        )
        self.assertEqual(claude.tool_counts("abc-1"), {"Read": 2, "Bash": 1})

    def test_usage_reads_past_a_bad_byte_and_a_message_that_is_no_object(self):
        self._write("abc-3", [_use("Grep", pattern="x"), {"message": ["no", "object"]}, {"message": "text"}, ["no record"], _use("Read", file_path="a")])
        odd = [
            {"type": "tool_use", "name": ["Bash"]},
            {"type": "tool_use", "name": "Bash", "input": "ls"},
            {"type": "tool_use", "name": "Glob", "input": {"pattern": "*"}},
        ]
        with open(f"{self.home}/.claude/projects/p/abc-3.jsonl", "ab") as fh:
            fh.write(b'{"message": {"content": "\xff\xfe"}}\n' + b"\xff\n" + json.dumps({"message": {"content": odd}}).encode() + b"\n")
        got = claude.usage({"session_id": "abc-3"})
        self.assertEqual(got["tools"], {"Grep": 1, "Read": 1, "Bash": 1, "Glob": 1})
        self.assertEqual(got["search"], {"grep": 1, "glob": 1})

    def test_missing_or_unsafe_session_id_gives_empty(self):
        self.assertEqual(claude.tool_counts("nope"), {})
        self.assertEqual(claude.tool_counts(None), {})
        self.assertEqual(claude.tool_counts("../x"), {})
        self.assertEqual(claude.search_counts("../x"), {})

    def test_search_counts_separates_grep_from_other_tools(self):
        self._write("abc-2", [_use("Grep", pattern="x"), _use("Grep", pattern="y"), _use("Read", file_path="a")])
        got = claude.search_counts("abc-2")
        self.assertEqual(got.get("grep"), 2)
        self.assertNotIn("read", got)


if __name__ == "__main__":
    unittest.main()
