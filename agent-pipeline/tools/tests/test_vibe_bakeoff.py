"""vibe_bakeoff: candidates from the trial doc (DROPPED skipped), fixed cases through a fake vibe, per-run result fields, setup-vs-model cause."""

import contextlib
import io
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import vibe_bakeoff as vb
from tests.support.tmpdirs import tracked_mkdtemp
from tests.support.vibe_home import without_sign_in

DOC = (
    "Account limits: `mistral-large-4-0`, `zai-glm-5-3`, `deepseek-v4-1-flash-1017`.\n"
    "Retiring candidates DROPPED: `zai-glm-5-3`.\n"
    "Price note: `gpt-x-9-mini` is not a candidate.\n"
)

# fake vibe: logs each invocation, writes export.json like vibe; the deepseek run writes a denied journal event and fails;
# a `broken` model writes a malformed export.json and a journal with one bad line and one denied event, then exits 0
FAKE_VIBE = """
import json, os, sys
args = sys.argv[1:]
outdir = args[args.index("--output-dir") + 1]
model = args[args.index("--model") + 1]
with open({log!r}, "a", encoding="utf-8") as f:
    f.write(model + "\\n")
if "broken" in model:
    with open(os.path.join(outdir, "export.json"), "w", encoding="utf-8") as f:
        f.write("{{not json")
    with open(os.path.join(outdir, "journal.jsonl"), "w", encoding="utf-8") as f:
        f.write("{{bad line\\n" + json.dumps({{"event": "denied_tool_call", "tool": "bash"}}) + "\\n")
    sys.exit(0)
if "deepseek" in model:
    with open(os.path.join(outdir, "journal.jsonl"), "w", encoding="utf-8") as f:
        f.write(json.dumps({{"event": "denied_tool_call", "tool": "bash"}}) + "\\n")
    sys.exit(1)
export = {{
    "usage": {{"input_tokens": 1000, "cached_tokens": 200, "output_tokens": 100}},
    "gate_pass": True,
    "reviewer_verdict": "ok",
    "steps": 4,
    "tool_calls": [{{"status": "ok"}}, {{"status": "denied"}}, {{"status": "failed"}}],
    "files_read": ["a.py", "b.md"],
}}
with open(os.path.join(outdir, "export.json"), "w", encoding="utf-8") as f:
    json.dump(export, f)
"""


class CandidateTests(unittest.TestCase):
    def test_dropped_model_is_skipped(self):
        ids, dropped = vb.candidates(DOC)
        self.assertEqual(ids, ["mistral-large-4-0", "deepseek-v4-1-flash-1017"])
        self.assertEqual(dropped, ["zai-glm-5-3"])

    def test_ids_outside_candidate_line_are_not_candidates(self):
        ids, _ = vb.candidates(DOC)
        self.assertNotIn("gpt-x-9-mini", ids)

    def test_none_word_prefix_does_not_clear_dropped(self):
        ids, dropped = vb.candidates("Account limits: `a-1-x`.\nDROPPED: nonesuch `a-1-x`.\n")
        self.assertEqual((ids, dropped), ([], ["a-1-x"]))

    def test_dropped_none_line_drops_nothing(self):
        ids, dropped = vb.candidates("Account limits: `a-1-x`.\nDROPPED: none.\n")
        self.assertEqual((ids, dropped), (["a-1-x"], []))


class ClassifyTests(unittest.TestCase):
    def test_denied_call_on_failed_run_is_setup(self):
        self.assertEqual(vb.classify([{"event": "denied_tool_call"}], True, 1.0), "setup")

    def test_wrong_cwd_on_slow_run_is_setup(self):
        self.assertEqual(vb.classify([{"event": "wrong_cwd"}], False, 999.0, slow_s=10), "setup")

    def test_failed_run_without_setup_event_is_model(self):
        self.assertEqual(vb.classify([], True, 1.0), "model")

    def test_slow_run_without_setup_event_is_model(self):
        self.assertEqual(vb.classify([], False, 999.0, slow_s=10), "model")

    def test_clean_fast_run_has_no_cause(self):
        self.assertIsNone(vb.classify([], False, 1.0))


class CostTests(unittest.TestCase):
    def test_cost_priced_from_token_counts(self):
        usage = {"input_tokens": 1000, "cached_tokens": 200, "output_tokens": 100}
        # 800 fresh * 0.70 + 200 cached * 0.07 + 100 out * 2.10, per 1M tokens
        self.assertEqual(vb.cost_usd("mistral-large-4-0", usage), 0.000784)

    def test_unpriced_model_costs_zero(self):
        self.assertEqual(vb.cost_usd("unknown-1", {"input_tokens": 5}), 0.0)


class BakeoffTests(unittest.TestCase):
    def setUp(self):
        without_sign_in(self)
        self.repo = tracked_mkdtemp(prefix="vb-repo-")
        self.log = os.path.join(tracked_mkdtemp(prefix="vb-log-"), "invoked.txt")
        self.fake = os.path.join(tracked_mkdtemp(prefix="vb-fake-"), "fake_vibe.py")
        Path(self.fake).write_text(FAKE_VIBE.format(log=self.log), encoding="utf-8")
        self.vibe = (sys.executable, "-I", self.fake)

    def invoked(self):
        return Path(self.log).read_text(encoding="utf-8").split() if os.path.exists(self.log) else []

    def test_dropped_model_never_invoked_and_cases_run_per_model(self):
        results = vb.bakeoff(DOC, self.repo, self.vibe, slow_s=999)
        self.assertNotIn("zai-glm-5-3", self.invoked())
        self.assertEqual(sorted({r["model"] for r in results}), ["deepseek-v4-1-flash-1017", "mistral-large-4-0"])
        self.assertEqual(len(results), 2 * len(vb.CASES))

    def test_every_result_field_recorded(self):
        results = vb.bakeoff(DOC, self.repo, self.vibe, slow_s=999)
        for r in results:
            self.assertEqual(tuple(r), vb.RESULT_FIELDS)
        ok = next(r for r in results if r["model"] == "mistral-large-4-0")
        self.assertTrue(ok["gate_pass"])
        self.assertEqual(ok["reviewer_verdict"], "ok")
        self.assertEqual(ok["tokens"], 1100)
        self.assertEqual(ok["cost_usd"], 0.000784)
        self.assertEqual(ok["steps"], 4)
        self.assertEqual((ok["denied"], ok["failed"]), (1, 1))
        self.assertEqual(ok["files_read"], ["a.py", "b.md"])
        self.assertIsNone(ok["cause"])
        self.assertGreaterEqual(ok["seconds"], 0.0)

    def test_failed_deepseek_run_marked_setup_not_model(self):
        results = vb.bakeoff(DOC, self.repo, self.vibe, slow_s=999)
        bad = [r for r in results if r["model"] == "deepseek-v4-1-flash-1017"]
        self.assertTrue(bad)
        self.assertTrue(all(r["cause"] == "setup" and not r["gate_pass"] for r in bad))

    def test_malformed_export_and_journal_are_failed_run_not_crash(self):
        r = vb.run_case("broken-1-0", "dev-tier-2", "p", self.repo, self.vibe, slow_s=999)
        self.assertFalse(r["gate_pass"])
        self.assertEqual((r["tokens"], r["steps"], r["denied"], r["files_read"]), (0, 0, 0, []))
        self.assertEqual(r["cause"], "setup")
        self.assertEqual(tuple(r), vb.RESULT_FIELDS)

    def test_table_has_row_per_result(self):
        results = vb.bakeoff(DOC, self.repo, self.vibe, slow_s=999)
        lines = vb.table(results).splitlines()
        self.assertEqual(len(lines), 1 + len(results))
        self.assertIn("mistral-large-4-0", lines[1])

    def test_run_without_doc_exits_with_usage(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as exit_ctx:
            vb.main([])
        self.assertEqual(exit_ctx.exception.code, 2)
        self.assertIn("usage:", err.getvalue())
        self.assertIn("--doc", err.getvalue())

    def test_main_prints_table_from_doc(self):
        doc = tracked_mkdtemp(prefix="vb-doc-")
        path = os.path.join(doc, "trial.md")
        Path(path).write_text(DOC, encoding="utf-8")
        out = _capture(vb.main, ["--doc", path, "--repo", self.repo, "--vibe", " ".join(self.vibe), "--slow", "999"])
        self.assertIn("mistral-large-4-0 | dev-tier-2", out)
        self.assertNotIn("zai-glm-5-3 |", out)

    def test_it_refuses_to_run_beside_a_browser_sign_in(self):
        store = Path(os.environ["HOME"], ".vibe")
        store.mkdir()
        (store / "auth_mechanism.json").write_text('{"mechanism": "oidc"}', encoding="utf-8")
        doc = os.path.join(self.repo, "trial.md")
        Path(doc).write_text(DOC, encoding="utf-8")
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = vb.main(["--doc", doc, "--repo", self.repo, "--vibe", " ".join(self.vibe)])
        self.assertEqual((code, self.invoked()), (2, []))
        self.assertEqual(len(err.getvalue().strip().splitlines()), 1)


class VibeCommandTests(unittest.TestCase):
    def test_a_command_not_running_vibe_is_refused(self):
        with mock.patch.object(vb, "VIBE_CMD", "/bin/sh -c x"):
            with self.assertRaises(ValueError):
                vb.bakeoff_command()
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                code = vb.main(["--doc", "unused.md"])
        self.assertEqual(code, 2)
        self.assertEqual(len(err.getvalue().strip().splitlines()), 1)

    def test_a_command_running_vibe_passes(self):
        with mock.patch.object(vb, "VIBE_CMD", "/usr/local/bin/vibe --x"):
            self.assertEqual(vb.bakeoff_command(), ("/usr/local/bin/vibe", "--x"))

    def test_explicit_vibe_flag_passes_any_command(self):
        with mock.patch.object(vb, "VIBE_CMD", "/bin/sh -c x"):
            self.assertEqual(vb.bakeoff_command("/fake/path/fake_vibe --flag"), ("/fake/path/fake_vibe", "--flag"))

    def test_empty_explicit_vibe_is_refused(self):
        with self.assertRaises(ValueError):
            vb.bakeoff_command("  ")


def _capture(fn, argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn(argv)
    return buf.getvalue()


if __name__ == "__main__":
    unittest.main()
