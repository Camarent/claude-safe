"""CHANGELOG entry text of a release: the pr-title texts of the released work (task lists).

Never commit subjects; internal batch names removed; no usable text blocks."""

import datetime
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base, pr_release
from pipeline import release_changelog as rc
from pipeline.configuration import PUBLIC_HOME_PREFIX

DAY = datetime.date(2026, 12, 26)
CHANGELOG = "# Changelog\n\n## [0.1.0] - 2026-01-01\n\n- First.\n"
TASK_ID = "task-7"  # fixed task id: the text must not depend on the worktree path


class TextCase(unittest.TestCase):
    """A temp repo with a NEWS.md changelog and a `.work` folder of task lists."""

    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        env = {"HOME": home.name, **{f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}}
        p = mock.patch.dict(os.environ, env)
        p.start()
        self.addCleanup(p.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        self.cfg = {"release": {}, "branch_release": "master", "changelog_file": "NEWS.md"}
        self.w("NEWS.md", CHANGELOG)

    def w(self, name, text):
        path = Path(self.d, name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def tasks(self, stage, *titles):
        self.w(f".work/{stage}/TASKS.md", "".join(f"pr-title: {t}\n" for t in titles))

    def entry(self, stage, version="0.1.1"):
        got = pr_release._changelog_entry(self.d, self.cfg, self.d, stage, version)
        assert got is not None
        return got


class PrTitleText(TextCase):
    def test_c1_section_holds_pr_title_texts_not_commit_subjects(self):
        subprocess.run(["git", "-C", self.d, "init", "-q", "-b", "master"], check=True, capture_output=True)
        subprocess.run(["git", "-C", self.d, "add", "-A"], check=True, capture_output=True)
        subprocess.run(["git", "-C", self.d, "commit", "-qm", "fix: internal subject"], check=True, capture_output=True)
        self.tasks("s", "feat(x): the public text")
        _, text = self.entry("s")
        self.assertIn("- the public text", text)
        self.assertNotIn("internal subject", text)

    def test_c2_feature_with_two_phases_gets_both_texts(self):
        self.tasks("feat/phases/01-a", "feat(a): first phase work")
        self.tasks("feat/phases/02-b", "fix(b): second phase work")
        _, text = self.entry("feat/phases/02-b")
        self.assertIn("- first phase work", text)
        self.assertIn("- second phase work", text)

    def test_c2_feature_task_list_is_read_too(self):
        self.tasks("feat", "docs(f): feature level note")
        self.tasks("feat/phases/01-a", "feat(a): first phase work")
        _, text = self.entry("feat/phases/01-a")
        self.assertIn("- feature level note", text)

    def test_duplicate_texts_appear_once(self):
        self.tasks("feat/phases/01-a", "feat(a): same work")
        self.tasks("feat/phases/02-b", "feat(b): same work")
        _, text = self.entry("feat/phases/02-b")
        self.assertEqual(text.count("- same work"), 1)


class InternalNames(unittest.TestCase):
    """One case each: the batch, later-clear, task, entry and folder names are removed from the text."""

    def section_of(self, title, stage="s"):
        return rc.section([title], "0.1.1", DAY, names=pr_release._stage_names(stage))

    def test_backlog_batch_name_is_removed(self):
        self.assertIn("- stop the crash\n", self.section_of("fix: stop the backlog-auto-20261226-020024 crash"))

    def test_later_clear_folder_name_is_removed(self):
        self.assertIn("- add a note\n", self.section_of("feat: add later-clear-23 a note"))

    def test_task_id_is_removed(self):
        self.assertIn("- close the gap\n", self.section_of(f"fix: close {TASK_ID} the gap"))

    def test_entry_id_in_brackets_is_removed(self):
        self.assertIn("- remove leftover\n", self.section_of("fix: remove (L12) leftover"))

    def test_bare_entry_id_like_word_stays_in_a_generic_project(self):
        self.assertIn("- remove the L2 cap\n", self.section_of("fix: remove the L2 cap"))

    def test_feature_name_in_a_title_stays(self):
        self.assertIn("- add rate-limit to the API\n", self.section_of("feat: add rate-limit to the API", "rate-limit"))

    def test_title_that_is_only_the_feature_word_is_kept(self):
        self.assertIn("- rate-limit\n", self.section_of("fix: rate-limit", "rate-limit"))
        self.assertTrue(rc.has_text(["fix: rate-limit"], ("rate-limit",)))

    def test_stage_path_form_is_removed(self):
        self.assertIn("- wire parts in\n", self.section_of("fix: wire parts in phases/04-public-docs", "feat-x/phases/04-public-docs"))

    def test_stage_name_tag_form_is_removed(self):
        self.assertIn("- wire parts in\n", self.section_of("fix: feat-x: wire parts in", "feat-x"))

    def test_stage_name_in_brackets_is_removed(self):
        self.assertIn("- wire parts in\n", self.section_of("fix: (feat-x) wire parts in", "feat-x"))

    def test_title_with_only_internal_names_is_not_usable(self):
        self.assertFalse(rc.has_text(["fix: (L12)"]))
        self.assertTrue(rc.has_text(["fix: (L12) and more"]))

    def test_common_word_stage_name_stays_in_the_text(self):
        self.assertIn("- add docs search\n", self.section_of("feat(api): add docs search", "docs"))


class Blocks(TextCase):
    def test_c4_no_pr_title_blocks_and_writes_nothing(self):
        self.w(".work/s/TASKS.md", "goal: something\n")
        with self.assertRaises(pr_base.BlockedError) as cm:
            self.entry("s")
        self.assertIn(os.path.join(".work", "s", "TASKS.md"), str(cm.exception))
        self.assertEqual(Path(self.d, "NEWS.md").read_text(encoding="utf-8"), CHANGELOG)

    def test_c4_no_fallback_to_commit_subjects_or_goal(self):
        self.w(".work/s/TASKS.md", "goal: ship the thing\n")
        with self.assertRaises(pr_base.BlockedError):
            self.entry("s")

    def test_c4_titles_with_nothing_left_block(self):
        self.tasks("s", "fix: (L12)")
        with self.assertRaises(pr_base.BlockedError):
            self.entry("s")

    def test_c4_title_with_a_home_path_only_blocks(self):
        self.tasks("s", f"fix: read {PUBLIC_HOME_PREFIX}someone/notes")
        with self.assertRaises(pr_base.BlockedError):
            self.entry("s")

    def test_c5_titles_only_of_skipped_types_give_maintenance_line(self):
        self.tasks("s", "chore(deps): bump things", "ci: fix runner")
        _, text = self.entry("s")
        self.assertIn("- Maintenance release.", text)


class Rerun(TextCase):
    def test_c6_existing_section_is_left_alone_without_block(self):
        self.w("NEWS.md", CHANGELOG.replace("0.1.0", "0.1.1"))
        self.assertIsNone(pr_release._changelog_entry(self.d, self.cfg, self.d, "s", "0.1.1"))  # no task list at all: still no block

    def test_c6_rerun_after_insert_gives_no_second_section(self):
        self.tasks("s", "fix(a): a thing")
        _, text = self.entry("s")
        Path(self.d, "NEWS.md").write_text(text, encoding="utf-8")
        self.assertIsNone(pr_release._changelog_entry(self.d, self.cfg, self.d, "s", "0.1.1"))


class OtherProjects(TextCase):
    def test_c7_project_without_changelog_file_gets_no_entry(self):
        Path(self.d, "NEWS.md").unlink()
        self.tasks("s", "fix(a): a thing")
        self.assertIsNone(pr_release._changelog_entry(self.d, self.cfg, self.d, "s", "0.1.1"))

    def test_c7_release_script_project_keeps_its_own_entry(self):
        self.cfg["release_script"] = "hook.sh"
        self.tasks("s", "fix(a): a thing")
        self.assertIsNone(pr_release._changelog_entry(self.d, self.cfg, self.d, "s", "0.1.1"))


if __name__ == "__main__":
    unittest.main()
