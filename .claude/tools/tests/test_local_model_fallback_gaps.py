"""Haiku fallback of the local-model gaps in docs/local-model-fallback-audit.md: each call site, with the local model failing, uses one metered Haiku session (fake here) and writes one metrics row."""

import contextlib
import io
import json
import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import plan_context, prereview
from pipeline import audit_phases, briefs_leads, metrics, stage_recall, steps_gate
from pipeline import phase_context as pipeline_phase_context
from pipeline import session as session_mod
from pipeline.context_fallback import context_fallback, haiku_answer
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

    def _haiku(self, c, session):
        """The Haiku fill as the call sites wire it: one metered session through the context_fallback helper."""
        a = SimpleNamespace(session=session)
        return a, lambda t: context_fallback(a, c, self.d, t)

    def test_pipeline_phase_context_falls_back_to_haiku(self):
        """pipeline/phase_context.py phase_context gap: the digest reports the local model down, the Haiku fill replaces it."""
        calls: list[list[str]] = []
        session = _session(HAIKU_TEXT, calls)
        c = self._ctx(session)
        _a, fallback = self._haiku(c, session)
        phase = {"dir": "phase-1", "goal": "goal text", "paths": [], "done_when": "done"}
        fdir = os.path.join(self.d, ".work", "feat")
        os.makedirs(fdir)
        with (
            mock.patch.object(pipeline_phase_context, "ensure_index"),
            mock.patch.object(pipeline_phase_context, "pick_roots", return_value=[self.d]),
            mock.patch.object(pipeline_phase_context, "phase_digest", return_value=[]),
            mock.patch("search.leadparts.outline_lines", return_value=[]),
            mock.patch("search.leadparts.symbol_lines", return_value=[]),
        ):
            text = pipeline_phase_context.phase_context(self.d, fdir, phase, {}, digest=lambda r, t, k: ["(local model down: gone)"], fallback=fallback)
        self.assertIn(HAIKU_TEXT, text)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(_metric_rows(c)), 1)

    def test_pipeline_phase_context_without_fallback_keeps_down_lines(self):
        """Mutation check for the gap above: no fallback, no Haiku session, the down line stays."""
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

    def test_plan_context_section_digest_falls_back_to_haiku(self):
        """localmodel/plan_context.py phase_context gap: the local model is down, the phase digest asks Haiku through context_fallback."""
        calls: list[list[str]] = []
        session = _session(HAIKU_TEXT, calls)
        c = self._ctx(session)
        _a, fallback = self._haiku(c, session)
        with (
            mock.patch.object(plan_context, "pick_roots", return_value=[self.d]),
            mock.patch.object(plan_context, "model_files", side_effect=RuntimeError("model gone")),
            mock.patch("search.leadparts.outline_lines", return_value=[]),
            mock.patch("search.leadparts.symbol_lines", return_value=[]),
        ):
            lines = plan_context._phase_digest(self.d, "goal text", {"mode": "section"}, fallback=fallback)
        self.assertIn(HAIKU_TEXT, "\n".join(lines))
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(_metric_rows(c)), 1)

    def test_plan_context_without_fallback_keeps_down_lines(self):
        """Mutation check for the gap above: no fallback, no Haiku session, the down line stays."""
        calls: list[list[str]] = []
        with (
            mock.patch.object(plan_context, "pick_roots", return_value=[self.d]),
            mock.patch.object(plan_context, "model_files", side_effect=RuntimeError("model gone")),
        ):
            lines = plan_context._phase_digest(self.d, "goal text", {"mode": "section"}, fallback=None)
        self.assertTrue(any(ln.startswith("(local model down") for ln in lines))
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

    def test_search_leads_down_falls_back_to_haiku(self):
        """pipeline/briefs_leads.py _search_leads gap: local.py find fails, the Haiku lead fill answers."""
        calls: list[list[str]] = []
        session = _session(HAIKU_TEXT, calls)
        c = self._ctx(session)
        _a, fallback = self._haiku(c, session)
        with (
            mock.patch.object(briefs_leads, "run_py", side_effect=RuntimeError("model gone")),
            mock.patch.object(briefs_leads, "extra_leads", return_value=""),
            mock.patch("search.leadparts.outline_lines", return_value=[]),
            mock.patch("search.leadparts.symbol_lines", return_value=[]),
        ):
            out = briefs_leads._search_leads(self.d, "goal text", fallback=fallback)
        self.assertIn(HAIKU_TEXT, out)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(_metric_rows(c)), 1)

    def test_stage_context_down_falls_back_to_haiku(self):
        """pipeline/stage_recall.py stage_context gap: the plan-context file reports the local model down, the Haiku fill is appended."""
        calls: list[list[str]] = []
        session = _session(HAIKU_TEXT, calls)
        c = self._ctx(session)
        _a, fallback = self._haiku(c, session)
        sdir = os.path.join(self.d, ".work", "s")
        os.makedirs(sdir)
        cf = Path(sdir, "plan-context.md")
        cf.write_text("(local model down: gone)\n", encoding="utf-8")
        with (
            mock.patch.object(stage_recall, "changed_files", return_value=["a.py"]),
            mock.patch.object(stage_recall, "_stage_tasks", return_value=[("task-1.md", "t", ["a.py"], "done")]),
            mock.patch.object(stage_recall, "find_context_files", return_value=[str(cf)]),
            mock.patch.object(stage_recall, "all_recall", return_value=(1, 1, [])),
            mock.patch.object(stage_recall, "named_count", return_value=1),
            mock.patch.object(stage_recall, "_log_recall"),
            mock.patch("search.leadparts.outline_lines", return_value=[]),
            mock.patch("search.leadparts.symbol_lines", return_value=[]),
        ):
            text = stage_recall.stage_context(self.d, sdir, "b", "h", {}, fallback=fallback)
        self.assertIn(HAIKU_TEXT, text)
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(_metric_rows(c)), 1)

    def test_reaudit_plan_vs_changes_step_falls_back_to_haiku(self):
        """pipeline/audit_phases.py reaudit_context_steps gap: the re-audit's plan-vs-changes command, run as built, reaches the Haiku fill of plan_context stage when the local model is down: one Haiku answer, one metrics row."""
        made: list[dict] = []

        def fake_step(sid, *args, **kw):
            made.append({"id": sid, "cmd": next((x for x in args if isinstance(x, str) and " " in x), "")})
            return made[-1]

        a = SimpleNamespace(stage="s", dir=self.d)
        with (
            mock.patch.object(audit_phases, "audit_base", return_value="b"),
            mock.patch.object(audit_phases, "_wb", return_value="h"),
            mock.patch.object(audit_phases, "tool_cmd", side_effect=lambda p: f"python3 {p}"),
            mock.patch.object(audit_phases, "block_args", return_value=""),
            mock.patch.object(audit_phases, "step", side_effect=fake_step),
        ):
            audit_phases.reaudit_context_steps(a, {}, "audits", True, "-2")
        cmd = next(s["cmd"] for s in made if s["id"] == "plan-vs-changes-2")
        tokens = shlex.split(cmd)
        argv = tokens[tokens.index("stage") :]
        argv[argv.index("--out") + 1] = os.path.join(self.d, "plan-vs-changes.md")
        calls: list[list[str]] = []
        session = _session(HAIKU_TEXT, calls)

        def local_down_stage_context(repo, sdir, base, head, cfg=None, fallback=None):
            """The local model is down: the stage context asks the fallback for its fill."""
            return fallback("stage context of s: plan vs changes") if fallback else ""

        with (
            mock.patch.object(plan_context, "stage_context", side_effect=local_down_stage_context),
            mock.patch.object(session_mod, "session_of", return_value=session),
            mock.patch.object(metrics, "session_line") as line,
            mock.patch("search.leadparts.outline_lines", return_value=[]),
            mock.patch("search.leadparts.symbol_lines", return_value=[]),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(plan_context.main(argv), 0)
        out = Path(self.d, "plan-vs-changes.md").read_text(encoding="utf-8")
        self.assertIn(HAIKU_TEXT, out)
        self.assertEqual(len(calls), 1)
        self.assertEqual(line.call_count, 1)


if __name__ == "__main__":
    unittest.main()
