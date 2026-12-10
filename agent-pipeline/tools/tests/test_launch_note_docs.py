import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from repo_layout import pipeline_src

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
PIPELINE_SRC = str(pipeline_src())
LAUNCH_DOCS = (
    os.path.join(PIPELINE_SRC, "practices", "lead-rules.md"),
    os.path.join(REPO, "docs", "modules", "scripts.md"),
)
DRIVER_DOCS = (
    os.path.join(PIPELINE_SRC, "practices", "lead-rules.md"),
    os.path.join(PIPELINE_SRC, "practices", "driver-runbook.md"),
    os.path.join(PIPELINE_SRC, "ORCHESTRATOR.md"),
    os.path.join(PIPELINE_SRC, "commands", "run-feature.md"),
)
# A driver command, then a single pipe (not `||`) on the same line, then a filter.
PIPED_DRIVER = re.compile(r"(cs-wave run|cs-plan run|pipeline_auto\.py)[^|\n]*(?<!\|)\|(?!\|)\s*(tail|head|grep|cut)\b")


def piped_driver_lines(text):
    return [line for line in text.splitlines() if PIPED_DRIVER.search(line)]


class LaunchNoteDocsTest(unittest.TestCase):
    def test_both_docs_say_run_in_background_never_plain_amp(self):
        for path in LAUNCH_DOCS:
            with self.subTest(doc=os.path.relpath(path, REPO)), open(path, encoding="utf-8") as f:
                text = f.read()
            self.assertIn("run_in_background", text)
            self.assertIn("never a plain `&`", text)

    def test_driver_docs_have_no_piped_driver_example(self):
        for path in DRIVER_DOCS:
            with self.subTest(doc=os.path.relpath(path, REPO)), open(path, encoding="utf-8") as f:
                hits = piped_driver_lines(f.read())
            self.assertEqual(hits, [])

    def test_piped_driver_decoy_plain_line_passes(self):
        line = "Start `cs-wave run` plainly in the background, never piped through tail."
        self.assertEqual(piped_driver_lines(line), [])

    def test_piped_driver_decoy_piped_example_fails(self):
        line = "cs-wave run --stage s1 | tail -5"
        self.assertEqual(piped_driver_lines(line), [line])


if __name__ == "__main__":
    unittest.main()
