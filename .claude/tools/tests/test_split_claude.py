"""Characterization of the claude.py split: every name claude.py defined before the split stays importable from pipeline.claude,
the process-tracking group (LIVE, STOPPING, track, untrack, PGID_LOCK, pgid_record, pgid_forget, kill_group, kill_all, kill_on_signal)
lives in pipeline.claude_proc and is re-exported as the same objects, claude_args / report_done / pgid_record / pgid_forget keep their
behaviour on small fixtures, and both pipeline/claude*.py modules stay under 500 lines."""

import importlib
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude

PIPELINE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline")
LINE_LIMIT = 500

# names claude.py defined (defs, classes, assigns) before the split, pinned as they were
HEAD_DEFINED = [
    "ENV_PIPELINE_TOKEN",
    "NO_TOKEN_AGENTS",
    "SUMS",
    "flags",
    "default_timeout",
    "project_allow",
    "scratch_allow_args",
    "claude_args",
    "report_done",
    "LIVE",
    "STOPPING",
    "track",
    "untrack",
    "PGID_LOCK",
    "pgid_record",
    "pgid_forget",
    "kill_group",
    "kill_all",
    "kill_on_signal",
    "_wait",
    "artifact_allow",
    "add_dirs",
    "add_dir_allow",
    "session_env",
    "run_claude",
    "_session_result",
    "_transcript_tool_uses",
    "tool_counts",
    "search_counts",
    "guard_rows",
    "denial_lines",
    "_take_guard",
    "MAX_TURNS_SUBTYPE",
    "max_turns_of",
    "usage",
    "LIMIT_RE",
    "RESET_IN_RE",
    "RESET_AT_RE",
    "MONTHS",
    "LimitWait",
    "_reset_time",
    "_relative_s",
    "_absolute_wait",
    "limit_wait",
    "limit_wait_s",
    "_limit_sleep",
    "limit_probe",
    "denial_env",
    # imported names that tests read through pipeline.claude
    "INIT_PID",
    "LIMIT_FALLBACK_S",
]

# the process-tracking group, now owned by pipeline.claude_proc and re-exported by pipeline.claude
PROC_GROUP = [
    "LIVE",
    "STOPPING",
    "track",
    "untrack",
    "PGID_LOCK",
    "pgid_record",
    "pgid_forget",
    "kill_group",
    "kill_all",
    "kill_on_signal",
]


class ClaudeSplitNames(unittest.TestCase):
    def test_every_head_name_importable_from_claude(self):
        missing = [n for n in HEAD_DEFINED if not hasattr(claude, n)]
        self.assertEqual(missing, [])

    def test_proc_group_is_the_same_object_in_claude_proc(self):
        proc = importlib.import_module("pipeline.claude_proc")
        for name in PROC_GROUP:
            with self.subTest(name=name):
                self.assertIs(getattr(claude, name), getattr(proc, name))


class ClaudeSplitBehaviour(unittest.TestCase):
    def test_claude_args_keeps_flags_and_prompt_last(self):
        with tempfile.TemporaryDirectory() as d:
            args = claude.claude_args("dev", "haiku", "low", "PROMPT", dir=d)
        self.assertEqual(args[:1], ["-p"])
        self.assertEqual(args[args.index("--agent") + 1], "dev")
        self.assertEqual(args[args.index("--model") + 1], "haiku")
        self.assertEqual(args[args.index("--effort") + 1], "low")
        self.assertNotIn("--max-turns", args)
        self.assertEqual(args[-2:], ["--", "PROMPT"])

    def test_claude_args_max_turns_only_when_positive(self):
        with tempfile.TemporaryDirectory() as d:
            args = claude.claude_args("dev", None, None, "P", dir=d, max_turns=7)
        self.assertEqual(args[args.index("--max-turns") + 1], "7")
        self.assertNotIn("--model", args)

    def test_report_done_needs_verdict_first_line(self):
        with tempfile.TemporaryDirectory() as d:
            good = os.path.join(d, "good.md")
            bad = os.path.join(d, "bad.md")
            with open(good, "w") as f:
                f.write("VERDICT: DONE\nbody\n")
            with open(bad, "w") as f:
                f.write("body\nVERDICT: DONE\n")
            self.assertTrue(claude.report_done(good))
            self.assertFalse(claude.report_done(bad))
            self.assertFalse(claude.report_done(os.path.join(d, "missing.md")))

    def test_pgid_record_and_forget_on_tmp_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "stage.pgid")
            claude.pgid_record(path, 101)
            claude.pgid_record(path, 202)
            with open(path) as f:
                self.assertEqual(f.read(), "101\n202\n")
            claude.pgid_forget(path, 101)
            with open(path) as f:
                self.assertEqual(f.read(), "202\n")
            claude.pgid_forget(path, 202)
            self.assertFalse(os.path.exists(path))


class ClaudeSplitSize(unittest.TestCase):
    def test_claude_and_claude_proc_under_limit(self):
        for name in ("claude.py", "claude_proc.py"):
            with self.subTest(name=name), open(os.path.join(PIPELINE, name), encoding="utf-8") as f:
                lines = sum(1 for _ in f)
            self.assertLess(lines, LINE_LIMIT, name)


if __name__ == "__main__":
    unittest.main()
