"""pipeline.pr_findings_brief: the findings brief of a fix-plan round, one block per alert with the rule help and the enclosing symbol."""

import os
import sys
import tempfile
import unittest

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS_DIR)
from pipeline import pr_findings_brief
from pipeline.configuration import WORK_DIR
from pipeline.pr_findings import Alert

SOURCE = "import os\n\n\ndef first():\n    return 1\n\n\nclass Box:\n    def put(self):\n        return 2\n"


def _alerts(src_path):
    return [
        Alert("code", 1, "py/sql", "error", src_path, 10, "tainted query", "Avoid SQL built from input", "u1"),
        Alert("dependabot", None, "CVE-1", "high", "requirements.txt", None, "old lib", "Upgrade the lib", "u2"),
    ]


class WriteBriefTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.src = os.path.join(self.dir, "app.py")
        with open(self.src, "w", encoding="utf-8") as f:
            f.write(SOURCE)

    def _write(self):
        """-> (path, text) of the brief write_brief writes for the two alerts; each test calls the code itself."""
        path = pr_findings_brief.write_brief(self.dir, "pr-findings", _alerts(self.src), 2)
        with open(path, encoding="utf-8") as f:
            return path, f.read()

    def test_path_and_header(self):
        path, text = self._write()
        self.assertEqual(path, os.path.join(self.dir, WORK_DIR, "pr-findings", "reports", "pr-findings-2.md"))
        self.assertTrue(os.path.isfile(path))
        self.assertIn("real new findings of this PR", text.splitlines()[2])
        self.assertIn("must be fixed by a task", text.splitlines()[2])

    def test_green_ci_brief_has_no_failing_ci_section(self):
        _, text = self._write()
        self.assertEqual(
            text,
            "\n".join(
                [
                    "# PR findings of stage pr-findings, round 2",
                    "",
                    pr_findings_brief.BRIEF_HEADER,
                    "",
                    "## py/sql (error)",
                    f"- path: {self.src}:10",
                    "- symbol: put",
                    "- message: tainted query",
                    "- rule help: Avoid SQL built from input",
                    "",
                    "## CVE-1 (high)",
                    "- path: requirements.txt",
                    "- symbol: unknown",
                    "- message: old lib",
                    "- rule help: Upgrade the lib",
                    "",
                ]
            ),
        )

    def test_red_ci_text_goes_in_a_failing_ci_section_before_the_alerts(self):
        path = pr_findings_brief.write_brief(self.dir, "pr-findings", _alerts(self.src), 2, "CI red on b at sha: pytest, failed tests: test_x")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("## Failing CI\n" + pr_findings_brief.CI_SECTION_NOTE + "\nCI red on b at sha: pytest, failed tests: test_x\n", text)
        self.assertLess(text.index("## Failing CI"), text.index("## py/sql (error)"))

    def test_block_holds_rule_severity_path_symbol_message_and_help(self):
        _, text = self._write()
        self.assertIn("## py/sql (error)", text)
        self.assertIn(f"- path: {self.src}:10", text)
        self.assertIn("- symbol: put", text)
        self.assertIn("- message: tainted query", text)
        self.assertIn("- rule help: Avoid SQL built from input", text)

    def test_second_alert_without_line_or_python_source_is_unknown(self):
        _, text = self._write()
        self.assertIn("## CVE-1 (high)", text)
        self.assertIn("- path: requirements.txt\n- symbol: unknown", text)
        self.assertIn("- rule help: Upgrade the lib", text)

    def test_symbol_of_a_top_level_def(self):
        self.assertEqual(pr_findings_brief._enclosing_symbol(self.dir, "app.py", 4), "first")

    def test_relative_path_resolves_against_root_from_any_cwd(self):
        other = tempfile.TemporaryDirectory()
        self.addCleanup(other.cleanup)
        old = os.getcwd()
        self.addCleanup(os.chdir, old)
        os.chdir(other.name)
        self.assertEqual(pr_findings_brief._enclosing_symbol(self.dir, "app.py", 10), "put")

    def test_unreadable_source_is_unknown(self):
        self.assertEqual(pr_findings_brief._enclosing_symbol(self.dir, "none.py", 1), "unknown")


if __name__ == "__main__":
    unittest.main()
