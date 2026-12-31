"""The four agent files (architect, dev, reviewer, scout) each carry the Bash rule line; dev.md also carries the permanent rules its brief leaves out."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

AGENTS_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "agents"))
PRACTICES_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "practices"))
BASH_PHRASES = [
    "One Bash command per call",
    "`git -C <dir>` never `cd <dir>`",
    "No `;`, `&&`, `|` chains outside the qrun form",
]
DEV_PHRASES = [
    "A BLOCKED on a tooling failure names the cause",
    "Bash call that hits the agent tool timeout is never a reason to report BLOCKED",
    "Predicted paths are a prediction, not a limit",
    "edit only paths relative to it or absolute paths under it, never a path into the main checkout",
    "reply `BLOCKED: <gate>: <test>`",
    "when the Done line asks a mutation or you change a test file, name the mutation in the report as `mutation: <what was changed>`",
    "Cite code by symbol in anything you write, not `path:line`",
    "never revert a correct fix to fit the scope",
    "Do not run the full suite or a full gate: the driver runs them after you report",
]


SYMBOL_SENTENCE = "Cite config and doc files by symbol or heading, never `file:line`; code files keep `file:line`."
SYMBOL_SENTENCES = dict.fromkeys(("arch-auditor.md", "sec-auditor.md", "freshness-auditor.md"), SYMBOL_SENTENCE)
SYMBOL_SENTENCES["docs-writer.md"] = "Never write a line number into a doc: cite code by symbol, docs by heading."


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
    def test_dev_points_to_bash_rules_and_bash_file_states_them(self):
        self.assertIn("practices/bash.md", _read("dev.md"))
        bash_text = _read_practice("bash.md").lower()  # the Agent run rules line starts lower-case
        dev_bash_phrases = [p.lower() for p in BASH_PHRASES]
        self.assertEqual(missing_phrases(bash_text, dev_bash_phrases), [])

    def test_dev_file_states_the_permanent_rules_the_brief_leaves_out(self):
        self.assertEqual(missing_phrases(_read("dev.md"), DEV_PHRASES), [])

    def test_dev_and_architect_state_baseline_rules(self):
        dev_sentence = "A baseline-file line (knip-style) for a new module that the plan leaves unmounted is allowed, never a BLOCKED."
        architect_sentence = "Each new-module task gets its own baseline line plus a mounting task that removes it"
        self.assertIn(dev_sentence, _read("dev.md"))
        self.assertIn(architect_sentence, _read("architect.md"))
        self.assertIn("count line in a baseline is pinned without an exact number", _read("architect.md"))

    def test_architect_states_coverage_test_rule(self):
        coverage_sentence = (
            "a task whose test needs coverage (`ptest --cov` or `--cov-xml`) gets a Test line on the project's runner that takes the coverage flags"
        )
        self.assertIn(coverage_sentence, _read(os.path.join("architect", "rare-rules.md")))

    def test_auditors_and_docs_writer_state_the_symbol_rule(self):
        for name, sentence in SYMBOL_SENTENCES.items():
            with self.subTest(agent=name):
                self.assertIn(sentence, _read(name))

    def test_checker_reports_file_without_git_c_rule(self):
        text = _read("scout.md")
        broken = text.replace("`git -C <dir>` never `cd <dir>`", "")
        self.assertEqual(missing_phrases(broken, BASH_PHRASES), ["`git -C <dir>` never `cd <dir>`"])


if __name__ == "__main__":
    unittest.main()
