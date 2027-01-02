"""provider_vibe: a vibe session whose report file has no VERDICT line is re-run once on vibe with the no-verdict note; a second miss falls back; a session with a VERDICT is not re-run."""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude
from pipeline import provider_vibe as pv
from pipeline.configuration import ENV_REPORT_FILE, ENV_SCRATCH_DIR, MISTRAL_LARGE, VIBE_NO_VERDICT_NOTE
from tests.support.tmpdirs import tracked_mkdtemp
from tests.support.vibe_home import without_sign_in

ROUTE = {"model": MISTRAL_LARGE, "reasoning": "medium", "max_turns": 40, "time_limit": 900}
AGENT_TOOLS = ("Read", "Edit", "Bash", "Task")
NO_VERDICT = "notes, no verdict line\n"
VERDICT = "VERDICT: DONE\n"

# fake vibe: call N writes SEQ[min(N, last)] to the report file at the report env path and appends its prompt to LOG
FAKE_VIBE = """
import json, os, sys
args = sys.argv[1:]
outdir = args[args.index("--output-dir") + 1]
with open(args[args.index("--prompt-file") + 1], encoding="utf-8") as f:
    prompt = f.read()
counter = {counter!r}
n = int(open(counter).read()) if os.path.exists(counter) else 0
with open(counter, "w", encoding="utf-8") as f:
    f.write(str(n + 1))
with open({log!r}, "a", encoding="utf-8") as f:
    f.write(json.dumps({{"prompt": prompt}}) + "\\n")
seq = {seq!r}
text = seq[min(n, len(seq) - 1)]
export = {{"usage": {{"input_tokens": 1000, "cached_tokens": 200, "output_tokens": 100}}, "steps": 1, "result": "done", "tool_calls": []}}
with open(os.path.join(outdir, "export.json"), "w", encoding="utf-8") as f:
    json.dump(export, f)
target = os.environ[{report_env!r}]
os.makedirs(os.path.dirname(target), exist_ok=True)
with open(target, "w", encoding="utf-8") as f:
    f.write(text)
"""


class NoVerdictRetryTests(unittest.TestCase):
    def setUp(self):
        without_sign_in(self)
        self.tmp = tracked_mkdtemp(prefix="pv-nv-test-")
        self.log = os.path.join(self.tmp, "calls.jsonl")
        self.counter = os.path.join(self.tmp, "counter.txt")
        self.report = os.path.join(self.tmp, "reports", "report-a1.md")
        self.scratch = os.path.join(self.tmp, "scratch")
        self.cwd = os.path.join(self.tmp, "worktree")
        os.makedirs(self.cwd)
        self.sleeps = []

    def run_seq(self, seq):
        fake = os.path.join(self.tmp, "fake_vibe.py")
        Path(fake).write_text(FAKE_VIBE.format(counter=self.counter, log=self.log, seq=seq, report_env=ENV_REPORT_FILE), encoding="utf-8")
        env = {ENV_REPORT_FILE: self.report, ENV_SCRATCH_DIR: self.scratch}
        return pv.run(ROUTE, "task prompt", self.cwd, 30, env, AGENT_TOOLS, shape=claude.usage, vibe_cmd=(sys.executable, "-I", fake), sleep=self.sleeps.append)

    def prompts(self):
        with open(self.log, encoding="utf-8") as f:
            return [json.loads(line)["prompt"] for line in f if line.strip()]

    def test_a_session_with_no_verdict_is_rerun_once_with_the_note_and_then_kept(self):
        res = self.run_seq([NO_VERDICT, VERDICT])
        self.assertFalse(res["clean_failure"], res)
        prompts = self.prompts()
        self.assertEqual(len(prompts), 2, prompts)
        self.assertEqual(prompts[0], "task prompt")
        self.assertTrue(prompts[1].startswith("task prompt"), prompts[1])
        self.assertIn(VIBE_NO_VERDICT_NOTE, prompts[1])

    def test_a_session_with_a_verdict_is_not_rerun(self):
        res = self.run_seq([VERDICT])
        self.assertFalse(res["clean_failure"], res)
        self.assertEqual(len(self.prompts()), 1)

    def test_a_second_miss_falls_back_to_a_clean_failure_after_one_rerun(self):
        res = self.run_seq([NO_VERDICT, NO_VERDICT, VERDICT])
        self.assertTrue(res["clean_failure"], res)
        self.assertIn("no VERDICT line", res["error"])
        self.assertEqual(len(self.prompts()), 2)


if __name__ == "__main__":
    unittest.main()
