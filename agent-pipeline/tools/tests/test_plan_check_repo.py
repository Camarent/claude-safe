"""plan_check_repo: `mode-644` (a Predicted script tracked as 100644 with no Mode line) and `const-drift` (a Done sets an UPPER_NAME that a tracked .py file assigns a different string to). Each case runs in a temp git repo that the test removes."""

import os
import stat
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import cli_plan, plan_check_repo, plan_check_stage
from tests.support.tmpdirs import tracked_mkdtemp


def _git(repo, *args):
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True)


def _write(path, text, mode=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if mode is not None:
        os.chmod(path, mode)


class _StageTest(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.repo = os.path.join(self.d, "repo")
        os.makedirs(self.repo)
        _git(self.repo, "init", "-q")
        self.ents = [{"id": "task-1"}]

    def task(self, body):
        _write(os.path.join(self.d, "task-1.md"), f"# task-1: x\n{body}")

    def track(self, path, text, mode=0o644):
        _write(os.path.join(self.repo, path), text, mode)
        _git(self.repo, "add", path)

    def mode_problems(self):
        return plan_check_repo.mode_644_problems(self.d, self.ents, self.repo, plan_check_repo.tracked_files(self.repo))

    def drift_problems(self):
        return plan_check_repo.const_drift_problems(self.d, self.ents, self.repo, plan_check_repo.tracked_files(self.repo))


class ModeSixFortyFourTest(_StageTest):
    def test_plain_script_without_mode_line_is_an_error(self):
        self.track("tools/run.sh", "#!/bin/sh\necho hi\n")
        self.task("Predicted paths: tools/run.sh\nDone: runs\n")
        got = self.mode_problems()
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith("mode-644: task-1:"))
        self.assertIn('--mode "tools/run.sh 644"', got[0])

    def test_mode_line_for_the_path_clears_it(self):
        self.track("tools/run.sh", "#!/bin/sh\necho hi\n")
        self.task("Predicted paths: tools/run.sh\nMode: tools/run.sh 644\nDone: runs\n")
        self.assertEqual(self.mode_problems(), [])

    def test_executable_script_gives_nothing(self):
        self.track("tools/run.sh", "#!/bin/sh\necho hi\n", mode=0o755)
        self.task("Predicted paths: tools/run.sh\nDone: runs\n")
        self.assertEqual(stat.S_IXUSR & os.stat(os.path.join(self.repo, "tools/run.sh")).st_mode, stat.S_IXUSR)
        self.assertEqual(self.mode_problems(), [])

    def test_untracked_script_gives_nothing(self):
        _write(os.path.join(self.repo, "tools/run.sh"), "#!/bin/sh\necho hi\n")
        self.task("Predicted paths: tools/run.sh\nDone: runs\n")
        self.assertEqual(self.mode_problems(), [])

    def test_script_with_a_non_ascii_path_is_an_error(self):
        self.track("tools/r\u00fcn.sh", "#!/bin/sh\necho hi\n")
        self.task("Predicted paths: tools/r\u00fcn.sh\nDone: runs\n")
        got = self.mode_problems()
        self.assertEqual(len(got), 1)
        self.assertIn('--mode "tools/r\u00fcn.sh 644"', got[0])

    def test_tracked_file_without_shebang_gives_nothing(self):
        self.track("tools/notes.txt", "plain text\n")
        self.task("Predicted paths: tools/notes.txt\nDone: notes\n")
        self.assertEqual(self.mode_problems(), [])


class ConstDriftTest(_StageTest):
    def test_done_value_that_differs_from_the_repo_is_an_error(self):
        self.track("config.py", 'LIMIT = "old"\n')
        self.task("Predicted paths: config.py\nDone: LIMIT='new' is set\n")
        got = self.drift_problems()
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith("const-drift: task-1:"))
        self.assertIn("config.py", got[0])
        self.assertIn("LIMIT='old'", got[0])
        self.assertIn("LIMIT='new'", got[0])

    def test_annotated_constant_is_read(self):
        self.track("config.py", 'LIMIT: str = "old"\n')
        self.task("Predicted paths: config.py\nDone: LIMIT='new' is set\n")
        got = self.drift_problems()
        self.assertEqual(len(got), 1)
        self.assertIn("LIMIT='old'", got[0])

    def test_template_lines_do_not_quote_the_old_value(self):
        self.track("config.py", 'LIMIT = "3"\n')
        self.task("Predicted paths: config.py\nDone: LIMIT='100' is set\nturns <= 3\nReply in 3 lines: files changed, test result, ESCALATE.\n")
        self.assertEqual(len(self.drift_problems()), 1)

    def test_same_value_is_a_decoy_and_gives_nothing(self):
        self.track("config.py", 'LIMIT = "same"\n')
        self.task("Predicted paths: config.py\nDone: LIMIT='same' is set\n")
        self.assertEqual(self.drift_problems(), [])

    def test_task_quoting_the_old_value_gives_nothing(self):
        self.track("config.py", 'LIMIT = "old"\n')
        self.task("Predicted paths: config.py\nGoal: move LIMIT from old\nDone: LIMIT='new' is set\n")
        self.assertEqual(self.drift_problems(), [])

    def test_old_value_that_is_a_prefix_of_the_new_one_is_an_error(self):
        self.track("config.py", 'LIMIT = "10"\n')
        self.task("Predicted paths: config.py\nDone: LIMIT='100' is set\n")
        got = self.drift_problems()
        self.assertEqual(len(got), 1)
        self.assertIn("LIMIT='10'", got[0])

    def test_old_value_inside_another_word_is_an_error(self):
        self.track("config.py", 'LIMIT = "on"\n')
        self.task("Predicted paths: config.py\nDone: LIMIT='off' is set\n")
        got = self.drift_problems()
        self.assertEqual(len(got), 1)
        self.assertIn("LIMIT='on'", got[0])

    def test_old_value_as_a_whole_token_in_the_task_gives_nothing(self):
        self.track("config.py", 'LIMIT = "10"\n')
        self.task("Predicted paths: config.py\nGoal: raise 10 to the new cap\nDone: LIMIT='100' is set\n")
        self.assertEqual(self.drift_problems(), [])

    def test_empty_old_value_needs_a_quoted_empty_string_in_the_task(self):
        self.track("config.py", 'LIMIT = ""\n')
        self.task("Predicted paths: config.py\nDone: LIMIT='x' is set\n")
        self.assertEqual(len(self.drift_problems()), 1)
        self.task("Predicted paths: config.py\nGoal: LIMIT is empty now, `\"\"`\nDone: LIMIT='x' is set\n")
        self.assertEqual(self.drift_problems(), [])

    def test_done_assignment_on_a_continuation_line_is_read(self):
        self.track("config.py", 'LIMIT = "old"\n')
        self.task("Predicted paths: config.py\nDone: Scope: x.\nC2: LIMIT='new' is set\nturns <= 4\n")
        got = self.drift_problems()
        self.assertEqual(len(got), 1)
        self.assertIn("LIMIT='new'", got[0])

    def test_no_assignment_in_the_repo_gives_nothing(self):
        self.track("other.py", 'OTHER = "x"\n')
        self.task("Predicted paths: other.py\nDone: LIMIT='new' is set\n")
        self.assertEqual(self.drift_problems(), [])

    def test_local_assignment_inside_a_function_gives_nothing(self):
        self.track("config.py", 'def f():\n    LIMIT = "old"\n    return LIMIT\n')
        self.task("Predicted paths: config.py\nDone: LIMIT='new' is set\n")
        self.assertEqual(self.drift_problems(), [])

    def test_same_constant_in_a_file_the_task_does_not_predict_gives_nothing(self):
        self.track("config.py", 'LIMIT = "old"\n')
        self.track("other.py", 'LIMIT = "zeta"\n')
        self.task("Predicted paths: other.py\nDone: LIMIT='new' is set\n")
        got = self.drift_problems()
        self.assertEqual(len(got), 1)
        self.assertIn("other.py", got[0])
        self.assertNotIn("config.py", got[0])
        self.assertIn("LIMIT='zeta'", got[0])

    def test_constant_in_a_predicted_folder_is_read(self):
        self.track("pkg/config.py", 'LIMIT = "old"\n')
        self.task("Predicted paths: pkg\nDone: LIMIT='new' is set\n")
        got = self.drift_problems()
        self.assertEqual(len(got), 1)
        self.assertIn("pkg/config.py", got[0])

    def test_unparsable_python_file_is_skipped(self):
        self.track("broken.py", "LIMIT = (\n")
        self.task("Predicted paths: broken.py\nDone: LIMIT='new' is set\n")
        self.assertEqual(self.drift_problems(), [])


class NotARepoTest(_StageTest):
    def test_folder_that_is_not_git_gives_no_problem(self):
        plain = os.path.join(self.d, "plain")
        _write(os.path.join(plain, "tools/run.sh"), "#!/bin/sh\n")
        _write(os.path.join(plain, "config.py"), 'LIMIT = "old"\n')
        self.task("Predicted paths: tools/run.sh, config.py\nDone: LIMIT='new' is set\n")
        tracked = plan_check_repo.tracked_files(plain)
        self.assertIsNone(tracked)
        self.assertEqual(plan_check_repo.mode_644_problems(self.d, self.ents, plain, tracked), [])
        self.assertEqual(plan_check_repo.const_drift_problems(self.d, self.ents, plain, tracked), [])


class StageRegistrationTest(_StageTest):
    def test_check_stage_reports_both_repo_kinds(self):
        self.track("tools/run.sh", "#!/bin/sh\necho hi\n")
        self.track("config.py", 'LIMIT = "old"\n')
        stage = os.path.join(self.d, ".work", "S")
        self.assertEqual(cli_plan.main(["stage-init", "--stage", "S", "--goal", "g", "--dir", self.d]), 0)
        self.assertEqual(
            cli_plan.main(
                [
                    "task",
                    "--stage",
                    "S",
                    "--id",
                    "1",
                    "--title",
                    "t1",
                    "--paths",
                    "tools/run.sh,config.py",
                    "--test",
                    "true",
                    "--done",
                    "LIMIT='new' is set",
                    "--dir",
                    self.d,
                ]
            ),
            0,
        )
        probs = plan_check_stage.check_stage(stage, self.repo)[1]
        self.assertTrue([p for p in probs if p.startswith("mode-644:")], probs)
        self.assertTrue([p for p in probs if p.startswith("const-drift:")], probs)


if __name__ == "__main__":
    unittest.main()
