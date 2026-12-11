"""context_fallback: one headless Haiku session over the lp leads of a request; its usage is one metrics row (tag context-fallback); a session error returns "" (fake session, lp and metrics injected; temp dir). The leads are the named files, the lp find hits of the request and their outlines, the symbols; a failing search keeps the named files."""

import os
import shutil
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, context_fallback
from pipeline.ctx import Ctx
from pipeline.run import Run
from pipeline.util import read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp

FEATURE = "f"
GOAL = "Change `run_step` in src/app.py to retry."
FILL = "- src/app.py: run_step (retry loop)"
FIND_OUT = "src/other.py:4-9  function  helper of the retry loop"


def _usage(result, error=""):
    """A claude.usage-shaped dict: every SUMS key present, cost set."""
    u: dict = dict.fromkeys(claude.SUMS, 0)
    u.update(cost_usd=0.02, result=result, error=error)
    return u


class ContextFallbackTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        os.makedirs(os.path.join(self.d, "src"))
        with open(os.path.join(self.d, "src", "app.py"), "w") as fh:
            fh.write("def run_step():\n    return 1\n")
        self.metrics = Ctx(Run(stage=FEATURE, dir=self.d)).metrics
        self.c = Ctx(Run(stage=FEATURE, dir=self.d))
        self.calls = []
        self.answer = _usage(FILL)
        self.error = None
        self.find_text = ""
        self.find_error = None
        self.find_calls = []
        self.outline_files = []
        self.a = SimpleNamespace(feature=FEATURE, dir=self.d, session=self.fake_session)
        for p in (
            mock.patch("search.lpcall.lp", side_effect=self.fake_lp),
            mock.patch("search.leadparts.outline_lines", side_effect=self.fake_outline),
            mock.patch("search.leadparts.symbol_lines", return_value=["- `run_step`: src/app.py:1"]),
        ):
            p.start()
            self.addCleanup(p.stop)

    def fake_session(self, args, cwd):
        """The injected session runner: records the call, answers with self.answer (or raises self.error)."""
        self.calls.append((args, cwd))
        if self.error is not None:
            raise self.error
        return self.answer

    def fake_lp(self, repo, *a, t=60):
        """The injected lp: `find` answers self.find_text (or raises self.find_error)."""
        self.find_calls.append(a)
        if self.find_error is not None:
            raise self.find_error
        return self.find_text

    def fake_outline(self, repo, files, limit=12):
        """The injected outline: one line per file, recorded in self.outline_files."""
        self.outline_files.append(list(files))
        return [f"{f}: run_step@1" for f in files]

    def _prompt(self):
        """The prompt the fill session got."""
        args, _ = self.calls[0]
        return next(x for x in args if "REQUEST:" in x)

    def _fallback_rows(self):
        return [e for e in read_jsonl(self.metrics) if e.get("ev") == "session" and e.get("id") == context_fallback.CONTEXT_FALLBACK_TAG]

    def test_fill_text_and_one_metrics_row(self):
        out = context_fallback.context_fallback(self.a, self.c, self.d, GOAL)
        self.assertIn(FILL, out)
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(len(self._fallback_rows()), 1)

    def test_session_error_returns_empty_and_one_row(self):
        self.answer = _usage("", error="boom")
        out = context_fallback.context_fallback(self.a, self.c, self.d, GOAL)
        self.assertEqual(out, "")
        rows = self._fallback_rows()
        self.assertEqual(len(rows), 1)

    def test_session_raise_returns_empty(self):
        self.error = RuntimeError("session down")
        out = context_fallback.context_fallback(self.a, self.c, self.d, GOAL)
        self.assertEqual(out, "")

    def test_search_hits_and_their_outlines_reach_prompt(self):
        self.find_text = FIND_OUT
        context_fallback.context_fallback(self.a, self.c, self.d, GOAL)
        prompt = self._prompt()
        self.assertIn("src/other.py:4-9", prompt)
        self.assertIn("src/other.py: run_step@1", prompt)

    def test_request_naming_no_file_gets_search_outlines(self):
        self.find_text = FIND_OUT
        context_fallback.context_fallback(self.a, self.c, self.d, "Make the retry loop faster.")
        self.assertIn("src/other.py: run_step@1", self._prompt())
        self.assertEqual(self.outline_files, [["src/other.py"]])

    def test_named_and_found_file_outlined_once_named_first(self):
        self.find_text = FIND_OUT + "\nsrc/app.py:1-2  function  run_step\n"
        context_fallback.context_fallback(self.a, self.c, self.d, GOAL)
        self.assertEqual(self.outline_files, [["src/app.py", "src/other.py"]])

    def test_file_cap_applies_to_search_hits(self):
        self.find_text = "\n".join(f"src/f{i}.py:1-2  function  x" for i in range(context_fallback.CONTEXT_FALLBACK_FILES + 5))
        context_fallback.context_fallback(self.a, self.c, self.d, GOAL)
        self.assertEqual(len(self.outline_files[0]), 1 + context_fallback.CONTEXT_FALLBACK_FILES)

    def test_long_request_keeps_search_hits(self):
        self.find_text = FIND_OUT
        context_fallback.context_fallback(self.a, self.c, self.d, GOAL + " " + "detail " * 2000)
        prompt = self._prompt()
        self.assertIn("src/other.py:4-9", prompt)
        self.assertLessEqual(len(prompt), context_fallback.CONTEXT_FALLBACK_CHARS)

    def test_failing_search_keeps_named_files(self):
        self.find_error = RuntimeError("lp down")
        out = context_fallback.context_fallback(self.a, self.c, self.d, GOAL)
        self.assertIn(FILL, out)
        self.assertIn("src/app.py: run_step@1", self._prompt())
        self.assertEqual(self.outline_files, [["src/app.py"]])

    def test_no_index_no_hits_keeps_named_files(self):
        self.find_text = "(no answer)"
        out = context_fallback.context_fallback(self.a, self.c, self.d, GOAL)
        self.assertIn(FILL, out)
        self.assertEqual(self.outline_files, [["src/app.py"]])


if __name__ == "__main__":
    unittest.main()
