"""Haiku fallback of the local-model gaps: each call site, with the local model failing, uses one metered Haiku session (fake here) and writes one metrics row."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from haiku import haiku_answer
from localmodel import prereview
from pipeline import metrics, steps_gate
from pipeline import phase_context as pipeline_phase_context
from pipeline import session as session_mod
from pipeline.ctx import Ctx
from pipeline.run import Run
from search import local as search_local

HAIKU_TEXT = "src/x.py  why: the haiku lead"


def _usage(result="", error=""):
    """A claude usage dict with every summed field at zero."""
    return dict.fromkeys(metrics.SUMS, 0) | {"result": result, "error": error}


def _session(result, calls):
    """A fake session function: appends each call to `calls`, answers `result`."""

    def session(args, repo):
        calls.append(args)
        return _usage(result)

    return session


def _metric_rows(c):
    """The metrics rows written through the Ctx of one run."""
    path = Path(c.metrics)
    if not path.exists():
        return []
    return [json.loads(ln) for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


class LocalModelFallbackGapTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name

    def _ctx(self, session):
        return Ctx(Run(stage="s", dir=self.d, session=session))

    def test_pipeline_phase_context_keeps_down_lines(self):
        """pipeline/phase_context.py phase_context takes no fallback: a down digest line stays in the text, no Haiku session runs. The code search that takes its place is tested through localmodel plan_context (test_phase_context_local_down)."""
        calls: list[list[str]] = []
        phase = {"dir": "phase-1", "goal": "goal text", "paths": [], "done_when": "done"}
        fdir = os.path.join(self.d, ".work", "feat")
        os.makedirs(fdir)
        with (
            mock.patch.object(pipeline_phase_context, "ensure_index"),
            mock.patch.object(pipeline_phase_context, "pick_roots", return_value=[self.d]),
            mock.patch.object(pipeline_phase_context, "phase_digest", return_value=[]),
        ):
            text = pipeline_phase_context.phase_context(self.d, fdir, phase, {}, digest=lambda r, t, k: ["(local model down: gone)"])
        self.assertIn("(local model down: gone)", text)
        self.assertEqual(calls, [])

    def test_prereview_down_falls_back_to_haiku(self):
        """pipeline/steps_review.py _prereview_or_review gap (via localmodel/prereview.py run): lp review is down, the Haiku pre-review answers, the paid reviewer is not asked."""
        stage, task = "s", "t1"
        brief = Path(self.d, ".work", stage, f"{task}.md")
        brief.parent.mkdir(parents=True)
        brief.write_text("# t1\n\nfiles: src/x.py\n", encoding="utf-8")
        calls: list[list[str]] = []
        session = _session("PASS", calls)
        c = self._ctx(session)

        def haiku(brief_text, diff):
            return prereview.haiku_review(c, self.d, brief_text, diff)

        with mock.patch.object(prereview, "job_diff", return_value="+x = 1\n"):
            v, note = prereview.run(
                stage,
                task,
                self.d,
                review=lambda _repo, *_a, t=None: (2, "lp: model gone"),
                context=lambda _d, _paths: "",
                haiku=haiku,
            )
        self.assertEqual(v, prereview.DONE)
        self.assertIn("Haiku pre-review", note)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(_metric_rows(c)), 1)

    def test_prereview_down_without_haiku_skips(self):
        """Mutation check for the gap above: no Haiku fallback, the down review is SKIPPED (the paid reviewer decides)."""
        stage, task = "s", "t1"
        brief = Path(self.d, ".work", stage, f"{task}.md")
        brief.parent.mkdir(parents=True)
        brief.write_text("# t1\n\nfiles: src/x.py\n", encoding="utf-8")
        with mock.patch.object(prereview, "job_diff", return_value="+x = 1\n"):
            v, _ = prereview.run(stage, task, self.d, review=lambda _repo, *_a, t=None: (2, "lp: model gone"), context=lambda _d, _paths: "")
        self.assertEqual(v, prereview.SKIPPED)

    def test_haiku_review_fail_with_quote_in_diff_is_fail(self):
        """A Haiku FAIL whose quoted line stands on a +/- line of the diff keeps the FAIL verdict."""
        diff = "diff --git a/src/x.py b/src/x.py\n--- a/src/x.py\n+++ b/src/x.py\n+x = 1\n"
        c = self._ctx(_session("FAIL\nlost the value | src/x.py:4 x = 1", []))
        v, note = prereview.haiku_review(c, self.d, "# t1\n", diff)
        self.assertEqual(v, prereview.FAIL)
        self.assertIn("src/x.py:4", note)

    def test_haiku_review_fail_without_quote_passes_on(self):
        """A Haiku FAIL with no file:line quote is a guess: verified_fail passes it on as DONE."""
        c = self._ctx(_session("FAIL\nsomething looks off", []))
        v, note = prereview.haiku_review(c, self.d, "# t1\n", "+x = 1\n")
        self.assertEqual(v, prereview.DONE)
        self.assertIn("unclear, passed on", note)

    def test_haiku_review_empty_result_gives_none(self):
        """An empty Haiku answer gives None: the caller falls through to the paid reviewer."""
        c = self._ctx(_session("   ", []))
        self.assertIsNone(prereview.haiku_review(c, self.d, "# t1\n", "+x = 1\n"))

    def test_haiku_review_session_error_gives_none(self):
        """A session that reports an error gives None and still writes its metrics row."""
        calls: list[list[str]] = []

        def failing(args, repo):
            calls.append(args)
            return _usage(error="rate limited")

        c = self._ctx(failing)
        self.assertIsNone(prereview.haiku_review(c, self.d, "# t1\n", "+x = 1\n"))
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(_metric_rows(c)), 1)

    def test_haiku_review_session_raise_gives_none(self):
        """A session that raises gives None: haiku_answer logs it and the caller runs on."""

        def raising(args, repo):
            raise RuntimeError("session crashed")

        c = self._ctx(raising)
        self.assertIsNone(prereview.haiku_review(c, self.d, "# t1\n", "+x = 1\n"))

    def test_haiku_review_metrics_row_is_category_review(self):
        """The Haiku pre-review logs its usage row under category review, not context (kind is the third argument of metrics.session_line)."""
        c = self._ctx(_session("PASS", []))
        with mock.patch.object(metrics, "session_line") as line:
            prereview.haiku_review(c, self.d, "# t1\n", "+x = 1\n")
        self.assertEqual(line.call_count, 1)
        self.assertEqual(line.call_args.args[2], "review")

    def test_gate_veto_down_uses_haiku(self):
        """pipeline/steps_gate.py _gate_veto gap: the judge FAIL report marks the local model down, one metered Haiku session writes the veto reason."""
        calls: list[list[str]] = []
        session = _session(HAIKU_TEXT, calls)
        c = self._ctx(session)
        a = SimpleNamespace(stage="s", dir=self.d, session=session)
        rep_file = Path(self.d, "gate.md")
        rep_file.write_text("VERDICT: FAIL\njudge FAIL: brief broken (local model down)\n", encoding="utf-8")
        r = steps_gate._gate_veto(a, {"id": "task-1"}, {"file": "f.md"}, {"file": str(rep_file)}, haiku=lambda p: haiku_answer(a, c, self.d, p))
        self.assertEqual(r["action"], "ask_main")
        self.assertIn(HAIKU_TEXT, r["message"])
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(_metric_rows(c)), 1)

    def test_one_call_down_falls_back_to_haiku(self):
        """search/local.py one_call gap: the local model raises, the Haiku fallback's answer is printed."""
        answer = json.dumps({"verdict": "PASS", "reason": "haiku pass"})
        calls: list[list[str]] = []
        session = _session(answer, calls)
        c = self._ctx(session)
        a = SimpleNamespace(session=session)
        with mock.patch("localmodel.askmodel.llm", side_effect=OSError("model gone")):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = search_local.one_call("review this", fallback=lambda p: haiku_answer(a, c, self.d, p))
        self.assertEqual(rc, 0)
        self.assertIn("haiku pass", buf.getvalue())
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(_metric_rows(c)), 1)

    def test_one_call_default_fallback_is_one_haiku_session(self):
        """search/local.py one_call with no injected fallback: the local model is down, the default Haiku fallback answers once."""
        answer = json.dumps({"verdict": "PASS", "reason": "default haiku pass"})
        calls: list[list[str]] = []
        session = _session(answer, calls)
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.d)
        buf = io.StringIO()
        with (
            mock.patch("localmodel.askmodel.llm", side_effect=OSError("model gone")),
            mock.patch.object(session_mod, "session_of", return_value=session),
            contextlib.redirect_stdout(buf),
        ):
            rc = search_local.one_call("review this")
        self.assertEqual(rc, 0)
        self.assertIn("default haiku pass", buf.getvalue())
        self.assertEqual(len(calls), 1)

    def test_cmd_review_down_falls_back_to_haiku(self):
        """search/local.py cmd_review gap: the local review raises, the Haiku fallback reviews the brief and diff."""
        answer = json.dumps({"verdict": "FAIL", "reason": "haiku fail", "findings": []})
        calls: list[list[str]] = []
        session = _session(answer, calls)
        c = self._ctx(session)
        a = SimpleNamespace(session=session)
        brief = Path(self.d, "b.md")
        brief.write_text("brief text", encoding="utf-8")
        diff = Path(self.d, "d.diff")
        diff.write_text("+x = 1\n", encoding="utf-8")
        with mock.patch("localmodel.askmodel.llm", side_effect=OSError("model gone")):
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = search_local.cmd_review(["--brief", str(brief), "--diff", str(diff)], fallback=lambda p: haiku_answer(a, c, self.d, p))
        self.assertEqual(rc, 1)
        self.assertIn("haiku fail", buf.getvalue())
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(_metric_rows(c)), 1)


if __name__ == "__main__":
    unittest.main()
