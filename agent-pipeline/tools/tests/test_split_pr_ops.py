"""pipeline.pr_ops split (checks and land groups): every name it had at HEAD stays importable from it, the gate helpers keep their
HEAD outputs on fixtures, and after the split the three modules stay under 500 lines with no import back into pr_ops."""

import ast
import os
import subprocess
import sys
import unittest
from unittest import mock

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIPELINE_DIR = os.path.join(TOOLS_DIR, "pipeline")
sys.path.insert(0, TOOLS_DIR)
from pipeline import pr_base, pr_ops

# pr_ops.__all__ at HEAD (before the split): the names the release tests and the gate import by this name.
HEAD_ALL = [
    "GIT_SAFE_ENV",
    "LEVELS",
    "TITLE_RE",
    "_PIN",
    "_SEMVER",
    "_already_released",
    "_bump",
    "_ensure_tag",
    "_git",
    "_github_release",
    "_goal_version",
    "_hook",
    "_landed",
    "_merge_title",
    "_merged_sha",
    "_plan_bump",
    "_release_level",
    "_release_ref",
    "_rewrite_pins",
    "_uses_workspace_version",
    "_ver",
    "_view",
    "gitx",
]

# names moved out of pr_ops by the split (CI group, land group, and the helpers and class their bodies needed from pr_ops)
MOVED_NAMES = [
    "_ci_runs",
    "_head_runs",
    "_ci_failed",
    "_pr_checks",
    "_failing",
    "_gate_kw",
    "_settles_alone",
    "_tail",
    "_red_entry",
    "_red_gate",
    "_red_ci_line",
    "_gates_gate",
    "ci_off",
    "CiRed",
    "CI_OFF_NOTE",
    "HEAD_BEHIND_TEXT",
    "_checks_wait",
    "_checks_gate",
    "_head_recheck",
    "checks_timeout",
    "_squash_forbidden",
    "FindingsFound",
    "_findings_gate",
    "_has_origin",
    "_wt_clean",
    "_nested_clean",
    "_prune_note",
    "_cleanup",
    "_to_release_branch",
    "_prune_origin",
    "_clean_repo",
    "_squash_commit",
    "_back",
    "_reset_back",
    "_skip_note",
    "_local_merge_repo",
    "_landed_step",
    "_local_merge",
    "_green",
    "_red",
    "_merge_green",
    "_sweep_ff",
    "_dependabot_prs",
    "_sweep_lines",
    "_sweep",
]

# names that stay in pr_ops: the merge flow and the helpers the pins below call
STAYING_NAMES = ["_merge_args", "_merge", "_ready", "_pr_step", "run", "sweep_before_branch", "stage_pr_merged"]

SPLIT_MODULES = ("pr_ops.py", "pr_checks.py", "pr_land.py")
LINE_LIMIT = 500


def _imports_of(path):
    """-> the module names a file imports (absolute and relative, function-level included), as written after `from`."""
    with open(path, encoding="utf-8") as fh:
        tree = ast.parse(fh.read(), filename=path)
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            out.add("." * node.level + (node.module or ""))
            out.update(f"{'.' * node.level}{node.module or ''}.{a.name}" for a in node.names)
        elif isinstance(node, ast.Import):
            out.update(a.name for a in node.names)
    return out


class PrOpsNamesKept(unittest.TestCase):
    def test_all_is_unchanged(self):
        self.assertEqual(list(pr_ops.__all__), HEAD_ALL)

    def test_every_all_name_is_importable(self):
        self.assertEqual([n for n in HEAD_ALL if not hasattr(pr_ops, n)], [])

    def test_every_moved_name_is_importable_from_pr_ops(self):
        self.assertEqual([n for n in MOVED_NAMES if not hasattr(pr_ops, n)], [])

    def test_staying_names_are_importable_from_pr_ops(self):
        self.assertEqual([n for n in STAYING_NAMES if not hasattr(pr_ops, n)], [])


class GateHelperPins(unittest.TestCase):
    def test_tail_keeps_last_lines(self):
        self.assertEqual(pr_ops._tail("l1\nl2\nl3\nl4\n", 2), "l3\nl4")

    def test_tail_zero_is_empty(self):
        self.assertEqual(pr_ops._tail("l1\nl2\nl3\nl4\n", 0), "")

    def test_red_entry_with_tails(self):
        self.assertEqual(
            pr_ops._red_entry("make x", "a1\na2\na3", "b1\nb2", 1),
            "`make x`\n  first run, last 1 lines:\na3\n  retry, last 1 lines:\nb2",
        )

    def test_red_entry_command_only(self):
        self.assertEqual(pr_ops._red_entry("make x", "a1", "b1", 0), "`make x`")

    def test_green_needs_finished_passing_checks(self):
        self.assertTrue(pr_ops._green([{"status": "COMPLETED", "conclusion": "SUCCESS"}]))
        self.assertFalse(pr_ops._green([]))

    def test_red_flags_failing_conclusion(self):
        self.assertTrue(pr_ops._red([{"conclusion": "FAILURE"}]))
        self.assertFalse(pr_ops._red([{"state": "SUCCESS"}]))

    def test_squash_forbidden_when_repo_says_so(self):
        done = subprocess.CompletedProcess(args=[], returncode=0, stdout='{"squashMergeAllowed": false}', stderr="")
        with mock.patch.object(pr_base, "_run", autospec=True, return_value=done):
            self.assertTrue(pr_ops._squash_forbidden("/repo"))

    def test_squash_allowed_or_unknown_is_not_forbidden(self):
        allowed = subprocess.CompletedProcess(args=[], returncode=0, stdout='{"squashMergeAllowed": true}', stderr="")
        failed = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="gh: error")
        with mock.patch.object(pr_base, "_run", autospec=True, return_value=allowed):
            self.assertFalse(pr_ops._squash_forbidden("/repo"))
        with mock.patch.object(pr_base, "_run", autospec=True, return_value=failed):
            self.assertFalse(pr_ops._squash_forbidden("/repo"))

    def test_merge_args_pin_the_head(self):
        self.assertEqual(
            pr_ops._merge_args("stage/x", "T", "B", "abc"),
            ["gh", "pr", "merge", "stage/x", "--squash", "--delete-branch", "--subject", "T", "--body", "B", "--match-head-commit", "abc"],
        )


class SplitLayout(unittest.TestCase):
    def test_split_modules_under_limit(self):
        for name in SPLIT_MODULES:
            with self.subTest(module=name), open(os.path.join(PIPELINE_DIR, name), encoding="utf-8") as fh:
                self.assertLess(sum(1 for _ in fh), LINE_LIMIT)

    def test_new_modules_do_not_import_pr_ops(self):
        for name in ("pr_checks.py", "pr_land.py"):
            with self.subTest(module=name):
                imports = _imports_of(os.path.join(PIPELINE_DIR, name))
                self.assertFalse([m for m in imports if m.split(".")[-1] == "pr_ops"], imports)


if __name__ == "__main__":
    unittest.main()
