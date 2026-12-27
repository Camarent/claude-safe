"""Agent files follow the docs practice: devs and reviewers never edit docs, nothing points at the generated index, scout and docs-writer locate code with lp nav."""

import os
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
# tools dir must be on sys.path before the import below
from pipeline.plan_files import TASK_TYPES

AGENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "agents")
FIVE = ("dev.md", "reviewer.md", "architect.md", "docs-writer.md", "scout.md")
PIPELINE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..")
PLAN_DOCS = (
    "practices/driver-runbook.md",
    "practices/lead-rules.md",
    "practices/branches.md",
    "commands/run-feature.md",
    "skills/prepare-repo/SKILL.md",
    "ORCHESTRATOR.md",
)
# A task wave or a wave step name. Code identifiers and tool names (`cs-wave`, `merge_wave.py`, `wave.py`) are not matched.
WAVE_WORD = re.compile(r"(?<![-_\w./])[Ww]aves?\b(?!\.py)|merge-w|fix-gate-w|merge-fix-w|--close-wave|--wave\b")
OLD_FORM = re.compile(r"\bold\b", re.IGNORECASE)  # a line that says it is about old-form plans or stages may keep the wave words


def read(name):
    with open(os.path.join(AGENTS, name), encoding="utf-8") as f:
        return f.read()


class AgentDocsRule(unittest.TestCase):
    def test_dev_and_reviewer_never_edit_docs(self):
        for name in ("dev.md", "reviewer.md"):
            text = read(name)
            self.assertIn("never write docs prose; the final-docs step does", text, name)
            self.assertIn("docs file a gate forces", text, name)

    def test_dev_and_reviewer_cite_code_by_symbol(self):
        for name in ("dev.md", "reviewer.md"):
            self.assertIn("Cite code by symbol in anything you write", read(name), name)

    def test_architect_docs_task_lists_docs_only(self):
        text = read("architect.md")
        self.assertIn("A docs task lists docs files only in `Predicted paths:`", text)
        self.assertNotIn("Exception: `docs/INDEX.md`", text)

    def test_architect_webtest_only_runs_existing_flow(self):
        self.assertIn("writes only its report", read("architect.md"))

    def test_planning_lists_every_task_type(self):
        text = read(os.path.join("..", "practices", "planning.md"))
        for task_type in TASK_TYPES:
            self.assertIn(f"- `{task_type}`:", text, task_type)

    def test_scout_and_docs_writer_locate_code_with_lp_nav(self):
        for name in ("scout.md", "docs-writer.md"):
            text = read(name)
            self.assertIn("lp nav outline FILE", text, name)
            self.assertIn("lp nav symbols NAME", text, name)

    def test_plan_docs_speak_of_batches_not_waves(self):
        hits = []
        for rel in PLAN_DOCS:
            with open(os.path.join(PIPELINE, rel), encoding="utf-8") as f:
                for line in f:
                    if WAVE_WORD.search(line) and not OLD_FORM.search(line):
                        hits.append(f"{rel}: {line.strip()}")
        self.assertEqual(hits, [])

    def test_no_agent_file_mentions_the_index(self):
        for name in FIVE:
            self.assertNotIn("INDEX.md", read(name), name)


if __name__ == "__main__":
    unittest.main()
