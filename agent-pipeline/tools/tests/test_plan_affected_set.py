"""plan_affected_set: the `Affected tests:` line of a task must list every test file that imports a module of its Predicted paths (the list affected.py prints)."""

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_affected_set, plan_check
from pipeline.configuration.pipeline_src import PIPELINE_SRC_DIR
from tests.support.project import set_source_root
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"
PREDICTED = "agent-pipeline/tools/pipeline/plan_widget.py"
IMPORTER = "from pipeline import plan_widget\n"
PLAIN = "def test_plain():\n    assert True\n"


class AffectedSetTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        set_source_root(self.repo)
        self.d = tracked_mkdtemp()
        self.tests = Path(self.repo, PIPELINE_SRC_DIR, "tools", "tests")
        self.tests.mkdir(parents=True)
        # 31 test files; the first 7 import the predicted module, the rest do not
        self.importers = [f"test_widget_{i:02d}.py" for i in range(7)]
        for name in self.importers:
            Path(self.tests, name).write_text(IMPORTER + PLAIN, encoding="utf-8")
        for i in range(7, 31):
            Path(self.tests, f"test_other_{i:02d}.py").write_text(PLAIN, encoding="utf-8")

    def task(self, affected):
        text = f"Predicted paths: {PREDICTED}\nAffected tests: {affected}\n"
        Path(self.d, TID + ".md").write_text(text, encoding="utf-8")
        return plan_affected_set.check_affected_set(self.d, TID, self.repo)

    def test_expected_tests_lists_the_seven_importers(self):
        self.assertEqual(plan_affected_set.expected_tests(self.repo, [PREDICTED]), self.importers)

    def test_short_list_warns_and_names_each_missing_file(self):
        probs = self.task(",".join(self.importers[:4]))
        self.assertEqual(len(probs), 1)
        for name in self.importers[4:]:
            self.assertIn(name, probs[0])
        for name in self.importers[:4]:
            self.assertNotIn(name, probs[0])

    def test_equal_list_is_clean(self):
        self.assertEqual(plan_affected_set.expected_tests(self.repo, [PREDICTED]), self.importers)
        self.assertEqual(self.task(",".join(self.importers)), [])

    def test_bare_or_full_names_both_count_as_listed(self):
        names = [f"tests/{n}" for n in self.importers]
        self.assertEqual(self.task(",".join(names)), [])

    def test_task_without_code_path_gives_nothing(self):
        Path(self.d, TID + ".md").write_text("Predicted paths: docs/notes.md\nAffected tests: none\n", encoding="utf-8")
        self.assertEqual(plan_affected_set.check_affected_set(self.d, TID, self.repo), [])

    def sub_folder_importer(self):
        Path(self.tests, "sub").mkdir()
        Path(self.tests, "sub", "test_deep_widget.py").write_text(IMPORTER + PLAIN, encoding="utf-8")

    def flat_runner(self):
        Path(self.repo, "pipeline.json").write_text(json.dumps({"affected_test_cmd": "scripts/dev.sh test {files}"}), encoding="utf-8")
        set_source_root(self.repo)

    def test_pytest_runner_expects_the_sub_folder_importer(self):
        self.sub_folder_importer()
        self.assertEqual(plan_affected_set.expected_tests(self.repo, [PREDICTED]), sorted([*self.importers, "sub/test_deep_widget.py"]))

    def test_flat_runner_does_not_expect_the_sub_folder_importer(self):
        self.sub_folder_importer()
        self.flat_runner()
        self.assertEqual(plan_affected_set.expected_tests(self.repo, [PREDICTED]), self.importers)

    def test_flat_runner_rejects_a_listed_sub_folder_test(self):
        self.sub_folder_importer()
        self.flat_runner()
        probs = self.task(",".join([*self.importers, "sub/test_deep_widget.py"]))
        self.assertEqual(len(probs), 1)
        self.assertTrue(probs[0].startswith("affected-entry: task-1:"))
        self.assertIn("sub/test_deep_widget.py", probs[0])

    def test_missing_markup_snapshot_test_message_names_the_snapshot_rule(self):
        subprocess.run(["git", "-C", self.repo, "init", "-q"], check=True)
        Path(self.repo, "web").mkdir()
        Path(self.tests, "test_card_snapshot.py").write_text("expect(render()).toMatchSnapshot('card.html')\n", encoding="utf-8")
        subprocess.run(["git", "-C", self.repo, "add", "-A"], check=True)
        Path(self.d, TID + ".md").write_text("Predicted paths: web/card.html\nAffected tests: none\n", encoding="utf-8")
        probs = plan_affected_set.check_affected_set(self.d, TID, self.repo)
        self.assertEqual(len(probs), 1)
        self.assertIn("test_card_snapshot.py", probs[0])
        self.assertIn("imports a module of its Predicted paths or snapshots one of its markup files", probs[0])

    def test_check_is_a_warning_under_errors_of(self):
        self.task(",".join(self.importers[:4]))
        probs = plan_affected_set.check_affected_set(self.d, TID, self.repo)
        self.assertEqual(len(probs), 1)
        self.assertEqual(plan_check.errors_of(probs), [])


if __name__ == "__main__":
    unittest.main()
