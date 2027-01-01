"""The cov pr-ready gate runs with a CI-like PATH: the project venv bin, then the system dirs of tool setting CI_PATH, and nothing else."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import final_check
from pipeline import pr_checks
from pipeline.configuration import TOOL_ENV_PREFIX, project
from pipeline.configuration.literals import ci_gate_path
from pipeline.configuration.pr_gates import COV_GATE_NAME, PROJECT_VENV_BIN


class CiPathEnvTest(unittest.TestCase):
    def setUp(self):
        repo = tempfile.TemporaryDirectory()  # the repo the gate runs in; only its path is used
        self.addCleanup(repo.cleanup)
        self.repo = repo.name
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        os.environ.pop(TOOL_ENV_PREFIX + "CI_PATH", None)  # a CS_CI_PATH from the host would change the default
        cwd = mock.patch("os.getcwd", return_value=self.repo)  # tool_setting reads pipeline.json from the cwd: none here
        cwd.start()
        self.addCleanup(cwd.stop)
        which = mock.patch("shutil.which", return_value=None)  # the host's uv dir would change the expected PATH
        which.start()
        self.addCleanup(which.stop)

    def test_default_ci_path_is_system_dirs_only(self):
        self.assertEqual(ci_gate_path(self.repo), os.pathsep.join([os.path.join(self.repo, *PROJECT_VENV_BIN), "/usr/bin:/bin"]))

    def test_cov_gate_env_names_uv_by_absolute_path_and_keeps_the_path_ci_like(self):
        with mock.patch("shutil.which", return_value="/usr/local/bin/uv"):
            env = pr_checks._gate_kw(COV_GATE_NAME, self.repo)["env"]
        self.assertEqual(env["UV_BIN"], "/usr/local/bin/uv")
        self.assertNotIn("/usr/local/bin", env["PATH"].split(os.pathsep))

    def test_cov_gate_env_has_an_empty_uv_bin_when_uv_is_missing(self):
        os.environ["UV_BIN"] = "/stale/uv"  # setUp restores the env; which is patched to None there
        self.assertEqual(pr_checks._gate_kw(COV_GATE_NAME, self.repo)["env"]["UV_BIN"], "")

    def test_cov_gate_child_path_has_no_usr_local_bin(self):
        path = pr_checks._gate_kw(COV_GATE_NAME, self.repo)["env"]["PATH"]
        self.assertNotIn("/usr/local/bin", path.split(os.pathsep))

    def test_cov_gate_child_path_ignores_the_inherited_path(self):
        with mock.patch.dict(os.environ, {"PATH": "/opt/user/.local/bin:/usr/bin"}):
            path = pr_checks._gate_kw(COV_GATE_NAME, self.repo)["env"]["PATH"]
        self.assertNotIn("/opt/user/.local/bin", path.split(os.pathsep))

    def test_other_gates_keep_the_host_path(self):
        self.assertEqual(pr_checks._gate_kw("check", self.repo), {})

    def test_final_gate_env_path_is_the_ci_like_path(self):
        env = final_check.final_env(project(self.repo), self.repo, self.repo)
        self.assertEqual(env["PATH"], ci_gate_path(self.repo))
        self.assertEqual(env["PATH"], pr_checks._gate_kw(COV_GATE_NAME, self.repo)["env"]["PATH"])

    def test_final_gate_env_ignores_the_inherited_path(self):
        with mock.patch.dict(os.environ, {"PATH": "/opt/user/.local/bin:/usr/bin"}):
            env = final_check.final_env(project(self.repo), self.repo, self.repo)
        self.assertNotIn("/opt/user/.local/bin", env["PATH"].split(os.pathsep))


if __name__ == "__main__":
    unittest.main()
