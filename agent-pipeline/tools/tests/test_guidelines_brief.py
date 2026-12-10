"""guidelines.served picks base.md plus the <lang>.md of the predicted paths; pipeline.json `guidelines` overrides the file names; the dev and review briefs name them."""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs
from pipeline.configuration import GUIDELINES_DIR
from pipeline.guidelines import served

TASK_ID = "t1"


def _names(files):
    return [os.path.basename(f) for f in files]


class ServedTest(unittest.TestCase):
    def test_python_and_rust_paths_name_their_files(self):
        self.assertEqual(_names(served(["a/x.py", "src/lib.rs"])), ["base.md", "python.md", "rust.md"])

    def test_docs_only_paths_name_no_language_file(self):
        self.assertEqual(_names(served(["docs/README.md", "notes.md"])), ["base.md"])

    def test_paths_are_full_paths_under_guidelines_dir(self):
        self.assertEqual(served(["x.py"]), [os.path.join(GUIDELINES_DIR, "base.md"), os.path.join(GUIDELINES_DIR, "python.md")])

    def test_overrides_replace_the_language_file_name(self):
        files = served(["x.py", "y.rs"], overrides={"python": "py-style.md"})
        self.assertEqual(_names(files), ["base.md", "py-style.md", "rust.md"])


class _Run:
    def __init__(self, stage, d):
        self.stage = stage
        self.dir = d


class GuidelinesBriefTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="guidelines-brief-")
        self.addCleanup(tmp.cleanup)
        self.root = os.path.abspath(tmp.name)

    def _prompt(self, task_text, role, pipeline_json=None):
        t = os.path.join(self.root, ".work", "s", TASK_ID + ".md")
        os.makedirs(os.path.dirname(t), exist_ok=True)
        with open(t, "w", encoding="utf-8") as f:
            f.write(task_text)
        if pipeline_json is not None:
            with open(os.path.join(self.root, "pipeline.json"), "w", encoding="utf-8") as f:
                json.dump(pipeline_json, f)
        wt = os.path.join(self.root, ".wt", "s", TASK_ID, "repo")
        info = {"branch": "job/s-" + TASK_ID, "repos": {"repo": wt}, "base": "dev"}
        with mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"}), mock.patch("pipeline.briefs.job_info", return_value=info):
            return briefs.prompt_for(_Run("s", self.root), {"id": TASK_ID}, role, None, "x1")

    def test_dev_brief_names_the_guideline_files(self):
        prompt = self._prompt("Predicted paths: `a/x.py`, `src/lib.rs`\nGoal: g\nTest: true\n", "dev")
        self.assertIn(os.path.join(GUIDELINES_DIR, "python.md"), prompt)
        self.assertIn(os.path.join(GUIDELINES_DIR, "rust.md"), prompt)
        self.assertIn(os.path.join(GUIDELINES_DIR, "base.md"), prompt)

    def test_review_brief_names_the_guideline_files(self):
        prompt = self._prompt("Predicted paths: `a/x.py`\nGoal: g\nTest: true\n", "reviewer")
        self.assertIn(os.path.join(GUIDELINES_DIR, "python.md"), prompt)

    def test_pipeline_json_guidelines_key_overrides_the_name(self):
        prompt = self._prompt("Predicted paths: `a/x.py`\nGoal: g\nTest: true\n", "dev", {"guidelines": {"python": "py-style.md"}})
        self.assertIn(os.path.join(GUIDELINES_DIR, "py-style.md"), prompt)
        self.assertNotIn(os.path.join(GUIDELINES_DIR, "python.md"), prompt)


if __name__ == "__main__":
    unittest.main()
