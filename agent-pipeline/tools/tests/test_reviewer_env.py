"""The reviewer session gets the env the reviewer_env setting names: a gate variable (a DB password name) reaches it only when listed."""

import json
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

from pipeline import driver  # KEEP: the tools dir is put on sys.path above

DB_VAR = "REVIEWER_ENV_TEST_DB_PASSWORD"
DB_VALUE = "not-a-real-secret"
TEST_ENV_VAR = "REVIEWER_ENV_TEST_ROOT"


# Not a doc pin: this checks the driver's env behaviour, not doc text, so it has no rule sentence to pin and is kept unchanged.
class ReviewerEnvTest(unittest.TestCase):
    def setUp(self):
        self.workspace = tempfile.TemporaryDirectory()
        self.addCleanup(self.workspace.cleanup)
        self.stage_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.stage_dir.cleanup)
        patcher = mock.patch.dict(os.environ, {DB_VAR: DB_VALUE})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("review_begin", "review_reset", "review_root"):
            self.enterContext(mock.patch.object(driver, name, return_value=""))
        self.seen = {}

    def write_config(self, cfg):
        with open(os.path.join(self.workspace.name, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f)

    def review(self):
        def fake_session(*_args, env_extra=None, **_kwargs):
            self.seen = dict(env_extra or {})
            return {}

        c = types.SimpleNamespace(dir=self.workspace.name, w=self.stage_dir.name, session=fake_session)
        d = {"id": "d1", "agent": "reviewer", "task": "task-2", "prompt": "review"}
        driver._review_session(c, d, os.path.join(self.stage_dir.name, "report.md"), args=None)
        return self.seen

    def test_listed_gate_variable_reaches_the_reviewer(self):
        self.write_config({"reviewer_env": [DB_VAR]})
        self.assertEqual(self.review()[DB_VAR], DB_VALUE)

    def test_gate_variable_is_absent_without_the_setting(self):
        self.write_config({})
        self.assertNotIn(DB_VAR, self.review())

    def test_gate_setting_passes_the_whole_test_env(self):
        self.write_config({"reviewer_env": "gate", "test_env": {TEST_ENV_VAR: "."}})
        env = self.review()
        self.assertEqual(env[TEST_ENV_VAR], os.path.normpath(os.path.join(self.workspace.name, ".")))


if __name__ == "__main__":
    unittest.main()
