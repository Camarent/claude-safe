"""pipeline.pr_ops re-exports no HEAD name (callers name the owner module), and both split modules import in a fresh interpreter."""

import ast
import os
import subprocess
import sys
import unittest
from pathlib import Path

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS_DIR)
from pipeline import pr_checks, pr_ops

# module-level bindings of pipeline/pr_ops.py at HEAD (before the split): defs, classes, constants and imports.
# tomllib, PLAN_FILE, PROJECT_DEFAULTS and section_body were imports only used by the release block: they moved to pr_release.py.
HEAD_NAMES = [
    "json",
    "os",
    "re",
    "subprocess",
    "sys",
    "ci_clean",
    "cleanup",
    "gitx",
    "pr_mode",
    "webskip",
    "worktree",
    "ci_commands",
    "ignore_hint",
    "BLOCKED",
    "CHECKS_TIMEOUT_S",
    "CI_DENIED_MSG",
    "CI_RUNS_LIMIT",
    "DONE",
    "GH_CHECKS_PENDING_RC",
    "GIT_LONG_TIMEOUT_S",
    "GIT_NETWORK_TIMEOUT_S",
    "GIT_SAFE_ENV",
    "PUSH_ERR_HEAD",
    "PUSH_ERR_TAIL",
    "TASKS_FILE",
    "WORK_DIR",
    "all_gates_of",
    "project",
    "release_branch",
    "repo_path",
    "ENV_OUTPUT_RE",
    "PR_GATE_TIMEOUT_S",
    "PR_GATES_STEP",
    "Run",
    "TOOLS",
    "checks_timeout",
    "Blocked",
    "_run",
    "_git",
    "_has_origin",
    "_ends",
    "_pushed",
    "_pr_title",
    "_open_pr",
    "_view",
    "_landed",
    "CiReadError",
    "_ci_runs",
    "ci_wait",
    "_ci_failed",
    "_pr_checks",
    "_failing",
    "web_note",
    "append_body",
    "_gates_gate",
    "_ready",
    "TITLE_RE",
    "_idle",
    "_empty",
    "_nested_unlanded",
    "_merge_title",
    "_squash_forbidden",
    "SystemClock",
    "poll",
    "checks_read",
    "mergeable_read",
    "_checks_gate",
    "_merge",
    "LEVELS",
    "_release_level",
    "_goal_version",
    "_ver",
    "_PIN",
    "_uses_workspace_version",
    "_rewrite_pins",
    "_bump",
    "_hook",
    "_plan_bump",
    "_release_ref",
    "_version_bump",
    "_SEMVER",
    "_already_released",
    "_merged_sha",
    "_ensure_tag",
    "_github_release",
    "_release",
    "_cleanup",
    "_to_release_branch",
    "_prune_origin",
    "_clean_repo",
    "_squash_commit",
    "_back",
    "_local_merge_repo",
    "_local_merge",
    "_green",
    "_red",
    "_merge_green",
    "_sweep_ff",
    "_sweep",
    "_no_push_note",
    "_pr_step",
    "run",
    "sweep_before_branch",
]


def _fresh_import(first):
    """Import `first` in a new interpreter (nothing cached yet) and return its exit code and stderr."""
    code = f"import sys; sys.path.insert(0, {TOOLS_DIR!r}); import pipeline.{first}"
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=False)
    return r.returncode, r.stderr


class PrOpsNames(unittest.TestCase):
    def test_reexported_head_names_left_pr_ops(self):
        # a HEAD name that pr_ops binds without defining or using it is a re-export: callers name the owner now
        tree = ast.parse(Path(pr_ops.__file__).read_text())
        defined = {n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))}
        used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        kept = [n for n in HEAD_NAMES if hasattr(pr_ops, n) and n not in defined and n not in used]
        self.assertEqual(kept, [])

    def test_pr_ready_flake_rerun_is_importable_from_pr_ops(self):  # the pr-ready gate runs a red gate's failing files alone through this name
        self.assertTrue(callable(getattr(pr_checks, "_settles_alone", None)))

    def test_release_module_imports_first(self):
        rc, err = _fresh_import("pr_release")
        self.assertEqual(rc, 0, err)

    def test_pr_ops_imports_first(self):
        rc, err = _fresh_import("pr_ops")
        self.assertEqual(rc, 0, err)


if __name__ == "__main__":
    unittest.main()
