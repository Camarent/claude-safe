"""The gates: `cov` is the one test gate (pipeline.json has no separate `test`), and ptest --cov exits non-zero on a failing test."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ptest
from pipeline import pr_checks
from pipeline.configuration.literals import TOOL_ENV_PREFIX
from tests.support.gitrepo import git

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
RED = "import unittest\nclass T(unittest.TestCase):\n    def test_a(self):\n        self.fail('boom')\n"


class GateCovExitTest(unittest.TestCase):
    def setUp(self):
        logs = tempfile.TemporaryDirectory()  # failing-file logs go to a temp dir, never into the checkout
        self.addCleanup(logs.cleanup)
        patcher = mock.patch.dict(os.environ, {ptest.ENV_LOG_DIR: logs.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        guard = mock.patch.object(ptest, "home_guard_paths", return_value=[])  # never hash the live ~/.claude: a session write would fail the run
        guard.start()
        self.addCleanup(guard.stop)

    def test_pipeline_gates_have_no_test_gate(self):
        with open(os.path.join(ROOT, "pipeline.json"), encoding="utf-8") as f:
            config = json.load(f)
        names = [g["name"] for g in config["gates"]]
        final_names = [g["name"] for g in config["gates_final"]]
        self.assertNotIn("test", names)
        self.assertNotIn("cov", names)
        for name in ("check", "dead", "sec", "ccn"):
            self.assertIn(name, names)
        self.assertEqual(final_names, ["cov", "links", "itest"])

    def test_cov_exits_non_zero_on_failing_test(self):
        with tempfile.TemporaryDirectory() as d:
            with open(os.path.join(d, "test_r.py"), "w", encoding="utf-8") as f:
                f.write(RED)
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = ptest.main(["--cov", "--dir", d, "--jobs", "2"])
        self.assertEqual(rc, 1)
        self.assertIn("FAIL test_r.py", buf.getvalue())


PR_CFG = {"gates": [{"name": "check", "cmd": "scripts/dev.sh check"}, {"name": "cov", "cmd": "scripts/dev.sh cov"}]}


class _EnvRunner:
    """Records the env keyword each gate command gets (None = the host env); every command is green."""

    def __init__(self):
        self.envs = {}

    def __call__(self, args, cwd, timeout, env=None):
        self.envs[args[-1]] = env
        return SimpleNamespace(returncode=0, stdout="", stderr="")


class CovGatePathTest(unittest.TestCase):
    def setUp(self):
        self.ws = tempfile.TemporaryDirectory()  # the workspace: its pipeline.json is what tool_setting reads from the cwd
        self.addCleanup(self.ws.cleanup)
        git(self.ws.name, "init", "-q")  # pr-ready reads the repo's git state (untracked files) around the gates
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        os.environ.pop(TOOL_ENV_PREFIX + "CI_PATH", None)
        cwd = mock.patch("os.getcwd", return_value=self.ws.name)
        cwd.start()
        self.addCleanup(cwd.stop)
        which = mock.patch("shutil.which", return_value=None)  # the host's uv dir would change the expected PATH
        which.start()
        self.addCleanup(which.stop)

    def _run_gates(self):
        runner = _EnvRunner()
        pr_checks.gates_gate(self.ws.name, PR_CFG, "stage/x", runner=runner)
        return runner.envs

    def test_cov_gate_gets_the_ci_like_path_and_the_rest_of_the_env(self):
        envs = self._run_gates()
        self.assertEqual(envs["scripts/dev.sh cov"]["PATH"], os.pathsep.join([os.path.join(self.ws.name, ".uv", "venv", "bin"), "/usr/bin:/bin"]))
        self.assertEqual(envs["scripts/dev.sh cov"]["HOME"], os.environ["HOME"])

    def test_other_gates_keep_the_host_env(self):
        envs = self._run_gates()
        env = envs["scripts/dev.sh check"]  # the host env plus the gate run's own TMPDIR
        self.assertEqual({k: v for k, v in env.items() if k != "TMPDIR"}, {k: v for k, v in os.environ.items() if k != "TMPDIR"})

    def test_pipeline_json_overrides_the_ci_like_path(self):
        with open(os.path.join(self.ws.name, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump({"tool_settings": {"ci_path": "/opt/ci/bin"}}, f)
        self.assertEqual(self._run_gates()["scripts/dev.sh cov"]["PATH"], os.pathsep.join([os.path.join(self.ws.name, ".uv", "venv", "bin"), "/opt/ci/bin"]))


if __name__ == "__main__":
    unittest.main()
