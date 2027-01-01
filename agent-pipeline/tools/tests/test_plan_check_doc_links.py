"""plan_check_doc_links.check_doc_links: a task that deletes or renames a module still linked from a docs file, with that doc absent from Predicted paths, is a `docs-link:` error naming the doc."""

import json
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check_doc_links
from pipeline.plan_problem import ERROR, Problem
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"
OLD = "src/old_widget.py"
DOC = "docs/guide.md"
OTHER = "src/other_widget.py"


class DocLinksTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()
        Path(self.repo, "pipeline.local.json").write_text(json.dumps({"docs_dir": "docs"}), encoding="utf-8")
        Path(self.repo, "docs").mkdir()
        Path(self.repo, DOC).write_text(f"The widget lives in {OLD} for now.\n", encoding="utf-8")

    def task(self, body):
        Path(self.d, TID + ".md").write_text(body, encoding="utf-8")
        return plan_check_doc_links.check_doc_links(self.d, TID, self.repo)

    def test_delete_of_linked_module_with_doc_unlisted_errors_naming_doc(self):
        probs = self.task(f"# T\nPredicted paths: {OLD}\nGoal: delete `{OLD}`.\n")
        self.assertEqual(len(probs), 1)
        self.assertIn(DOC, probs[0])
        self.assertTrue(probs[0].startswith("docs-link:"))
        self.assertEqual(Problem.parse(probs[0]).level, ERROR)

    def test_a_reference_link_to_the_deleted_module_errors(self):
        Path(self.repo, DOC).write_text("The [widget][w] lives there.\n\n[w]: ../src/old_widget.py\n", encoding="utf-8")
        self.assertEqual(len(self.task(f"# T\nPredicted paths: {OLD}\nGoal: delete `{OLD}`.\n")), 1)

    def test_rename_of_linked_module_errors(self):
        probs = self.task(f"# T\nPredicted paths: {OLD}\nDone: rename {OLD} to src/new.py.\n")
        self.assertEqual(len(probs), 1)
        self.assertIn(DOC, probs[0])

    def test_rename_where_doc_links_only_the_new_name_is_clean(self):
        NEW = "src/new_widget.py"
        Path(self.repo, DOC).write_text(f"The widget lives in {NEW} now.\n", encoding="utf-8")
        probs = self.task(f"# T\nPredicted paths: {OLD}\nDone: rename {OLD} to {NEW}.\n")
        self.assertEqual(probs, [])

    def test_doc_linking_longer_name_with_suffix_is_clean(self):
        Path(self.repo, DOC).write_text(f"Backup kept as {OLD}.bak here.\n", encoding="utf-8")
        probs = self.task(f"# T\nPredicted paths: {OLD}\nGoal: delete `{OLD}`.\n")
        self.assertEqual(probs, [])

    def test_doc_linking_name_at_sentence_end_errors(self):
        Path(self.repo, DOC).write_text(f"The widget lives in {OLD}.\n", encoding="utf-8")
        probs = self.task(f"# T\nPredicted paths: {OLD}\nGoal: delete `{OLD}`.\n")
        self.assertEqual(len(probs), 1)
        self.assertIn(DOC, probs[0])

    def test_doc_linking_dot_slash_path_errors(self):
        Path(self.repo, DOC).write_text(f"The widget lives in ./{OLD} for now.\n", encoding="utf-8")
        probs = self.task(f"# T\nPredicted paths: {OLD}\nGoal: delete `{OLD}`.\n")
        self.assertEqual(len(probs), 1)
        self.assertIn(DOC, probs[0])

    def test_doc_listed_in_predicted_paths_is_clean(self):
        probs = self.task(f"# T\nPredicted paths: {OLD}, {DOC}\nGoal: delete `{OLD}`.\n")
        self.assertEqual(probs, [])

    def test_decoy_editing_unlinked_module_is_clean(self):
        probs = self.task(f"# T\nPredicted paths: {OTHER}\nGoal: delete `{OTHER}`.\n")
        self.assertEqual(probs, [])

    def test_edit_without_remove_verb_is_clean(self):
        probs = self.task(f"# T\nPredicted paths: {OLD}\nGoal: change `{OLD}` to log more.\n")
        self.assertEqual(probs, [])

    def test_docs_dir_absent_on_disk_is_clean(self):
        Path(self.repo, "pipeline.local.json").write_text(json.dumps({"docs_dir": "nodocs"}), encoding="utf-8")
        probs = self.task(f"# T\nPredicted paths: {OLD}\nGoal: delete `{OLD}`.\n")
        self.assertEqual(probs, [])

    def test_relative_markdown_link_from_the_doc_errors(self):
        Path(self.repo, DOC).write_text("See [the widget](../src/old_widget.py#L3).\n", encoding="utf-8")
        probs = self.task(f"# T\nPredicted paths: {OLD}\nGoal: delete `{OLD}`.\n")
        self.assertEqual(len(probs), 1)
        self.assertIn(DOC, probs[0])

    def test_relative_link_to_another_file_of_the_same_name_is_clean(self):
        Path(self.repo, DOC).write_text("See [the widget](src/old_widget.py) under docs.\n".replace("(src", "(../lib/src"), encoding="utf-8")
        self.assertEqual(self.task(f"# T\nPredicted paths: {OLD}\nGoal: delete `{OLD}`.\n"), [])

    def test_link_in_the_readme_errors(self):
        Path(self.repo, DOC).write_text("nothing\n", encoding="utf-8")
        Path(self.repo, "README.md").write_text(f"[widget]({OLD})\n", encoding="utf-8")
        probs = self.task(f"# T\nPredicted paths: {OLD}\nGoal: delete `{OLD}`.\n")
        self.assertEqual(len(probs), 1)
        self.assertIn("README.md", probs[0])


if __name__ == "__main__":
    unittest.main()
