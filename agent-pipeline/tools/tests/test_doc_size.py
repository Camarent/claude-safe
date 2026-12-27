"""Tracked docs stay short and linked: every markdown file under docs and the root readme is at most DOC_MAX_BYTES, has no broken link, and the pipeline module page holds only its module list."""

import os
import subprocess
import sys
import unittest
from pathlib import Path

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS))
sys.path.insert(0, TESTS)
import docs_links
from repo_layout import repo_root
from tests.support.tmpdirs import tracked_mkdtemp

REPO = repo_root(__file__)
DOC_MAX_BYTES = 30000
PIPELINE_DOC = Path("docs", "modules", "pipeline.md")
PIPELINE_HEADINGS = ["# pipeline", "## Plan forms", "## Split tool modules"]
EDITED_TEXT = [
    "agent-pipeline/ORCHESTRATOR.md",
    "agent-pipeline/practices/providers.md",
    "agent-pipeline/practices/lead-rules.md",
    "agent-pipeline/agents/docs-writer.md",
    "docs/modules/pr-gates.md",
    "pyproject.toml",
    "CLAUDE.md",
]
DOCS_WRITER = Path("agent-pipeline", "agents", "docs-writer.md")
NO_DECISION_LOG_RULE = "- Never create a decision log or history sections; the pipeline module page stays a module list, one line per module."


def tracked_markdown(repo):
    """Return the tracked markdown files under docs and the root README.md, as Paths under repo."""
    out = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "--", "docs", "README.md"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return [Path(repo, line) for line in out.splitlines() if line.endswith(".md")]


def oversize(paths):
    """Return one message per file whose size is above DOC_MAX_BYTES."""
    return [f"{p}: {p.stat().st_size} bytes > {DOC_MAX_BYTES}" for p in paths if p.stat().st_size > DOC_MAX_BYTES]


def headings(path):
    """Return the heading lines of a markdown file."""
    return [line for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("#")]


class DocSizeTest(unittest.TestCase):
    def test_tracked_markdown_is_at_most_the_cap(self):
        self.assertEqual(oversize(tracked_markdown(REPO)), [])

    def test_decision_log_is_gone(self):
        self.assertFalse(Path(REPO, "docs", "decisions.md").exists())
        out = subprocess.run(
            ["git", "-C", str(REPO), "grep", "-l", "decisions.md", "--", "."],
            capture_output=True,
            text=True,
            check=False,
        ).stdout
        allowed = ("CHANGELOG.md", "agent-pipeline/tools/tests/")
        named = [rel for rel in out.splitlines() if not rel.startswith(allowed)]
        self.assertEqual(named, [])

    def test_tracked_markdown_has_no_broken_link(self):
        problems = [msg for doc in tracked_markdown(REPO) for msg in docs_links.problems(doc)]
        self.assertEqual(problems, [])

    def test_pipeline_doc_holds_only_the_list_heading(self):
        self.assertEqual(headings(Path(REPO, PIPELINE_DOC)), PIPELINE_HEADINGS)

    def test_planted_oversize_file_fails_the_cap(self):
        root = tracked_mkdtemp()
        planted = Path(root, "big.md")
        planted.write_text("x" * (DOC_MAX_BYTES + 1), encoding="utf-8")
        self.assertEqual(len(oversize([planted])), 1)

    def test_planted_broken_link_fails_the_checker(self):
        root = tracked_mkdtemp()
        planted = Path(root, "broken.md")
        planted.write_text("See [gone](missing.md).\n", encoding="utf-8")
        self.assertEqual(len(docs_links.problems(planted)), 1)

    def test_edited_text_does_not_name_the_decision_log(self):
        named = [rel for rel in EDITED_TEXT if "decisions.md" in Path(REPO, rel).read_text(encoding="utf-8")]
        self.assertEqual(named, [])

    def test_docs_writer_forbids_a_decision_log(self):
        self.assertIn(NO_DECISION_LOG_RULE, Path(REPO, DOCS_WRITER).read_text(encoding="utf-8").splitlines())


if __name__ == "__main__":
    unittest.main()
