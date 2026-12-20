"""Characterization of the plan_rules.py split: every name plan_rules defined before the split stays importable from pipeline.plan_rules, the moved groups keep their behaviour on small fixtures, and every pipeline/plan_rules*.py module stays under 500 lines."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_rules
from pipeline.plan_rules import (
    done_when_problems,
    glob_words,
    manual_tag,
    parse_dryrun,
    reads_as_prose,
    written_files,
)

PIPELINE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline")
MODULES = ("plan_rules.py", "plan_rules_done.py", "plan_rules_gates.py")
LINE_LIMIT = 500

# names plan_rules.py defined (defs, classes, assigns) before the split, pinned as they were
HEAD_DEFINED = [
    "PROTECTED_AUDIT_RE",
    "ABS_PATH_RE",
    "LEAD_OWNER_RE",
    "_under",
    "MAIN_CHECKOUT_MSG",
    "main_checkout_problems",
    "nested_repo",
    "check_nested_repo_paths",
    "OPEN_EDIT_RE",
    "check_open_edit",
    "WEBTEST_BY_RE",
    "check_webtest_type",
    "check_webtest_paths",
    "_tracked",
    "DELETE_VERB",
    "NEGATED_BEFORE",
    "_intent_lines",
    "_says_delete",
    "check_generated_paths",
    "_test_words",
    "_outputs_items",
    "_run_by",
    "check_new_test_run",
    "check_affected_tests",
    "_unlisted_users",
    "_affected_line",
    "check_negative_tag",
    "check_skip_gate",
    "TASK_MENTION_RE",
    "OTHER_SCOPE_RE",
    "_transitive_deps",
    "transitive_deps",
    "check_unlisted_prereq",
    "_is_docs_path",
    "check_docs_wave",
    "DOCS_LINE_RE",
    "check_docs_target",
    "BULK_RE",
    "BULK_MIN",
    "_bulk_warning",
    "check_task_size",
    "protected_gates",
    "_covers",
    "check_gate_mentions",
    "_repo_paths",
    "_repo_state",
    "_by_repo",
    "git_state",
    "untracked_problems",
    "check_untracked",
    "FILE_TOKEN_RE",
    "QUOTED_RE",
    "MODULE_ARG_RE",
    "TEE_APPEND",
    "_split_words",
    "_target",
    "written_files",
    "_same",
    "_is_file_token",
    "done_when_problems",
    "ACCEPT_ENV_RE",
    "ACCEPT_CD_RE",
    "reads_as_prose",
    "manual_tag",
    "PATH_TEST_FLAGS",
    "PATH_GREP_FLAGS",
    "_is_path_test",
    "_is_path_ls",
    "_is_path_grep",
    "PATH_ONLY_PREDICATES",
    "_path_only_segment",
    "_only_tests_path",
    "GLOB_WORD_RE",
    "glob_words",
    "glob_matches",
    "glob_hits",
    "glob_problems",
    "_accept_cmd_problems",
    "acceptance_problems",
    "release_flag_problems",
    "_field",
    "is_per_file_task",
    "per_file_problems",
    "dryrun_required",
    "dryrun_missing_problems",
    "DRYRUN_LINE_RE",
    "parse_dryrun",
]


class ImportableNames(unittest.TestCase):
    def test_every_pre_split_name_importable_from_plan_rules(self):
        missing = [name for name in HEAD_DEFINED if not hasattr(plan_rules, name)]
        self.assertEqual(missing, [], "names lost by the split: a re-export is missing in plan_rules.py")


class ModuleSize(unittest.TestCase):
    def test_every_plan_rules_module_under_limit(self):
        for name in MODULES:
            with self.subTest(module=name), open(os.path.join(PIPELINE, name), encoding="utf-8") as fh:
                self.assertLess(sum(1 for _ in fh), LINE_LIMIT, f"{name} has {LINE_LIMIT} or more lines")


class MovedGroupBehaviour(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name

    def test_written_files_names_redirect_tee_and_output_targets(self):
        self.assertEqual(written_files("python3 run.py > out/a.txt"), {"out/a.txt"})
        self.assertEqual(written_files("cat x | tee -a log.txt"), {"log.txt"})
        self.assertEqual(written_files("tool --output=res.json"), {"res.json"})
        self.assertEqual(written_files("cat a.txt"), set())

    def test_done_when_accepts_file_the_command_writes(self):
        phase = {"done_when": "tool --output out/r.txt && test -f out/r.txt", "dir": "p1", "paths": []}
        self.assertEqual(done_when_problems(phase, self.repo, [], ""), [])

    def test_done_when_flags_file_nothing_produces(self):
        phase = {"done_when": "test -f out/missing.txt", "dir": "p1", "paths": []}
        probs = done_when_problems(phase, self.repo, [], "")
        self.assertEqual(len(probs), 1)
        self.assertIn("done_when needs out/missing.txt", probs[0])

    def test_glob_words_keeps_path_globs_only(self):
        self.assertEqual(glob_words("ls build/*.whl build/x"), ["build/*.whl"])
        self.assertEqual(glob_words("print(1*2)"), [])

    def test_reads_as_prose_tells_sentence_from_command(self):
        self.assertTrue(reads_as_prose("Check the output file exists."))
        self.assertFalse(reads_as_prose("pytest -q"))

    def test_manual_tag_returns_rest_after_tag(self):
        self.assertEqual(manual_tag("MANUAL: look at the page"), "look at the page")
        self.assertIsNone(manual_tag("pytest"))

    def test_parse_dryrun_reads_expected_count(self):
        self.assertEqual(parse_dryrun("pytest x  # expect > 3 changes"), ("pytest x", 3))
        self.assertIsNone(parse_dryrun("pytest x"))


if __name__ == "__main__":
    unittest.main()
