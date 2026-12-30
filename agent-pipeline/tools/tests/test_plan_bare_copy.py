"""plan_bare_copy.bare_copy_problems: `bare-copy:` for a new test that reads repo files without the foreign-repo test listed, and `agent-cap:` for a new agent prompt without the agent caps test listed. Synthetic repo and task folder only."""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.plan_bare_copy import AGENT_CAP_KIND, AGENT_CAP_TEST, BARE_COPY_KIND, FOREIGN_REPO_TEST, bare_copy_problems
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

TID = "task-1"  # one task id for every case; asserts use TID, not a literal
NEW_TEST = "agent-pipeline/tools/tests/test_new_thing.py"  # a test file the task creates (not tracked at HEAD)
NEW_PROMPT = "agent-pipeline/agents/new-agent.md"  # an agent prompt the task creates (not tracked at HEAD)
REPO_READING_TEST = "python3 -I qrun.py -- scripts/dev.sh test"  # a Test line that reads a file only claude-safe has
PLAIN_TEST = "python3 -I qrun.py -- '*test_new_thing.py'"  # a Test line with no repo-file mark


def task_text(tid, predicted, test, done="Done: the new test passes"):
    """-> the text of a task file with the given Predicted paths and Test line."""
    return f"# {tid}: x\nPredicted paths: {', '.join(predicted)}\nTest: {test}\nDone: {done}\n"


class BareCopyProblems(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()
        git(self.repo, "init", "-q", "-b", "main")
        self.put("agent-pipeline/tools/tests/test_old.py", "x = 1\n")
        self.put("agent-pipeline/agents/dev.md", "# dev\n")
        for guard in (FOREIGN_REPO_TEST, AGENT_CAP_TEST):  # the two test files a claude-safe checkout has
            self.put(guard, "x = 1\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")

    def test_a_repo_without_the_two_guard_tests_gets_no_advisory(self):
        ents = self.task([NEW_TEST, NEW_PROMPT], REPO_READING_TEST)
        self.assertEqual([p.split(":")[0] for p in bare_copy_problems(self.d, ents, self.repo)], [BARE_COPY_KIND, AGENT_CAP_KIND])
        git(self.repo, "rm", "-q", FOREIGN_REPO_TEST, AGENT_CAP_TEST)
        git(self.repo, "commit", "-q", "-m", "another project")
        self.assertEqual(bare_copy_problems(self.d, ents, self.repo), [])

    def put(self, rel, text):
        p = Path(self.repo, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")

    def task(self, predicted, test, done="Done: the new test passes"):
        """-> the ents list for one task file written in the task folder."""
        Path(self.d, TID + ".md").write_text(task_text(TID, predicted, test, done), encoding="utf-8")
        return [{"id": TID}]

    def test_new_test_reading_repo_files_without_foreign_repo_test_is_flagged(self):
        ents = self.task([NEW_TEST], REPO_READING_TEST)
        got = bare_copy_problems(self.d, ents, self.repo)
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith(BARE_COPY_KIND + ": " + TID + " "))
        self.assertIn(FOREIGN_REPO_TEST, got[0])

    def test_new_test_reading_repo_files_listing_foreign_repo_test_is_not_flagged(self):
        ents = self.task([NEW_TEST, FOREIGN_REPO_TEST], REPO_READING_TEST)
        self.assertEqual(bare_copy_problems(self.d, ents, self.repo), [])

    def test_prose_goal_with_docs_word_is_not_flagged(self):
        # decoy: the Goal names docs, but the Test and Done read no repo file
        Path(self.d, TID + ".md").write_text(
            f"# {TID}: x\nGoal: update the docs and settings prose\nPredicted paths: {NEW_TEST}\nTest: {PLAIN_TEST}\nDone: the new test passes\n",
            encoding="utf-8",
        )
        self.assertEqual(bare_copy_problems(self.d, [{"id": TID}], self.repo), [])

    def test_existing_test_reading_repo_files_is_not_flagged(self):
        ents = self.task(["agent-pipeline/tools/tests/test_old.py"], REPO_READING_TEST)
        self.assertEqual(bare_copy_problems(self.d, ents, self.repo), [])

    def test_new_agent_prompt_without_agent_caps_test_is_flagged(self):
        ents = self.task([NEW_PROMPT], PLAIN_TEST)
        got = bare_copy_problems(self.d, ents, self.repo)
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith(AGENT_CAP_KIND + ": " + TID + " "))
        self.assertIn(AGENT_CAP_TEST, got[0])

    def test_new_agent_prompt_listing_agent_caps_test_is_not_flagged(self):
        ents = self.task([NEW_PROMPT, AGENT_CAP_TEST], PLAIN_TEST)
        self.assertEqual(bare_copy_problems(self.d, ents, self.repo), [])

    def test_changed_existing_agent_prompt_is_not_flagged(self):
        ents = self.task(["agent-pipeline/agents/dev.md"], PLAIN_TEST)
        self.assertEqual(bare_copy_problems(self.d, ents, self.repo), [])


if __name__ == "__main__":
    unittest.main()
