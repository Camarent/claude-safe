"""search/local.py one_call: the real local-model failure types (urllib, timeout, bad JSON) reach the Haiku fallback; other errors still raise."""

import contextlib
import io
import json
import os
import sys
import unittest
import urllib.error
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from search import local as search_local


def _decode_error():
    """A real json.JSONDecodeError, as raised when the server answer is not JSON."""
    try:
        json.loads("not json")
    except json.JSONDecodeError as e:
        return e
    raise AssertionError("json.loads accepted bad input")


class OneCallFallbackErrors(unittest.TestCase):
    def _run(self, exc):
        """one_call with the local model raising EXC; returns (rc, stdout) and the fallback's prompts."""
        seen = []

        def fallback(prompt):
            seen.append(prompt)
            return '{"verdict": "PASS", "reason": "haiku fallback"}'

        out = io.StringIO()
        with mock.patch("localmodel.askmodel.llm", side_effect=exc), contextlib.redirect_stdout(out):
            rc = search_local.one_call("review this", fallback=fallback)
        return rc, out.getvalue(), seen

    def test_urlerror_falls_back(self):
        rc, text, seen = self._run(urllib.error.URLError("connection refused"))
        self.assertEqual(seen, ["review this"])
        self.assertEqual(rc, 0)
        self.assertIn("haiku fallback", text)

    def test_timeout_falls_back(self):
        rc, text, seen = self._run(TimeoutError("timed out"))
        self.assertEqual(seen, ["review this"])
        self.assertEqual(rc, 0)
        self.assertIn("haiku fallback", text)

    def test_json_decode_error_falls_back(self):
        rc, text, seen = self._run(_decode_error())
        self.assertEqual(seen, ["review this"])
        self.assertEqual(rc, 0)
        self.assertIn("haiku fallback", text)

    def test_unrelated_error_still_raises(self):
        with self.assertRaises(RuntimeError):
            self._run(RuntimeError("bug in caller"))


if __name__ == "__main__":
    unittest.main()
