"""plan_test_autofix: a Test line whose runner is missing at HEAD, or a bare `bash -c`, is rewritten; the rest is not."""

import json
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_test_autofix

HINT_CFG = {"gates": [{"name": "test", "cmd": "uv run pytest"}]}
# the runner path of stage addon-relay-fixes: a `.venv` interpreter that HEAD does not track (exit 127 at run time)
VENV_CMD = "cs-qrun -- .venv/bin/python -m pytest -q tests/test_relay.py"
VENV_LINE = f"Test: {VENV_CMD}"
# the bare `bash -c` line of stage later-clear-4 (GAPS: task-2 `Test:`), before the launcher prefix
BASH_CMD = "bash -c 'test -s docs/modules/pipeline.md'"
BASH_LINE = f"Test: {BASH_CMD}"


def MISSING(_path):
    """-> False: the runner path is absent at HEAD, for every case below."""
    return False


def PRESENT(_path):
    """-> True: the runner path is tracked at HEAD."""
    return True


class FixedTestLine(unittest.TestCase):
    def test_venv_runner_missing_at_head_becomes_hint(self):
        line, reason = plan_test_autofix.fixed_test_line(VENV_LINE, HINT_CFG, MISSING)
        self.assertEqual(line, "Test: cs-qrun -- uv run pytest -q tests/test_relay.py")
        self.assertIn(".venv/bin/python", reason)

    def test_venv_runner_tracked_at_head_is_unchanged(self):
        self.assertEqual(plan_test_autofix.fixed_test_line(VENV_LINE, HINT_CFG, PRESENT), (VENV_LINE, ""))

    def test_venv_runner_without_hint_is_unchanged(self):
        self.assertEqual(plan_test_autofix.fixed_test_line(VENV_LINE, {}, MISSING), (VENV_LINE, ""))

    def test_bare_bash_c_gets_launcher(self):
        line, reason = plan_test_autofix.fixed_test_line(BASH_LINE, HINT_CFG, MISSING)
        self.assertEqual(line, "Test: cs-qrun -- bash -c 'test -s docs/modules/pipeline.md'")
        self.assertNotEqual(reason, "")

    def test_bare_bash_c_fix_is_idempotent(self):
        once, _ = plan_test_autofix.fixed_test_line(BASH_LINE, HINT_CFG, MISSING)
        self.assertEqual(plan_test_autofix.fixed_test_line(once, HINT_CFG, MISSING), (once, ""))

    def test_decoy_python_runner_unchanged(self):
        line = "Test: python3 -I x py"
        self.assertEqual(plan_test_autofix.fixed_test_line(line, HINT_CFG, MISSING), (line, ""))

    def test_decoy_launched_bash_c_unchanged(self):
        line = "Test: cs-qrun -- bash -c 'test -s docs/modules/pipeline.md'"
        self.assertEqual(plan_test_autofix.fixed_test_line(line, HINT_CFG, MISSING), (line, ""))


class AutofixStage(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.repo = td.name  # not a git repo: no path is tracked at HEAD
        self.d = os.path.join(self.repo, ".work", "s")
        os.makedirs(self.d)
        with open(os.path.join(self.repo, "pipeline.local.json"), "w", encoding="utf-8") as f:
            json.dump(HINT_CFG, f)
        self.write_task("task-1", [VENV_CMD])
        self.write_task("task-2", ["cs-qrun -- python3 -I x py", BASH_CMD])

    def write_task(self, tid, values):
        with open(os.path.join(self.d, tid + ".md"), "w", encoding="utf-8") as f:
            f.write(f"# {tid}\nPredicted paths: a.py\n" + "".join(f"Test: {v}\n" for v in values))

    def test_fixes_stage_lines_and_leaves_decoys(self):
        calls = []

        def recorder(tid, values):
            calls.append((tid, values))

        fixed = plan_test_autofix.autofix_stage(self.d, self.repo, recorder)
        self.assertEqual(fixed, ["task-1", "task-2"])
        self.assertEqual(
            calls,
            [
                ("task-1", ["cs-qrun -- uv run pytest -q tests/test_relay.py"]),
                ("task-2", ["cs-qrun -- python3 -I x py", "cs-qrun -- bash -c 'test -s docs/modules/pipeline.md'"]),
            ],
        )

    def test_second_run_changes_nothing(self):
        def writer(tid, values):
            path = os.path.join(self.d, tid + ".md")
            with open(path, encoding="utf-8") as f:
                text = f.read()
            it = iter(values)
            text = re.sub(r"(?m)^Test: .*$", lambda _m: f"Test: {next(it)}", text)
            with open(path, "w", encoding="utf-8") as f:
                f.write(text)

        plan_test_autofix.autofix_stage(self.d, self.repo, writer)
        calls = []
        self.assertEqual(plan_test_autofix.autofix_stage(self.d, self.repo, lambda t, _v: calls.append(t)), [])
        self.assertEqual(calls, [])


if __name__ == "__main__":
    unittest.main()
