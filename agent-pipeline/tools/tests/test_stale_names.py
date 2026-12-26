"""Name check: a doc's code-formatted command, flag, setting and file names must exist in the tracked code; exceptions live in the allow file."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import stale_names

TOOL = Path(TOOLS) / "stale_names.py"
DEV = 'case "$1" in\n  check)  echo ok ;;\n  pytest) echo t ;;\nesac\n'


class StaleNamesTest(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.env = {**os.environ, "HOME": home.name}

    def make_repo(self, files):
        """A git repo under a temp dir with the files tracked. -> the root path."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name) / "repo"
        for rel, text in files.items():
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(text, encoding="utf-8")
        for args in (["init", "-q"], ["add", "-A"]):
            subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, env=self.env)
        return root

    def scan(self, root, allow=frozenset()):
        return stale_names.scan(root, allow)

    def test_command_needs_a_wrapper_in_the_bin_folder(self):
        root = self.make_repo({"agent-pipeline/bin/cs-real": "#!/bin/sh\n", "docs/a.md": "Run `cs-real` or `cs-gone`.\n"})
        self.assertEqual(self.scan(root), ["docs/a.md: command cs-gone"])

    def test_dev_script_subcommand_needs_a_case(self):
        root = self.make_repo({"scripts/dev.sh": DEV, "docs/a.md": "Run `scripts/dev.sh check` or `scripts/dev.sh nope`.\n"})
        self.assertEqual(self.scan(root), ["docs/a.md: command nope"])

    def test_flag_must_occur_in_a_code_file(self):
        root = self.make_repo({"tool/x.py": "parser.add_argument('--real-flag')\n", "docs/a.md": "Pass `--real-flag` or `--fake-flag`.\n"})
        self.assertEqual(self.scan(root), ["docs/a.md: flag --fake-flag"])

    def test_test_files_are_not_code(self):
        root = self.make_repo({"tests/test_x.py": "FLAG = '--only-in-test'\n", "docs/a.md": "Pass `--only-in-test`.\n"})
        self.assertEqual(self.scan(root), ["docs/a.md: flag --only-in-test"])

    def test_backticked_setting_must_occur_as_a_word_in_code(self):
        root = self.make_repo({"tool/x.py": "OTHER_SETTING = 1\n", "docs/a.md": "Set `OTHER_SETTING` or `MISSING_SETTING`, not missing_word.\n"})
        self.assertEqual(self.scan(root), ["docs/a.md: setting MISSING_SETTING"])

    def test_file_span_must_resolve(self):
        root = self.make_repo(
            {
                "scripts/present.py": "",
                "docs/a.md": "See `scripts/present.py`, `docs/gone.md`, `present.py`, `<x>/gone.py`, `/abs/gone.py` and `.work/gone.json`.\n",
            }
        )
        self.assertEqual(self.scan(root), ["docs/a.md: file docs/gone.md"])

    def test_fenced_block_is_checked(self):
        root = self.make_repo({"docs/a.md": "```\ncs-gone --x\n```\n"})
        self.assertEqual(self.scan(root), ["docs/a.md: command cs-gone", "docs/a.md: flag --x"])

    def test_allow_entry_suppresses_one_name(self):
        root = self.make_repo({"docs/a.md": "`--external-flag`\n"})
        self.assertEqual(self.scan(root), ["docs/a.md: flag --external-flag"])
        self.assertEqual(self.scan(root, frozenset({("flag", "--external-flag")})), [])

    def test_correct_doc_with_one_name_of_each_kind_reports_nothing(self):
        root = self.make_repo(
            {
                "agent-pipeline/bin/cs-real": "",
                "scripts/dev.sh": DEV,
                "tool/x.py": "parser.add_argument('--real-flag')\nREAL_NAME = 1\n",
                "docs/a.md": "Run `cs-real`, `scripts/dev.sh check`, `--real-flag`, `REAL_NAME` and `tool/x.py`.\n",
            }
        )
        self.assertEqual(self.scan(root), [])

    def test_changelog_and_untracked_docs_are_not_scanned(self):
        root = self.make_repo({"CHANGELOG.md": "`cs-gone`\n", "docs/a.md": "ok\n"})
        (root / "docs" / "b.md").write_text("`cs-gone`\n", encoding="utf-8")
        self.assertEqual(self.scan(root), [])

    def test_cli_prints_hits_and_exits_one(self):
        root = self.make_repo({"docs/a.md": "`cs-gone`\n"})
        proc = subprocess.run([sys.executable, "-I", str(TOOL), str(root)], capture_output=True, text=True, check=False, env=self.env)
        self.assertEqual(proc.returncode, 1, proc.stderr)
        self.assertEqual(proc.stdout, "docs/a.md: command cs-gone\n")

    def test_cli_clean_repo_exits_zero(self):
        root = self.make_repo({"docs/a.md": "plain text\n"})
        proc = subprocess.run([sys.executable, "-I", str(TOOL), str(root)], capture_output=True, text=True, check=False, env=self.env)
        self.assertEqual((proc.returncode, proc.stdout), (0, ""), proc.stderr)

    def test_load_allow_needs_kind_name_and_reason(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "allow.json"
        path.write_text(json.dumps({"allow": [{"kind": "flag", "name": "--x", "reason": ""}]}), encoding="utf-8")
        with self.assertRaises(ValueError):
            stale_names.load_allow(path)

    def test_shipped_allow_file_loads(self):
        self.assertIsInstance(stale_names.load_allow(stale_names.ALLOW_FILE), frozenset)


if __name__ == "__main__":
    unittest.main()
