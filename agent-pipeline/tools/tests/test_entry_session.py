"""entry_session on: the tasks of one entry run in one dev session, and the usage of each run counts that run alone."""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, driver, entry_session, session_resume
from pipeline import session as session_mod
from pipeline.ctx import Ctx
from pipeline.metrics import session_line
from pipeline.run import Run
from pipeline.util import read_jsonl

L7 = "- L7 2026-12-30 [bug] a cut run loses its rows | done: a cut run keeps every row | from: demo"
L8 = "- L8 2026-12-30 [bug] the total is wrong | done: the total counts each row | from: demo"


def message(n, context=1000):
    return {
        "type": "assistant",
        "timestamp": f"2026-12-30T00:00:{n:02d}Z",
        "message": {
            "id": f"m{n}",
            "usage": {"input_tokens": context, "output_tokens": 10},
            "content": [{"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}],
        },
    }


class EntrySessionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        env = mock.patch.dict(os.environ, {"HOME": self.root})
        env.start()
        self.addCleanup(env.stop)
        folder = Path(self.root, ".work", "f")
        (folder / "feedback").mkdir(parents=True)
        (folder / "feedback" / "entries.md").write_text(f"{L7}\n{L8}\n", encoding="utf-8")
        for n, entry in enumerate(("L7", "L7", "L7", "L8"), 1):
            (folder / f"task-{n}.md").write_text(f"# task-{n}: {entry}: x\n\nTest: x\nDone: y\n", encoding="utf-8")
        self.setting()
        self.transcripts = Path(self.root, ".claude", "projects", "p")
        self.transcripts.mkdir(parents=True)
        self.args = []
        self.lost = False
        self.context = 1000
        self.c = Ctx(Run(stage="f", dir=self.root, session=self.session))

    def setting(self, **values):
        Path(self.root, "pipeline.json").write_text(json.dumps({"entry_session": True, "worktrees": False, **values}), encoding="utf-8")

    def session(self, args, cwd, **options):
        """A stub claude: a fresh run gets a new session id, a resumed one writes on in its transcript."""
        self.args.append(args)
        old = session_resume.resumed_session(args)
        if old and self.lost:
            return {**claude.usage({}), "error": True, "result": f"claude rc 1: No conversation found with session ID: {old}"}
        sid = old or f"sid{len(self.args)}"
        with open(self.transcripts / f"{sid}.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(message(len(self.args), self.context)) + "\n")
        return {**claude.usage({}), "sid": sid}

    def dev(self, n, model="haiku", verdict="DONE"):
        task = f"task-{n}"
        d = {"id": f"d{len(self.args)}", "agent": "dev", "model": model, "prompt": "brief"}
        report = os.path.join(self.root, "report.md")
        args = claude.claude_args("dev", model, None, f"brief of {task}", run_dir=self.root)
        with mock.patch.object(driver, "dispatch_task", return_value=task):
            used = driver._dev_session(self.c, d, report, args)
        session_line(self.c, d["id"], "dev", model, used, verdict, task)
        return session_resume.resumed_session(self.args[-1])

    def test_three_tasks_of_one_entry_make_one_transcript(self):
        self.assertEqual([self.dev(1), self.dev(2), self.dev(3)], ["", "sid1", "sid1"])
        self.assertEqual([p.name for p in self.transcripts.iterdir()], ["sid1.jsonl"])
        self.assertTrue(self.args[1][-1].endswith("brief of task-2"))
        self.assertIn("read a file again before you edit it", self.args[1][-1])
        rows = read_jsonl(self.c.metrics)
        self.assertEqual([r.get("resumed", False) for r in rows], [False, True, True])

    def test_a_rework_goes_on_and_another_entry_does_not(self):
        self.assertEqual([self.dev(1), self.dev(1), self.dev(4)], ["", "sid1", ""])

    def test_another_model_a_failed_session_or_a_full_context_is_a_fresh_start(self):
        self.dev(1)
        self.assertEqual(self.dev(2, model="sonnet"), "")
        self.assertEqual(self.dev(2, model="sonnet", verdict="BLOCKED"), "sid2")
        self.assertEqual(self.dev(2, model="sonnet"), "")
        self.context = 90000
        self.dev(4)
        self.assertEqual(self.dev(4), "")

    def test_a_session_claude_cannot_find_is_a_fresh_start(self):
        self.dev(1)
        self.lost = True
        self.assertEqual(self.dev(2), "")
        self.assertEqual(len(self.args), 3)

    def test_two_devs_never_share_a_running_session(self):
        self.dev(1)
        with entry_session._claimed("sid1"):
            self.assertEqual(self.dev(2), "")
        self.assertEqual(entry_session._BUSY, set())

    def test_it_is_off_by_default(self):
        Path(self.root, "pipeline.json").write_text("{}", encoding="utf-8")
        self.assertEqual([self.dev(1), self.dev(2)], ["", ""])

    def test_a_resumed_run_counts_its_own_calls_only(self):
        path = self.transcripts / "sid1.jsonl"
        path.write_text("".join(json.dumps(message(n)) + "\n" for n in (1, 2)), encoding="utf-8")

        def run(args, cwd, timeout, **options):
            with path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(message(3)) + "\n")
            return {"session_id": "sid1", "num_turns": 1, "duration_ms": 1000, "duration_api_ms": 9000}

        args = session_resume.resume_args(claude.claude_args("dev", "haiku", None, "brief", run_dir=self.root), "sid1", "")
        with mock.patch.object(claude, "run_claude", side_effect=run):
            used = session_mod.session(args, self.root, timeout=1)
        self.assertEqual((used["tools"], used["turns"], used["input"], used["seconds"]), ({"Bash": 1}, 1, 1000, 1.0))


if __name__ == "__main__":
    unittest.main()
