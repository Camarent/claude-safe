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
REPO = Path(TOOLS).parents[1]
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

    def test_host_wrapper_and_file_stem_names_resolve(self):
        root = self.make_repo(
            {
                "agent-pipeline/bin-host/cs-host": "",
                "tests/test_thing.py": "",
                "docs/a.md": "Run `cs-host`; see `test_thing`, not `test_gone`.\n",
            }
        )
        self.assertEqual(self.scan(root), ["docs/a.md: setting test_gone"])

    def test_alternation_case_label_gives_both_subcommands(self):
        dev = 'case "$1" in\n  test|ptest) echo t ;;\nesac\n'
        root = self.make_repo({"scripts/dev.sh": dev, "docs/a.md": "`scripts/dev.sh test` `scripts/dev.sh ptest`\n"})
        self.assertEqual(self.scan(root), [])

    def test_real_tree_has_no_hits(self):
        self.assertEqual(self.scan(REPO, stale_names.load_allow(stale_names.ALLOW_FILE)), [])

    def test_check_runs_links_and_stale(self):
        lines = (REPO / "scripts" / "dev.sh").read_text(encoding="utf-8").splitlines()
        check = next(line for line in lines if line.lstrip().startswith("check)"))
        for step in ("links", "stale"):
            self.assertIn(f'&& "$root/scripts/dev.sh" {step}', check)

    def test_dev_script_subcommand_needs_a_case(self):
        root = self.make_repo({"scripts/dev.sh": DEV, "docs/a.md": "Run `scripts/dev.sh check` or `scripts/dev.sh nope`.\n"})
        self.assertEqual(self.scan(root), ["docs/a.md: command nope"])

    def test_flag_must_occur_in_a_code_file(self):
        root = self.make_repo({"tool/x.py": "parser.add_argument('--real-flag')\n", "docs/a.md": "Pass `--real-flag` or `--fake-flag`.\n"})
        self.assertEqual(self.scan(root), ["docs/a.md: flag --fake-flag"])

    def test_flag_that_is_only_a_prefix_of_a_code_flag_is_reported(self):
        root = self.make_repo({"tool/x.py": "parser.add_argument('--dry-run')\n", "docs/a.md": "Pass `--dry-run`, not `--dry`.\n"})
        self.assertEqual(self.scan(root), ["docs/a.md: flag --dry"])

    def test_test_files_do_not_hold_flags_or_settings(self):
        root = self.make_repo(
            {
                "tests/test_x.py": "FLAG = '--only-in-test'\nmsg = 'retired_setting'\n",
                "docs/a.md": "Pass `--only-in-test` and `retired_setting`.\n",
            }
        )
        self.assertEqual(self.scan(root), ["docs/a.md: flag --only-in-test", "docs/a.md: setting retired_setting"])

    def test_test_file_def_class_and_constant_names_resolve(self):
        root = self.make_repo(
            {
                "tests/test_x.py": "MAX_LIMIT = 3\n\n\ndef make_helper():\n    pass\n\n\nclass FakeRepo:\n    pass\n",
                "docs/a.md": "Use `MAX_LIMIT`, `make_helper` and `FakeRepo`.\n",
            }
        )
        self.assertEqual(self.scan(root), [])

    def test_allow_file_words_do_not_count_as_code(self):
        allow = {"allow": [{"kind": "setting", "name": "allowed_only_here", "reason": "r"}]}
        root = self.make_repo(
            {
                "agent-pipeline/tools/stale_names_allow.json": json.dumps(allow),
                "docs/a.md": "Set `allowed_only_here`.\n",
            }
        )
        self.assertEqual(self.scan(root), ["docs/a.md: setting allowed_only_here"])

    def test_fragments_and_placeholders_are_not_paths(self):
        root = self.make_repo(
            {
                "docs/a.md": "Use `#!/bin/sh`, `require('./x')`, `../../../`, `.js`, `task-<n>.md`, `W=/p` and `<file/format>`.\n",
            }
        )
        self.assertEqual(self.scan(root), [])

    def test_loosened_rules_still_report_stale_names(self):
        root = self.make_repo(
            {
                "agent-pipeline/bin-host/cs-host": "",
                "scripts/dev.sh": 'case "$1" in\n  test|ptest) echo t ;;\nesac\n',
                "tests/test_thing.py": "FLAG = '--in-test'\n",
                "docs/a.md": "`cs-gone` `scripts/dev.sh nope` `--gone-flag` `test_gone` `gone.js` `docs/gone?1.md` `docs/gone|x.md`\n",
            }
        )
        self.assertEqual(
            self.scan(root),
            [
                "docs/a.md: command cs-gone",
                "docs/a.md: command nope",
                "docs/a.md: flag --gone-flag",
                "docs/a.md: setting test_gone",
                "docs/a.md: file gone.js",
                "docs/a.md: file docs/gone?1.md",
                "docs/a.md: file docs/gone|x.md",
            ],
        )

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
