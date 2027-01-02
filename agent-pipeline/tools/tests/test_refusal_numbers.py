"""retro/refusal_numbers.py (a section of cs-numbers): the calls of each role that were refused, failed or cut, and their cost."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import fixer_metrics
from retro import refusal_numbers, run_numbers

HOOK = "PreToolUse:Bash hook error: "
OK, ERROR = False, True


def answer(n, calls, output):
    """One model answer that makes CALLS tool calls and costs as much as its OUTPUT tokens."""
    content = [{"type": "tool_use", "id": f"c{n}-{i}", "name": "Bash", "input": {"command": "x"}} for i in range(calls)]
    usage = {"input_tokens": 0, "output_tokens": output, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
    return {"type": "assistant", "message": {"id": f"m{n}", "model": "claude-haiku-4-5", "usage": usage, "content": content}}


def results(n, *texts):
    return {
        "type": "user",
        "message": {"content": [{"type": "tool_result", "tool_use_id": f"c{n}-{i}", "is_error": bad, "content": text} for i, (bad, text) in enumerate(texts)]},
    }


TRANSCRIPT = [
    answer(1, 2, 100),
    answer(1, 2, 100),  # one answer may have two records
    results(1, (ERROR, HOOK + "Run `git -C /p status` instead of `cd /p` before git"), (OK, "fine")),
    answer(2, 1, 200),
    results(2, (ERROR, "Exit code 1\nFAIL exit 1 (log: /x.log)\nE  No such file or directory")),  # a red test is a result
    answer(3, 1, 100),
    results(3, (ERROR, "File does not exist. Note: your current working directory is /p")),
    answer(4, 1, 500),
    results(4, (OK, "a\nb\n... 12 more lines\n")),
    answer(5, 1, 100),
    results(5, (ERROR, HOOK + "Run `git -C /p log` instead of `cd /p` before git")),
]


class OutcomeTest(unittest.TestCase):
    def test_each_result_gets_its_outcome_and_kind(self):
        for text, bad, want in (
            (HOOK + "Run `cs-qrun -- <command>` alone: one qrun per Bash call.", ERROR, ("refused", "qrun alone")),
            (HOOK + "a text no pattern knows", ERROR, ("refused", "other hook")),
            ("This Bash command contains multiple operations. The following part requires approval: x", ERROR, ("refused", "several parts need approval")),
            ("A variable in this command can't be checked before it runs", ERROR, ("refused", "cannot be checked")),
            ("Permission for this action was denied by the Claude Code auto mode classifier.", ERROR, ("refused", "classifier")),
            ("This command requires approval", ERROR, ("refused", "needs approval")),
            ("Exit code 2\nreport not written: unknown field text", ERROR, ("failed", "rejected input")),
            ("Exit code 2\nusage: x [-h]\nx: error: unrecognized arguments: -q", ERROR, ("failed", "bad option")),
            ("Exit code 127\nbash: foo: command not found", ERROR, ("failed", "missing command or module")),
            ("<tool_use_error>String to replace not found in file.", ERROR, ("failed", "edit mismatch")),
            ("Exit code 1\nthis text says: requires approval", ERROR, None),  # a command that ran was not refused
            ("Exit code 1\n3 problems", ERROR, None),
            ("<persisted-output>\nOutput too large (80KB)", OK, ("cut", "output cut")),
            ("FAIL exit 1 (log: /a.log)\n... 12 more lines in /a.log\n1 failed", OK, ("cut", "output cut")),
            ("a\n... more matches", OK, ("cut", "output cut")),
            ("a\n[full output: /b.log]\n", OK, ("cut", "output cut")),
            ("t.py:41: '... 12 more lines'\nb", OK, None),
            ("... 12 more lines of text\nb", OK, None),
            ("a.py: <persisted-output> is the mark\n", OK, None),
            ("the file says: No such file or directory", OK, None),
        ):
            with self.subTest(text):
                self.assertEqual(refusal_numbers.outcome_of(text, bad), want)


class StageTest(unittest.TestCase):
    """A stage with two fixer runs (one transcript), dev sessions without one, and sessions on a second provider."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stage = Path(tmp.name, "demo")
        (self.stage / "tmp").mkdir(parents=True)
        self.transcript = Path(tmp.name, "fix-one.jsonl")
        self.write(self.transcript, TRANSCRIPT)
        self.metrics = [
            {"ev": "fixer_run", "sid": "fix-one", "cost_usd": 4.0, "ask_ids": []},
            {"ev": "fixer_run", "cost_usd": 1.0, "ask_ids": []},
            {"ev": "session", "id": "a1", "agent": "dev", "model": "haiku", "sid": "gone", "cost_usd": 1.0},
            {"ev": "session", "id": "a2", "agent": "tester", "model": "haiku", "sid": "gone-too", "cost_usd": 1.0},
            {"ev": "session", "id": "a3", "agent": "dev", "model": "m", "provider": "vibe", "cost_usd": 0.1, "denied": ["bash: x"], "denial_count": 7},
            {"ev": "session", "id": "a4", "agent": "dev", "model": "haiku", "sid": "gone", "cost_usd": 1.0, "vibe_refused": [{"why": "a"}, {"why": "b"}]},
        ]
        self.write(self.stage / "tmp" / "denials.jsonl", [{"rule": "qrun", "agent": "dev"}, {"rule": "qrun", "agent": "dev"}, {"rule": "sed", "agent": "dev"}])

    @staticmethod
    def write(path, rows):
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")

    def found(self):
        self.write(self.stage / "metrics.jsonl", self.metrics)
        return run_numbers.numbers("demo", run_numbers.load(str(self.stage)), {"fix-one": str(self.transcript)}.get)

    def test_a_transcript_gives_counts_cost_and_kinds(self):
        fixer = self.found()["calls_without_result"]["roles"]["fixer"]
        self.assertEqual(
            {k: fixer[k] for k in ("sessions", "transcripts", "refused", "failed", "cut")},
            {"sessions": 2, "transcripts": 1, "refused": 2, "failed": 1, "cut": 1},
        )
        # of 1000 output tokens: half of answer 1 (two calls), answers 3, 4 and 5
        self.assertEqual((fixer["share"], fixer["usd"]), (0.75, 3.0))
        self.assertEqual(fixer["top"], {"cd before git": 2, "missing path": 1, "output cut": 1})

    def test_without_a_transcript_the_guard_log_counts_and_the_rest_is_not_recorded(self):
        roles = self.found()["calls_without_result"]["roles"]
        self.assertEqual((roles["dev"]["refused"], roles["dev"]["failed"], roles["dev"]["usd"]), (3, None, None))
        self.assertEqual(roles["dev"]["top"], {"qrun": 2, "sed": 1})
        self.assertEqual((roles["tester"]["refused"], roles["tester"]["from"]), (None, ""))

    def test_the_second_provider_has_one_line(self):
        self.assertEqual(self.found()["calls_without_result"]["other_provider"], {"sessions": 1, "refused": 7, "refused_in_failed_runs": 2})
        self.metrics = self.metrics[:1]
        self.assertIsNone(self.found()["calls_without_result"]["other_provider"])

    def test_the_table_prints_a_line_for_each_role(self):
        out = run_numbers.render([self.found()]).split("Refused, failed and cut calls")[1]
        for line in (
            r"fixer +2 sessions \(1 with a transcript\): 2 refused, 1 failed, 1 cut, ~\$3\.00 \(75%\)",
            r"fixer: most +cd before git 2; missing path 1; output cut 1",
            r"dev +2 sessions \(from the guard log\): 3 refused, not recorded failed, not recorded cut, cost not recorded",
            r"tester +1 session, not recorded",
            r"second provider +1 session: 7 refused, 2 more in runs that claude did again",
        ):
            with self.subTest(line):
                self.assertRegex(out, line)

    def test_the_row_of_a_fixer_run_names_its_session(self):
        self.assertEqual(fixer_metrics.ran_on("fixer", {"sid": "fix-one"})["sid"], "fix-one")
        self.assertNotIn("sid", fixer_metrics.ran_on("fixer", None))

    def test_a_transcript_without_token_counts_has_no_cost(self):
        self.write(self.transcript, [results(1, (ERROR, "This command requires approval"))])
        fixer = self.found()["calls_without_result"]["roles"]["fixer"]
        self.assertEqual((fixer["refused"], fixer["usd"], fixer["share"]), (1, None, None))


if __name__ == "__main__":
    unittest.main()
