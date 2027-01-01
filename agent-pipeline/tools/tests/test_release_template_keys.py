"""release.host_template: the keys a host config template gains over the release ref get a `deploy-keys:` line in the release note."""

import importlib.util
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline import pr_base, pr_release, release_files
from pipeline.configuration import ConfigError, release_entries
from tests.support.tmpdirs import tracked_mkdtemp

VERSION_FILE = {"path": "VERSION", "pattern": r"(?P<version>\d+\.\d+\.\d+)"}
BASE_JSON = '{"retry_s": 3, "host": {"name": "a"}}\n'
STAGE_JSON = '{"retry_s": 3, "host": {"name": "a", "port": 8080}, "timeout_s": 30}\n'


def _cfg(host_template: str) -> dict:
    return {"release": {"version_files": [VERSION_FILE], "host_template": host_template}}


class TemplateKeysTest(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.d = tracked_mkdtemp()
        os.makedirs(Path(self.d, "deploy"))
        self.w("VERSION", "0.1.5\n")
        self.w("deploy/host.json", BASE_JSON)
        self.git("init", "-q", "-b", "master")
        self.git("add", "-A")
        self.git("commit", "-qm", "base")
        self.git("update-ref", "refs/remotes/origin/master", "HEAD")
        self.git("checkout", "-q", "-b", "stage/s")

    def w(self, name, text):
        Path(self.d, name).write_text(text, encoding="utf-8")

    def git(self, *a):
        subprocess.run(["git", "-C", self.d, *a], check=True, capture_output=True)

    def commit_stage(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "feat: stage work")

    def _lines(self, cfg):
        return pr_release._deploy_lines(self.d, cfg, "origin/master")

    def test_new_json_keys_are_listed(self):
        self.w("deploy/host.json", STAGE_JSON)
        self.commit_stage()
        self.assertEqual(
            self._lines(_cfg("deploy/*.json")),
            ["deploy-keys: deploy/host.json: host.port, timeout_s"],
        )

    def test_keys_already_on_the_release_ref_are_not_listed(self):
        self.w("deploy/host.json", STAGE_JSON)
        self.commit_stage()
        found = release_files.new_template_keys(self.d, _cfg("deploy/*.json"), "origin/master")
        self.assertNotIn("retry_s", found["deploy/host.json"])
        self.assertNotIn("host", found["deploy/host.json"])

    @unittest.skipUnless(importlib.util.find_spec("yaml"), "this python has no PyYAML: run it with scripts/dev.sh pytest")
    def test_toml_and_yaml_parsed_by_suffix(self):
        self.w("deploy/host.toml", 'retries = 2\n[tls]\nmode = "x"\n')
        self.w("deploy/host.yaml", "retries: 2\ntls:\n  mode: x\n")
        self.git("add", "-A")
        self.git("commit", "-qm", "base templates")
        self.git("update-ref", "refs/remotes/origin/master", "HEAD")
        self.w("deploy/host.toml", 'retries = 2\n[tls]\nmode = "x"\nca = "/etc/ca"\n')
        self.w("deploy/host.yaml", "retries: 2\ntls:\n  mode: x\n  ca: /etc/ca\n")
        self.commit_stage()
        self.assertEqual(
            self._lines(_cfg("deploy/host.*")),
            ["deploy-keys: deploy/host.toml: tls.ca", "deploy-keys: deploy/host.yaml: tls.ca"],
        )

    def test_no_template_setting_gives_no_line(self):
        self.w("deploy/host.json", STAGE_JSON)
        self.commit_stage()
        self.assertEqual(self._lines(_cfg("")), [])

    def test_no_release_section_gives_no_line(self):
        self.w("deploy/host.json", STAGE_JSON)
        self.commit_stage()
        self.assertEqual(self._lines({}), [])

    def test_no_new_key_gives_no_line(self):
        self.w("deploy/host.json", '{"retry_s": 5, "host": {"name": "a"}}\n')
        self.commit_stage()
        self.assertEqual(self._lines(_cfg("deploy/*.json")), [])

    def test_unknown_suffix_is_blocked(self):
        self.w("deploy/host.ini", "[x]\n")
        self.commit_stage()
        with self.assertRaises(pr_base.BlockedError):
            release_files.new_template_keys(self.d, _cfg("deploy/*.ini"), "origin/master")

    def test_yaml_without_pyyaml_is_blocked_not_an_import_error(self):
        self.w("deploy/host.yaml", "retries: 2\n")
        self.commit_stage()
        with mock.patch.dict("sys.modules", {"yaml": None}), self.assertRaisesRegex(pr_base.BlockedError, "PyYAML"):
            release_files.new_template_keys(self.d, _cfg("deploy/*.yaml"), "origin/master")

    def test_unparsable_yaml_is_blocked(self):
        self.w("deploy/host.yaml", "retries: [2\n")
        self.commit_stage()
        with self.assertRaises(pr_base.BlockedError):
            release_files.new_template_keys(self.d, _cfg("deploy/*.yaml"), "origin/master")

    def test_absolute_glob_is_a_config_error(self):
        with self.assertRaises(ConfigError):
            release_entries(_cfg("/etc/*.json"))


if __name__ == "__main__":
    unittest.main()
