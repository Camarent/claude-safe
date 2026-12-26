"""LP_LINE and ASK_PATH_RE live once in pipeline.configuration; every consumer holds that same object, and host_agents runs under python3 -I."""

import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS))
sys.path.insert(0, TESTS)
from repo_layout import repo_root

ROOT = repo_root(__file__)
HOST_AGENTS = os.path.join(ROOT, "scripts", "host_agents.py")
FEATURE_RETRO = os.path.join(ROOT, "agent-pipeline", "tools", "retro", "feature_retro.py")

from pipeline import cli_wave_ask, configuration, vibe_prompt


def _load(name, path):
    """Import a script file by path under a module name of its own (scripts are not on the package path)."""
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None, path
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestSharedConstants(unittest.TestCase):
    def test_lp_line_is_one_object_in_configuration(self):
        host_agents = _load("host_agents_shared", HOST_AGENTS)
        self.assertIs(vibe_prompt.LP_LINE, configuration.LP_LINE)
        self.assertIs(host_agents.LP_LINE, configuration.LP_LINE)

    def test_ask_path_re_is_one_object_in_configuration(self):
        feature_retro = _load("feature_retro_shared", FEATURE_RETRO)
        self.assertIs(cli_wave_ask.ASK_PATH_RE, configuration.ASK_PATH_RE)
        self.assertIs(feature_retro.ASK_PATH_RE, configuration.ASK_PATH_RE)

    def test_host_agents_help_runs_isolated(self):
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, HOME=home)
            proc = subprocess.run(
                [sys.executable, "-I", HOST_AGENTS, "--help"],
                capture_output=True,
                text=True,
                check=False,
                env=env,
                timeout=60,
            )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("usage:", proc.stdout)
