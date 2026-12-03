"""The four agent files (architect, dev, reviewer, scout) each carry the Bash rule line; dev.md also carries the tooling-BLOCKED and CCN rules."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

AGENTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "agents"))
# dev.md points to practices/bash.md for the Bash rules (one owner); the other agents state them in the file.
AGENT_FILES = ["architect.md", "reviewer.md", "scout.md"]
PRACTICES_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "practices"))
BASH_PHRASES = [
    "One Bash command per call",
    "`git -C <dir>` never `cd <dir>`",
    "No `;`, `&&`, `|` chains outside the qrun form",
    "Model set on every Agent call",
]
DEV_PHRASES = [
    "A BLOCKED on a tooling failure names the cause",
    "A fix task with a CCN goal never runs cs-audit",
]


RERUN_SENTENCE = "On a re-run, report in the main section only findings in files the fix commits touched; findings in other files go in a separate non-blocking section, the Older findings section headed exactly `## Older tracked files (not blocking)`."
SYMBOL_SENTENCE = "Cite config and doc files by symbol or heading, never `file:line`; code files keep `file:line`."
AUDITOR_AND_DOCS_FILES = ["arch-auditor.md", "sec-auditor.md", "freshness-auditor.md", "docs-writer.md"]


def missing_phrases(text, phrases):
    """The PHRASES that TEXT lacks; empty when the text carries all of them."""
    return [p for p in phrases if p not in text]


def _read(name):
    with open(os.path.join(AGENTS_DIR, name), encoding="utf-8") as f:
        return f.read()


def _read_practice(name):
    with open(os.path.join(PRACTICES_DIR, name), encoding="utf-8") as f:
        return f.read()


class AgentFilesTest(unittest.TestCase):
    def test_every_agent_file_states_every_bash_rule(self):
        for name in AGENT_FILES:
            with self.subTest(agent=name):
                self.assertEqual(missing_phrases(_read(name), BASH_PHRASES), [])

    def test_dev_points_to_bash_rules_and_bash_file_states_them(self):
        self.assertIn("practices/bash.md", _read("dev.md"))
        bash_text = _read_practice("bash.md").lower()  # the Agent run rules line starts lower-case
        # dev has no Agent tool, so the "Model set on every Agent call" phrase is not a dev rule
        dev_bash_phrases = [p.lower() for p in BASH_PHRASES if "Model set" not in p]
        self.assertEqual(missing_phrases(bash_text, dev_bash_phrases), [])

    def test_dev_file_states_tooling_block_and_ccn_rules(self):
        self.assertEqual(missing_phrases(_read("dev.md"), DEV_PHRASES), [])

    def test_dev_and_architect_state_baseline_rules(self):
        dev_sentence = "A baseline-file line (knip-style) for a new module that the plan leaves unmounted is allowed, never a BLOCKED."
        architect_sentence = "Each new-module task gets its own baseline line plus a mounting task that removes it"
        self.assertIn(dev_sentence, _read("dev.md"))
        self.assertIn(architect_sentence, _read("architect.md"))
        self.assertIn("count line in a baseline is pinned without an exact number", _read("architect.md"))

    def test_architect_states_coverage_test_rule(self):
        coverage_sentence = "a task whose test needs coverage (`ptest --cov` or `--cov-xml`) gets `Test: scripts/dev.sh pytest -q <path>`"
        self.assertIn(coverage_sentence, _read(os.path.join("architect", "rare-rules.md")))

    def test_auditors_and_docs_writer_state_rerun_and_symbol_rules(self):
        for name in AUDITOR_AND_DOCS_FILES:
            with self.subTest(agent=name):
                self.assertEqual(missing_phrases(_read(name), [RERUN_SENTENCE, SYMBOL_SENTENCE]), [])

    def test_checker_reports_file_without_git_c_rule(self):
        text = _read("scout.md")
        broken = text.replace("`git -C <dir>` never `cd <dir>`", "")
        self.assertEqual(missing_phrases(broken, BASH_PHRASES), ["`git -C <dir>` never `cd <dir>`"])


if __name__ == "__main__":
    unittest.main()
