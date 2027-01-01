"""Gate settings: gate_time_warn_s, dev_gate_repeat_max and the checks of this repo, read through configuration.project()."""

import json
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import (
    BUILD_SETTING,
    DEV_GATE_REPEAT_MAX_DEFAULT,
    DEV_GATE_REPEAT_MAX_KEY,
    DEV_SCRIPT,
    DOCS_LINKS_CMD_KEY,
    GATE_TIME_WARN_DEFAULT,
    GATE_TIME_WARN_KEY,
    PROJECT_DEFAULTS,
    project,
)
from pipeline.configuration.project import final_gates_of, gates_of, merge_gates_of
from tests.support.tmpdirs import tracked_mkdtemp

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REPO = os.path.dirname(os.path.dirname(TOOLS))
# literals the gate settings must not carry in the dev gate code: their values come from configuration
DEV_GATE_LITERALS = ("test_lsp_e2e.py", "scripts/dev.sh cov", "scripts/dev.sh gate")


def settings_of(pipeline):
    """-> project() of a fresh workspace whose pipeline.local.json holds `pipeline`."""
    d = tracked_mkdtemp()
    with open(os.path.join(d, "pipeline.local.json"), "w", encoding="utf-8") as f:
        json.dump(pipeline, f)
    return project(d)


class TestDefaults(unittest.TestCase):
    def test_gate_time_warn_default_per_kind(self):
        cfg = project(tracked_mkdtemp())
        self.assertEqual(cfg[GATE_TIME_WARN_KEY], {"unit": 120, "merge": 300, "full": 540})

    def test_dev_gate_repeat_default(self):
        self.assertEqual(project(tracked_mkdtemp())[DEV_GATE_REPEAT_MAX_KEY], 1)

    def test_empty_workspace_gets_the_defaults(self):
        cfg = project(tracked_mkdtemp())
        self.assertEqual(cfg[GATE_TIME_WARN_KEY], GATE_TIME_WARN_DEFAULT)
        self.assertEqual(cfg[DEV_GATE_REPEAT_MAX_KEY], DEV_GATE_REPEAT_MAX_DEFAULT)


class TestOverrides(unittest.TestCase):
    def test_the_local_file_overrides_gate_time_warn(self):
        cfg = settings_of({GATE_TIME_WARN_KEY: {"unit": 30, "merge": 60, "full": 90}})
        self.assertEqual(cfg[GATE_TIME_WARN_KEY], {"unit": 30, "merge": 60, "full": 90})

    def test_the_local_file_overrides_the_repeat(self):
        self.assertEqual(settings_of({DEV_GATE_REPEAT_MAX_KEY: 3})[DEV_GATE_REPEAT_MAX_KEY], 3)


class TestNoDevScriptDefault(unittest.TestCase):
    def test_no_default_names_this_repos_dev_script(self):
        # a project in another language or layout has no such script: the values belong in this repo's pipeline.json
        named = {key: value for key, value in PROJECT_DEFAULTS.items() if DEV_SCRIPT in json.dumps(value, default=str)}
        self.assertEqual(named, {})


class TestRepoGates(unittest.TestCase):
    def setUp(self):
        self.cfg = project(REPO)

    def test_this_repo_names_its_own_dev_script_commands(self):
        self.assertEqual(self.cfg[DOCS_LINKS_CMD_KEY], "scripts/dev.sh links")
        self.assertEqual(self.cfg[BUILD_SETTING], ["scripts/dev.sh sync"])

    def test_gates_lists_the_task_gates(self):
        self.assertEqual([g["name"] for g in gates_of(self.cfg)], ["check"])

    def test_gates_final_is_cov(self):
        self.assertEqual(
            final_gates_of(self.cfg),
            [
                {"name": "cov", "cmd": "scripts/dev.sh cov --cov-xml coverage.xml"},
            ],
        )

    def test_gates_merge_runs_guard_tests_that_the_check_gate_does_not(self):
        gate, links = merge_gates_of(self.cfg)
        self.assertEqual((gate["name"], links["name"]), ("guards", "links"))
        names = gate["cmd"].removeprefix(f"{DEV_SCRIPT} test ").split()
        with open(os.path.join(REPO, DEV_SCRIPT), encoding="utf-8") as f:
            in_check = set(re.findall(r"test_\w+\.py", f.read()))  # every test file a step of the script names
        in_check |= set(os.listdir(os.path.join(TOOLS, "tests", "integration")))  # the itest step runs the folder
        self.assertIn("test_no_raw_git.py", names)
        self.assertLessEqual({"test_module_shape.py", "test_agent_rules.py", "test_real_project.py"}, in_check)  # treeguards, agentcap, itest
        self.assertEqual([n for n in names if not os.path.isfile(os.path.join(TOOLS, "tests", n))], [])
        self.assertEqual(sorted(set(names) & in_check), [])


class TestNoDevGateLiterals(unittest.TestCase):
    def test_ptest_and_dev_gate_audit_carry_no_literal(self):
        for name in ("ptest.py", "dev_gate_audit.py"):
            for root, _dirs, files in os.walk(TOOLS):
                if name not in files:
                    continue
                with open(os.path.join(root, name), encoding="utf-8") as f:
                    text = f.read()
                for literal in DEV_GATE_LITERALS:
                    self.assertNotIn(literal, text, f"{name} holds the literal {literal!r}")


if __name__ == "__main__":
    unittest.main()
