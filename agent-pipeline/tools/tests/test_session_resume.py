"""A claude run that goes on in an earlier session counts its own calls alone."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, session, session_resume


def message(n):
    usage = {"input_tokens": 1000, "output_tokens": 10}
    content = [{"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]
    return json.dumps({"type": "assistant", "timestamp": f"2026-12-30T00:00:{n:02d}Z", "message": {"id": f"m{n}", "usage": usage, "content": content}}) + "\n"


class SessionResumeTest(unittest.TestCase):
    def test_a_resumed_run_counts_its_own_calls_only(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name, ".claude", "projects", "p", "sid1.jsonl")
        path.parent.mkdir(parents=True)
        path.write_text(message(1) + message(2), encoding="utf-8")

        def run(args, cwd, timeout, **options):
            with path.open("a", encoding="utf-8") as f:
                f.write(message(3))
            return {"session_id": "sid1", "num_turns": 1, "duration_ms": 1000, "duration_api_ms": 9000}

        args = session_resume.resume_args(claude.claude_args("dev", "haiku", None, "brief", run_dir=tmp.name), "sid1", "go on: ")
        self.assertEqual((session_resume.resumed_session(args), args[-1]), ("sid1", "go on: brief"))
        with mock.patch.dict(os.environ, {"HOME": tmp.name}), mock.patch.object(claude, "run_claude", side_effect=run):
            used = session.session(args, tmp.name, timeout=1)
        self.assertEqual((used["tools"], used["turns"], used["input"], used["seconds"]), ({"Bash": 1}, 1, 1000, 1.0))


if __name__ == "__main__":
    unittest.main()
