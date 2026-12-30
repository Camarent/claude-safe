"""A git repo with a fake test runner, for the tests of the gate steps on projects in any language, and the output of real tools for one failed test."""

import json
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import testrun
from pipeline import gate_slots, review_checks
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

GO_RED = "--- FAIL: {test} (0.00s)\n    a_test.go:9: boom\nFAIL\nFAIL\texample.com/m/{pkg}\t0.002s\nFAIL\n"
GO_MOD = {"go.mod": "module example.com/m\n\ngo 1.27\n"}
GO_NONE = "ok  \texample.com/m/a\t0.001s [no tests to run]\n"
CARGO_RED = "failures:\n    {test}\n\ntest result: FAILED. 0 passed; 1 failed; 0 ignored; 0 measured; 0 filtered out\n\nerror: test failed, to rerun pass `--test {target}`\nerror: 1 target failed:\n    `--test {target}`\n"
JEST_RED = "FAIL web/a.test.ts\n  ● {test}\n\n    boom\n\n"
SLOTS = gate_slots.Slots(1, None)


class Repo(unittest.TestCase):
    """A git repo; `commands` holds the commands the fake runner got, `answers` its (part of the command, exit, output) rows."""

    def setUp(self):
        self.d = tracked_mkdtemp()
        git(self.d, "init", "-q", "-b", "master")
        self.commands: list[str] = []
        self.answers: list[tuple[str, int, str]] = []

    def write(self, files):
        for path, text in files.items():
            full = os.path.join(self.d, path)
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "w", encoding="utf-8") as f:
                f.write(text)

    def commit(self, files):
        self.write(files)
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "--allow-empty", "-m", "x")
        return git(self.d, "rev-parse", "HEAD")

    def answer(self, cmd):
        self.commands.append(cmd)
        return next(((code, out) for part, code, out in self.answers if part in cmd), (0, "ok\n"))

    def changed(self, line, files, setting=None):
        """-> (red verdict or None, notes) of the changed-test run for the Test LINE after FILES changed."""
        self.write({"pipeline.json": json.dumps({"affected_test_cmd": setting} if setting else {})})
        base = self.commit({**GO_MOD, "Cargo.toml": '[package]\nname = "demo"\n', "README.md": "x\n"})
        self.commit(files)

        def runner(argv, **_kw):
            code, out = self.answer(" ".join(argv))
            return SimpleNamespace(returncode=code, stdout=out, stderr="")

        with mock.patch.object(testrun, "job_base", return_value=base):
            return testrun._changed_tests(self.d, self.d, "s", [line], runner, SLOTS)

    def check(self, cmd, files, base_files=None):
        base = self.commit({**GO_MOD, "Cargo.toml": '[package]\nname = "demo"\n', **(base_files or {})})
        self.commit(files)
        self.job = True

        def runner(line, cwd):
            place = "job:" if os.path.samefile(cwd, self.d) else "base:"
            return self.answer(f"{place} {line}")

        return review_checks.check_tests(self.d, base, cmd, ".", runner=runner)
