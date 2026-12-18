"""pipeline.preflight gate-env smoke: a gate module that does not import in the gate env blocks the stage before any dispatch; with fakes only."""

import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_wave, preflight
from pipeline.configuration import GATE_SMOKE_ARGV, GATE_SMOKE_MODULES

NO_TMP_ENV = {"QRUN_TMP_BASE": "/tmp"}


def roomy_free(_path):
    """Fake free-space probe: every volume has room, so only the gate-env smoke decides the outcome."""
    return 10**12


def smoke_runner(missing=()):
    """Fake gate-env runner: an import of a module in missing exits 1, every other call exits 0; calls are recorded."""
    calls = []

    def runner(argv):
        calls.append(tuple(argv))
        module = argv[-1].removeprefix("import ")
        return (1 if module in missing else 0), ""

    return runner, calls


class GateEnvSmokeTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.stage = os.path.join(self._tmp.name, "stage")
        os.makedirs(self.stage)
        self.repo = os.path.join(self._tmp.name, "repo")

    def probe(self, smoke, missing=()):
        runner, calls = smoke_runner(missing)
        problems = preflight.run(
            self.repo,
            self.stage,
            runner=runner,
            which=lambda name: f"/usr/bin/{name}",
            env=NO_TMP_ENV,
            smoke=smoke,
            free_bytes=roomy_free,
        )
        return problems, calls

    def test_missing_gate_module_is_one_blocked_problem_naming_it(self):
        problems, _ = self.probe(("pytest",), missing=("pytest",))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn("pytest", problems[0][0])
        self.assertIn("gate module not importable", problems[0][0])

    def test_missing_gate_module_writes_blocked_file_before_dispatch(self):
        self.probe(("pytest",), missing=("pytest",))
        with open(os.path.join(self.stage, "BLOCKED.md"), encoding="utf-8") as fh:
            self.assertIn("gate module not importable: pytest", fh.read())

    def test_runnable_gate_env_passes(self):
        problems, _ = self.probe(("pytest",))
        self.assertEqual(problems, [])
        self.assertFalse(os.path.exists(os.path.join(self.stage, "BLOCKED.md")))

    def test_smoke_runs_the_named_command_for_each_module(self):
        _, calls = self.probe(("pytest", "mypy"))
        expected = [tuple(part.format(repo=self.repo, module=m) for part in GATE_SMOKE_ARGV) for m in ("pytest", "mypy")]
        self.assertEqual(calls, expected)

    def test_no_smoke_modules_runs_no_command(self):
        _, calls = self.probe(())
        self.assertEqual(calls, [])

    def test_repo_without_project_file_is_not_smoked(self):
        os.makedirs(self.repo)
        with (
            mock.patch.object(cli_wave, "repo_path", return_value=self.repo),
            mock.patch.object(cli_wave.env_preflight, "run", autospec=True, return_value=[]) as run,
        ):
            cli_wave._env_preflight(SimpleNamespace(dir=self.repo), SimpleNamespace(w=self.stage))
        self.assertEqual(run.call_args.kwargs["smoke"], ())

    def test_repo_with_project_file_is_smoked(self):
        os.makedirs(self.repo)
        open(os.path.join(self.repo, "pyproject.toml"), "w", encoding="utf-8").close()
        with (
            mock.patch.object(cli_wave, "repo_path", return_value=self.repo),
            mock.patch.object(cli_wave.env_preflight, "run", autospec=True, return_value=[]) as run,
        ):
            cli_wave._env_preflight(SimpleNamespace(dir=self.repo), SimpleNamespace(w=self.stage))
        self.assertEqual(run.call_args.kwargs["smoke"], GATE_SMOKE_MODULES)

    def test_smoke_fix_text_says_a_repo_without_project_file_needs_none(self):
        _, problem_fix = preflight._smoke_problem("pytest", self.repo, smoke_runner(("pytest",))[0])
        self.assertIn("a repo without pyproject.toml needs no gate env", problem_fix)


if __name__ == "__main__":
    unittest.main()
