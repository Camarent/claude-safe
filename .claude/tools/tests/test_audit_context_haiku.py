"""audit_context "Related, unchanged" when the local model is down: one headless Haiku session (runner injected), its failure keeps the RELATED_DOWN line."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import audit_context as C
from pipeline import claude
from pipeline.configuration import CONTEXT_FALLBACK_MODEL, CONTEXT_FALLBACK_TURNS, METRICS_LOG, limits
from tests.support.gitrepo import git as _git

DOWN_LINE = "(related files: skipped, local model down)"


def _usage(result, error=""):
    """A claude.usage-shaped dict: every SUMS key present, cost set."""
    u: dict = dict.fromkeys(claude.SUMS, 0)
    u.update(cost_usd=0.25, result=result, error=error)
    return u


def _make_repo(d):
    _git(d, "init", "-q", "-b", "master")
    with open(os.path.join(d, "a.py"), "w") as fh:
        fh.write("x = 1\n")
    with open(os.path.join(d, "b.py"), "w") as fh:
        fh.write("import a\n")
    _git(d, "add", ".")
    _git(d, "commit", "-qm", "one")
    _git(d, "checkout", "-qb", "dev")
    with open(os.path.join(d, "a.py"), "a") as fh:
        fh.write("def foo():\n    return 1\n")
    _git(d, "add", ".")
    _git(d, "commit", "-qm", "two")


def _fake_lp(repo, *a, t=60):
    if a[:2] == ("nav", "outline"):
        return "2:1  function foo\n"
    return "b.py:1 calls foo" if a[:1] == ("find",) else ""


def _fake_uses(repo, f, sym):
    return (["b.py"], False)


class Limits(unittest.TestCase):
    def test_fallback_constants_are_named_in_configuration(self):
        self.assertEqual(CONTEXT_FALLBACK_MODEL, limits.MODEL_HAIKU)
        self.assertIsInstance(CONTEXT_FALLBACK_TURNS, int)


class Related(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.repo = d.name
        _make_repo(self.repo)
        for p in (mock.patch.object(C, "lp", _fake_lp), mock.patch.object(C, "uses_of", _fake_uses)):
            p.start()
            self.addCleanup(p.stop)

    def test_down_runs_haiku_session_and_lists_existing_files(self):
        seen = []

        def runner(args, repo):
            seen.append((args, repo))
            return _usage(json.dumps({"files": ["b.py", "a.py", "missing.py"]}))

        lines = C._related(self.repo, ["a.py"], {"a.py": ["foo"]}, None, run=runner, meter=lambda u: None)[0]
        self.assertIn("- b.py", lines)
        self.assertNotIn("- a.py", lines)
        self.assertNotIn("- missing.py", lines)
        args, repo = seen[0]
        self.assertEqual(repo, self.repo)
        self.assertEqual(args[args.index("--model") + 1], CONTEXT_FALLBACK_MODEL)
        self.assertEqual(args[args.index("--max-turns") + 1], str(CONTEXT_FALLBACK_TURNS))
        prompt = args[-1]
        self.assertIn("find: b.py:1 calls foo", prompt)  # lp find output is in the prompt
        self.assertIn("foo: 1 files", prompt)  # lp nav refs output is in the prompt

    def test_status_is_fallback_when_session_answers(self):
        _lines, status = C._related(self.repo, ["a.py"], {}, None, run=lambda a, r: _usage('{"files": ["b.py"]}'))
        self.assertEqual(status, "fallback")

    def test_runner_failure_keeps_down_line(self):
        def boom(args, repo):
            raise RuntimeError("claude gone")

        self.assertEqual(C._related(self.repo, ["a.py"], {}, None, run=boom), ([DOWN_LINE], "down"))

    def test_session_timeout_keeps_down_line(self):
        lines, status = C._related(self.repo, ["a.py"], {}, None, run=lambda a, r: _usage("", error="wave: session timeout"))
        self.assertEqual((lines, status), ([DOWN_LINE], "down"))

    def test_bad_answer_is_none_verified(self):
        lines, status = C._related(self.repo, ["a.py"], {}, None, run=lambda a, r: _usage("no json here"))
        self.assertEqual((lines[-1], status), ("(none verified)", "none"))


class Main(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.repo = d.name
        _make_repo(self.repo)
        self.out = os.path.join(self.repo, "sub", "ctx.md")
        for p in (mock.patch.object(C, "lp", _fake_lp), mock.patch.object(C, "uses_of", _fake_uses)):
            p.start()
            self.addCleanup(p.stop)

    def run_main(self, runner, model=True):
        buf = io.StringIO()
        args = [self.repo, "--base", "master", "--head", "dev", "--out", self.out, *([] if model else ["--no-model"])]
        with (
            mock.patch("localmodel.related_files.related_unchanged", return_value=None),
            mock.patch.object(C, "_run_session", runner),
            contextlib.redirect_stdout(buf),
        ):
            rc = C.main(args)
        with open(self.out, encoding="utf-8") as fh:
            return rc, fh.read().splitlines()

    def test_no_model_skips_the_session(self):
        runner = mock.Mock(return_value=_usage("{}"))
        rc, _lines = self.run_main(runner, model=False)
        self.assertEqual(rc, 0)
        runner.assert_not_called()

    def test_runner_failure_keeps_stage_green(self):
        def boom(args, repo):
            raise RuntimeError("claude gone")

        rc, lines = self.run_main(boom)
        self.assertEqual(rc, 0)
        self.assertEqual(lines[-1], DOWN_LINE)

    def test_session_cost_is_a_metrics_row(self):
        rc, _lines = self.run_main(lambda a, r: _usage('{"files": ["b.py"]}'))
        self.assertEqual(rc, 0)
        path = os.path.join(os.path.dirname(self.out), METRICS_LOG)
        with open(path, encoding="utf-8") as fh:
            rows = [json.loads(x) for x in fh if x.strip()]
        sess = [r for r in rows if r.get("agent") == C.AUDIT_CONTEXT_AGENT]
        self.assertEqual(len(sess), 1)
        self.assertEqual(sess[0]["ev"], "session")
        self.assertAlmostEqual(sess[0]["cost_usd"], 0.25)
