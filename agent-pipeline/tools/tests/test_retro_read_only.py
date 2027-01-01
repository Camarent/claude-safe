import contextlib
import io
import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import READ_ONLY_FLAG
from retro import retro_numbers as rn
from tests.support.tmpdirs import tracked_mkdtemp


def _turn(ts):
    u = {"input_tokens": 5, "cache_creation_input_tokens": 1_000_000, "cache_read_input_tokens": 0, "output_tokens": 10}
    return {"type": "assistant", "timestamp": ts, "message": {"id": "m1", "model": "claude-sonnet-5-5", "usage": u}}


def _lead_bash(cmd):
    return {"type": "assistant", "entrypoint": "cli", "message": {"id": "b", "content": [{"type": "tool_use", "name": "Bash", "input": {"command": cmd}}]}}


def _write_jsonl(path, recs):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(json.dumps(r) for r in recs) + "\n")


class ReadOnlyTest(unittest.TestCase):
    def setUp(self):
        d = tracked_mkdtemp()
        self.metrics = os.path.join(d, "metrics.jsonl")
        self.orch = os.path.join(d, "phases", "p1", "orch.jsonl")
        self.projects = os.path.join(d, "projects")
        _write_jsonl(self.orch, [{"ev": "start", "t": 1793872800.0}, {"ev": "start", "t": 1793880000.0}])  # 2026-11-05 10:00 and 12:00 UTC
        _write_jsonl(
            os.path.join(self.projects, "sid1.jsonl"), [_lead_bash("python3 -I wave.py run --stage s"), _turn("2026-11-05T11:00:00Z")]
        )  # an interactive lead, one turn inside the window
        _write_jsonl(self.metrics, [{"ev": "session", "stage": "s1"}])

    def run_main(self, *flags):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rn.main([*flags, "--orch", self.orch, "--metrics", self.metrics, self.projects])
        return buf.getvalue()

    def test_read_only_leaves_metrics_bytes_unchanged_and_plain_run_appends(self):
        with open(self.metrics, "rb") as f:
            before = f.read()
        out = self.run_main(READ_ONLY_FLAG)
        with open(self.metrics, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertIn("LEAD-COST total", out)
        self.run_main()
        with open(self.metrics, "rb") as f:
            self.assertGreater(len(f.read()), len(before))


if __name__ == "__main__":
    unittest.main()
