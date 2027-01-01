"""The web-check skip globs are the `web_check_skip_paths` project setting: a docs-only commit after the web check keeps the report current only when the setting lists the docs globs."""

import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import gitx, steps_phase, webtest_report
from pipeline.briefs import ENV_DRY_NO_CCN
from pipeline.configuration import GATE_SKIP_PATHS
from pipeline.configuration.defaults import PROJECT_DEFAULTS, WEB_CHECK_SKIP_KEY
from pipeline.configuration.errors import ConfigError
from pipeline.configuration.project import clear_cache, project

GIT_ID = ("-c", "user.email=test@example.invalid", "-c", "user.name=test")


class _Base(unittest.TestCase):
    def setUp(self):
        clear_cache()
        self.addCleanup(clear_cache)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name
        gitx.run(self.repo, "init", "-q")
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(ENV_DRY_NO_CCN, None)

    def write_config(self, value):
        Path(self.repo, "pipeline.local.json").write_text(f'{{"{WEB_CHECK_SKIP_KEY}": {value}}}', encoding="utf-8")

    def commit(self, name, text="x\n"):
        path = Path(self.repo, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        gitx.run(self.repo, "add", "-A")
        gitx.run(self.repo, *GIT_ID, "commit", "-q", "-m", name)
        return gitx.try_text(self.repo, "rev-parse", "HEAD").strip()

    def web_check_then(self, name):
        """Commit a base, record a web-check report at its HEAD, then commit NAME; -> the stale reason of that report."""
        self.commit("src/app.py")
        sha = gitx.try_text(self.repo, "rev-parse", "HEAD").strip()
        report = Path(self.repo, "webtest-report.md")
        webtest_report.write(str(report), "PASS", sha, "2026-12-11", self.repo)
        self.commit(name, "changed\n")
        return steps_phase._stale_web_report(types.SimpleNamespace(dir=self.repo), {"file": str(report)})


class DefaultSettingTest(_Base):
    def test_default_key_is_the_gate_skip_paths(self):
        self.assertEqual(PROJECT_DEFAULTS[WEB_CHECK_SKIP_KEY], list(GATE_SKIP_PATHS))

    def test_docs_only_commit_keeps_the_report_current_without_a_config_file(self):
        self.assertIsNone(self.web_check_then("README.md"))

    def test_code_commit_makes_the_report_stale(self):
        self.assertIn("stale webtest", self.web_check_then("src/app.py") or "")


class EmptyListSettingTest(_Base):
    def test_empty_list_makes_a_docs_only_commit_stale(self):
        self.write_config("[]")
        self.assertIn("stale webtest", self.web_check_then("README.md") or "")

    def test_explicit_docs_glob_keeps_the_report_current(self):
        self.write_config('["*.md"]')
        self.assertIsNone(self.web_check_then("README.md"))


class LoaderRefusalTest(_Base):
    def test_string_value_is_refused_with_the_key_name(self):
        self.write_config('"*.md"')
        with self.assertRaisesRegex(ConfigError, WEB_CHECK_SKIP_KEY):
            project(self.repo)

    def test_list_of_non_strings_is_refused_with_the_key_name(self):
        self.write_config("[1]")
        with self.assertRaisesRegex(ConfigError, WEB_CHECK_SKIP_KEY):
            project(self.repo)


if __name__ == "__main__":
    unittest.main()
