"""plan_run.code_context when the local model is down: one headless Haiku session fills plan-context.md from lp outlines and symbols; its failure keeps the lp leads of the marked text and the plan run goes on (runner and lp injected, temp dir)."""

import os
import shutil
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import plan_context
from pipeline import claude, context_fallback, plan_run
from pipeline.configuration import CONTEXT_FALLBACK_MODEL, CONTEXT_FALLBACK_TURNS, PLAN_CONTEXT_FILE, WORK_DIR, limits
from pipeline.ctx import Ctx
from pipeline.run import Run
from pipeline.util import read_jsonl
from tests.support.tmpdirs import tracked_mkdtemp

FEATURE = "f"
GOAL = "Change `run_step` in src/app.py to retry."
DOWN = "(local model down: no files named)\n"
FILL = "- src/app.py: run_step (retry loop)"


def _usage(result, error=""):
    """A claude.usage-shaped dict: every SUMS key present, cost set."""
    u: dict = dict.fromkeys(claude.SUMS, 0)
    u.update(cost_usd=0.02, result=result, error=error)
    return u


class ContextHaikuTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        os.makedirs(os.path.join(self.d, "src"))
        with open(os.path.join(self.d, "src", "app.py"), "w") as fh:
            fh.write("def run_step():\n    return 1\n")
        self.out = os.path.join(self.d, WORK_DIR, FEATURE, PLAN_CONTEXT_FILE)
        self.metrics = Ctx(Run(stage=FEATURE, dir=self.d)).metrics
        self.calls = []
        self.sessions = []
        self.a = SimpleNamespace(feature=FEATURE, dir=self.d, session=self.fake_session)
        for p in (
            mock.patch.object(plan_run, "repo_dir", return_value=self.d),
            mock.patch.object(plan_run, "project", return_value="proj"),
            mock.patch("search.ctx_config.ctx_config", return_value={}),
            mock.patch("search.ctx_config.ensure_index"),
            mock.patch("search.leadparts.outline_lines", return_value=["src/app.py: run_step@1"]),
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

    answer = _usage(FILL)
    error = None

    def _local_model(self, text=DOWN):
        return mock.patch.object(plan_context, "goal_context", return_value=text)

    def test_down_writes_haiku_fill_and_meters_it(self):
        with self._local_model():
            out = plan_run.code_context(self.a, GOAL)
        self.assertIn("plan-context.md", out)
        with open(self.out, encoding="utf-8") as fh:
            self.assertIn(FILL, fh.read())
        args, cwd = self.calls[0]
        self.assertEqual(args[args.index("--model") + 1], CONTEXT_FALLBACK_MODEL)
        self.assertEqual(args[args.index("--max-turns") + 1], str(CONTEXT_FALLBACK_TURNS))
        self.assertEqual(cwd, self.d)
        rows = [e for e in read_jsonl(self.metrics) if e.get("ev") == "session" and e.get("id") == context_fallback.CONTEXT_FALLBACK_TAG]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["model"], CONTEXT_FALLBACK_MODEL)

    def test_fill_session_runs_on_haiku(self):
        with self._local_model():
            plan_run.code_context(self.a, GOAL)
        args, _ = self.calls[0]
        self.assertEqual(args[args.index("--model") + 1], limits.MODEL_HAIKU)

    def test_failed_session_keeps_the_lp_leads_and_run_goes_on(self):
        self.error = RuntimeError("claude down")
        with self._local_model():
            out = plan_run.code_context(self.a, GOAL)
        self.assertIn("plan-context.md", out)
        with open(self.out, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), DOWN)

    def test_error_usage_keeps_the_lp_leads(self):
        self.answer = _usage("", error="timeout")
        with self._local_model():
            plan_run.code_context(self.a, GOAL)
        with open(self.out, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), DOWN)

    def test_failed_fill_replaces_stale_file_of_earlier_run(self):
        os.makedirs(os.path.dirname(self.out))
        with open(self.out, "w", encoding="utf-8") as fh:
            fh.write("old context\n")
        self.error = RuntimeError("claude down")
        with self._local_model():
            plan_run.code_context(self.a, GOAL)
        with open(self.out, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), DOWN)

    def test_local_model_up_skips_the_fill(self):
        with self._local_model("## files the local model names\n- src/app.py\n"):
            out = plan_run.code_context(self.a, GOAL)
        self.assertIn("plan-context.md", out)
        self.assertEqual(self.calls, [])

    def test_local_model_raising_falls_back_to_fill(self):
        with mock.patch.object(plan_context, "goal_context", side_effect=OSError("strata socket")):
            out = plan_run.code_context(self.a, GOAL)
        self.assertIn("plan-context.md", out)
        with open(self.out, encoding="utf-8") as fh:
            self.assertIn(FILL, fh.read())

    def test_prompt_names_the_request_and_its_lp_outline(self):
        with self._local_model():
            plan_run.code_context(self.a, GOAL)
        args, _ = self.calls[0]
        prompt = next(x for x in args if "REQUEST:" in x)
        self.assertIn("src/app.py", prompt)
        self.assertIn("run_step", prompt)
        self.assertLessEqual(len(prompt), context_fallback.CONTEXT_FALLBACK_CHARS)


if __name__ == "__main__":
    unittest.main()
