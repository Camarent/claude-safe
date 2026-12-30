"""A script step whose own program breaks is a pipeline fault: BLOCKED for the lead, no automatic retry that resets the dev, no dev run.
Every tool file with a __main__ block loads under `python3 -I` by path, the way the driver starts it."""

import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOLS))
from pipeline import cli_orch_verdicts, verdicts
from pipeline.configuration import BLOCKED, DONE, FAIL, SCRIPT, TEST_RUN_WHY
from pipeline.configuration.step_texts import SCRIPT_CRASH_REASON, TASK_GATES_WHY
from pipeline.steps_history import history
from pipeline.util import read_jsonl
from tests.support.task_gates import TASK, _SeqBase, dev, done, ev

LOAD_LIMIT_S = 60  # seconds one tool file may take to load
LOAD_CODE = "import runpy, sys; runpy.run_path(sys.argv[1], run_name='loaded')"  # runs the module body, not its __main__ block
CRASH = 'Traceback (most recent call last):\n  File "x.py", line 43, in <module>\nImportError: attempted relative import with no known parent package\n'


class CrashVerdict(unittest.TestCase):
    def test_script_that_ends_in_an_interpreter_error_is_blocked(self):
        for name, text in (
            ("traceback", CRASH),
            ("traceback after output", "running\n" + CRASH),
            ("no such file", "/usr/bin/python3: can't open file '/t/x.py': [Errno 2] No such file or directory".replace("/usr/bin/", "")),
            ("syntax error has no header", '  File "x.py", line 3\n    if\nSyntaxError: invalid syntax\n'),
        ):
            with self.subTest(name):
                verdict, reason = verdicts.verdict(SCRIPT, text)
                self.assertEqual(verdict, BLOCKED)
                self.assertTrue(reason.startswith(SCRIPT_CRASH_REASON), reason)

    def test_a_verdict_line_wins_over_a_traceback_in_the_output(self):
        self.assertEqual(verdicts.verdict(SCRIPT, "VERDICT: FAIL\nred test\n" + CRASH)[0], FAIL)

    def test_an_agent_report_that_quotes_a_traceback_is_no_script_crash(self):
        self.assertNotIn(SCRIPT_CRASH_REASON, verdicts.verdict("reviewer", CRASH)[1])


class CrashRouting(_SeqBase):
    def test_a_crashed_step_after_the_dev_asks_the_lead_and_starts_no_dev(self):
        out = Path(self.d, "crash.md")
        out.write_text(CRASH, encoding="utf-8")
        verdict, reason = verdicts.verdict(SCRIPT, CRASH)
        for why in (TEST_RUN_WHY, TASK_GATES_WHY, "report preflight: x", "scope list: x", "review check: x"):
            with self.subTest(why=why):
                evs = [
                    dev("a1"),
                    done("a1"),
                    ev("dispatch", id="a2", agent="script", role="script", model=None, why=why),
                    ev("report", id="a2", role="script", verdict=verdict, reason=reason, file=str(out)),
                ]
                step = self.nxt(evs)
                self.assertEqual(step["action"], "ask_main")
                self.assertIn("ImportError", step["message"])
                self.assertIn("--from review", step["message"])

    def test_the_automatic_re_run_of_an_unclear_script_keeps_the_dev_result(self):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "orch.jsonl")
            dispatch = {"ev": "dispatch", "id": "a2", "task": TASK["id"], "role": "script", "agent": "script", "why": TEST_RUN_WHY, "model": None}
            verdict, reason = verdicts.verdict(SCRIPT, "some output with no verdict")
            self.assertEqual(verdict, FAIL)
            self.assertTrue(cli_orch_verdicts.auto_retry(log, [], dispatch, reason))
            (retry,) = read_jsonl(log)
            evs = [dev("a1"), done("a1"), dispatch, ev("report", id="a2", role="script", verdict=verdict, reason=reason, file="x"), retry]
            kept = history(evs, TASK["id"])
            self.assertEqual([(e["id"], e.get("verdict")) for e in kept if e["ev"] == "report"], [("a1", DONE)])

    def test_a_crash_gets_no_automatic_re_run(self):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "orch.jsonl")
            dispatch = types.MappingProxyType({"id": "a2", "task": TASK["id"], "role": "script"})
            self.assertFalse(cli_orch_verdicts.auto_retry(log, [], dispatch, verdicts.verdict(SCRIPT, CRASH)[1]))
            self.assertFalse(os.path.exists(log))


def script_files() -> list[Path]:
    """-> every tool file with a __main__ block, tests left out."""
    files = (p for p in sorted(TOOLS.rglob("*.py")) if "tests" not in p.relative_to(TOOLS).parts)
    return [p for p in files if re.search(r"^if __name__ == .__main__.:", p.read_text(encoding="utf-8"), re.M)]


def load_error(path: Path) -> str:
    """-> the last output line when PATH does not load under `python3 -I`, else ""."""
    r = subprocess.run([sys.executable, "-I", "-c", LOAD_CODE, str(path)], capture_output=True, text=True, check=False, timeout=LOAD_LIMIT_S)
    return r.stderr.strip().splitlines()[-1] if r.returncode else ""


class ScriptsLoadByPath(unittest.TestCase):
    def test_every_file_with_a_main_block_loads_under_isolated_python(self):
        files = script_files()
        self.assertGreater(len(files), 0)
        with ThreadPoolExecutor(max_workers=4) as pool:
            errors = dict(zip(files, pool.map(load_error, files), strict=True))
        self.assertEqual({str(p.relative_to(TOOLS)): e for p, e in errors.items() if e}, {})


if __name__ == "__main__":
    unittest.main()
