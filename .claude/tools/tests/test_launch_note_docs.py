import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
LAUNCH_DOCS = (
    os.path.join(REPO, ".claude", "practices", "lead-rules.md"),
    os.path.join(REPO, "docs", "modules", "scripts.md"),
)


class LaunchNoteDocsTest(unittest.TestCase):
    def test_both_docs_say_run_in_background_never_plain_amp(self):
        for path in LAUNCH_DOCS:
            with self.subTest(doc=os.path.relpath(path, REPO)), open(path, encoding="utf-8") as f:
                text = f.read()
            self.assertIn("run_in_background", text)
            self.assertIn("never a plain `&`", text)


if __name__ == "__main__":
    unittest.main()
