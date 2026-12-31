"""fixer_metrics: the fixer_run row written by record_run, the summary line, and the feature retro line that reads the phase metrics logs."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import fixer_metrics
from pipeline.configuration import EV_FIXER_RUN, METRICS_LOG
from retro import feature_retro


def _run(status, cost_usd=None, tokens=None):
    return {"ev": EV_FIXER_RUN, "status": status, "cost_usd": cost_usd, "tokens": tokens}


class RecordRunTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.stage_dir = os.path.join(t.name, "stage-a")

    def read_rows(self):
        with open(os.path.join(self.stage_dir, METRICS_LOG), encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    def test_appends_one_row_with_unreported_tokens_and_cost_as_null(self):
        fixer_metrics.record_run(self.stage_dir, ask_ids=["a1", "a2"], start=100.0, end=160.5, status="fixed")
        rows = self.read_rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["ev"], EV_FIXER_RUN)
        self.assertEqual(rows[0]["stage"], "stage-a")
        self.assertEqual(rows[0]["ask_ids"], ["a1", "a2"])
        self.assertEqual((rows[0]["start"], rows[0]["end"]), (100.0, 160.5))
        self.assertEqual(rows[0]["status"], "fixed")
        self.assertIsNone(rows[0]["tokens"])
        self.assertIsNone(rows[0]["cost_usd"])

    def test_keeps_reported_tokens_and_cost(self):
        fixer_metrics.record_run(self.stage_dir, ask_ids=["a1"], start=1.0, end=2.0, status="partial", spent=(1234, 0.5))
        rows = self.read_rows()
        self.assertEqual((rows[0]["tokens"], rows[0]["cost_usd"]), (1234, 0.5))

    def test_stores_block_digest_and_read_runs_returns_only_fixer_rows(self):
        fixer_metrics.record_run(self.stage_dir, ask_ids=["a1"], start=1.0, end=2.0, status="needs-lead", block_digest="abc")
        with open(os.path.join(self.stage_dir, METRICS_LOG), "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ev": "other", "ts": 0}) + "\n")
        runs = fixer_metrics.read_runs(self.stage_dir)
        self.assertEqual([(r["status"], r["block_digest"]) for r in runs], [("needs-lead", "abc")])

    def test_read_runs_of_missing_log_is_empty(self):
        self.assertEqual(fixer_metrics.read_runs(self.stage_dir), [])

    def test_unknown_status_raises_and_writes_nothing(self):
        with self.assertRaises(ValueError):
            fixer_metrics.record_run(self.stage_dir, ask_ids=["a1"], start=1.0, end=2.0, status="done")
        self.assertFalse(os.path.exists(os.path.join(self.stage_dir, METRICS_LOG)))


class SummaryLineTest(unittest.TestCase):
    def test_counts_each_status_and_sums_cost(self):
        rows = [_run("fixed", 0.25), _run("fixed", 0.25), _run("partial", 0.5), _run("needs-lead", 0.0), _run("failed", 1.0)]
        self.assertEqual(
            fixer_metrics.summary_line(rows),
            "fixer runs: 5, fixed 2, partial 1, needs-lead 1, needs-owner 0, failed 1, cost $2.00",
        )

    def test_needs_lead_is_not_counted_as_fixed(self):
        rows = [_run("needs-lead", 0.0)]
        self.assertEqual(fixer_metrics.summary_line(rows), "fixer runs: 1, fixed 0, partial 0, needs-lead 1, needs-owner 0, failed 0, cost $0.00")

    def test_names_runs_without_cost(self):
        rows = [_run("fixed", 0.1), _run("failed", None)]
        self.assertEqual(
            fixer_metrics.summary_line(rows),
            "fixer runs: 2, fixed 1, partial 0, needs-lead 0, needs-owner 0, failed 1, cost $0.10 (1 runs without cost)",
        )

    def test_skips_rows_of_other_events(self):
        rows = [{"ev": "session", "status": "fixed", "cost_usd": 9.0}, _run("partial", 0.3)]
        self.assertEqual(fixer_metrics.summary_line(rows), "fixer runs: 1, fixed 0, partial 1, needs-lead 0, needs-owner 0, failed 0, cost $0.30")

    def test_no_rows_gives_zero_line(self):
        self.assertEqual(fixer_metrics.summary_line([]), "fixer runs: 0, fixed 0, partial 0, needs-lead 0, needs-owner 0, failed 0, cost $0.00")


class FeatureRetroFixerLineTest(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.feature_dir = os.path.join(t.name, "feat")

    def test_reads_fixer_runs_of_every_phase(self):
        p1 = os.path.join(self.feature_dir, "phases", "p1")
        p2 = os.path.join(self.feature_dir, "phases", "p2")
        fixer_metrics.record_run(p1, ask_ids=["a1"], start=1.0, end=2.0, status="fixed", spent=(None, 0.2))
        fixer_metrics.record_run(p2, ask_ids=["a2"], start=3.0, end=4.0, status="needs-lead")
        self.assertEqual(
            feature_retro.fixer_line(self.feature_dir),
            "fixer runs: 2, fixed 1, partial 0, needs-lead 1, needs-owner 0, failed 0, cost $0.20 (1 runs without cost)",
        )

    def test_each_fix_report_says_what_became_of_the_root_cause(self):
        head = "ask id: {}\nstep: s\ncause: code\nstatus: fixed\nproof command: true\n"
        fixes = os.path.join(self.feature_dir, "phases", "p1", "fixes")
        os.makedirs(fixes)
        for ask, tail in (("a1", "root cause: task L4 in the pipeline project\n"), ("a2", "")):
            with open(os.path.join(fixes, f"fix-{ask}.md"), "w", encoding="utf-8") as fh:
                fh.write(head.format(ask) + tail)
        self.assertEqual(
            feature_retro.root_cause_lines(self.feature_dir),
            ["- p1 a1, cause code: root cause task L4 in the pipeline project", "- p1 a2, cause code: root cause not recorded"],
        )

    def test_no_phases_gives_zero_line(self):
        self.assertEqual(
            feature_retro.fixer_line(self.feature_dir),
            "fixer runs: 0, fixed 0, partial 0, needs-lead 0, needs-owner 0, failed 0, cost $0.00",
        )


if __name__ == "__main__":
    unittest.main()
