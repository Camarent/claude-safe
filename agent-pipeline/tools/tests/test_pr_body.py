"""pr_body.build: the generated PR body of a stage folder (summary, user-visible effects from the CHANGELOG, follow-ups); no ids, paths or item numbers, `not recorded` when a record is missing."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_body

STAGE = "feat/one"
PHASE_STAGE = "feat/phases/02-b"


# Built from parts so the public-words scan does not flag the probe itself.
HOME_PROBE = "/" + "home" + "/"


def _jsonl(path, rows):
    with open(path, "w", encoding="utf-8") as f:
        f.write("".join(json.dumps(r) + "\n" for r in rows))


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def _git(repo, *args):
    subprocess.run(["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args], check=True, capture_output=True)


class BuildTest(unittest.TestCase):
    def setUp(self):
        self.a_dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.a_dir, ignore_errors=True)
        self.w = os.path.join(self.a_dir, ".work", STAGE)
        os.makedirs(self.w)

    def write_full_stage(self, titles=("first thing", "second")):
        _write(
            os.path.join(self.w, "TASKS.md"),
            "# Stage: feat/one\nGoal: ship the body\n## Tasks\n" + "".join(f"- task-{i} {t} - review: wave W1\n" for i, t in enumerate(titles, 1)),
        )
        _jsonl(
            os.path.join(self.w, "orch.jsonl"),
            [
                {"ev": "report", "task": "task-1", "role": "dev", "verdict": "DONE"},
                {"ev": "skip", "task": "task-2", "timed_out": True, "note": "ran out of time"},
            ],
        )

    def test_body_has_summary_effects_and_follow_ups_in_order(self):
        self.write_full_stage()
        body = pr_body.build(self.a_dir, STAGE)
        self.assertTrue(body.startswith("## Summary\nship the body\n- first thing\n- second\n\n## User-visible effects\nnot recorded"))
        self.assertTrue(body.endswith("## Follow-ups\nSKIPPED: ran out of time"))

    def test_body_holds_no_machine_path(self):
        self.write_full_stage()
        body = pr_body.build(self.a_dir, STAGE)
        self.assertNotIn(HOME_PROBE, body)
        self.assertNotIn(self.a_dir, body)

    def test_missing_records_read_not_recorded(self):
        body = pr_body.build(self.a_dir, "feat/none")
        self.assertEqual(body.count(pr_body.NOT_RECORDED), 3)
        self.assertNotIn(HOME_PROBE, body)

    def test_missing_changelog_and_plan_do_not_crash(self):
        _write(os.path.join(self.w, "TASKS.md"), "Goal: only the tasks\n- task-a lone - review: wave W1\n")
        body = pr_body.build(self.a_dir, STAGE)
        self.assertIn("## Summary\nonly the tasks\n- lone", body)
        self.assertIn("## User-visible effects\nnot recorded", body)
        self.assertIn("## Follow-ups\nnot recorded", body)

    def test_no_cost_gates_audits_headings_and_no_ids_in_titles_or_notes(self):
        phase_dir = os.path.join(self.a_dir, ".work", "feat", "phases", "03-fixer-pr")
        _write(os.path.join(self.a_dir, ".work", "feat", "phases", "02-b", "TASKS.md"), "Goal: two\n- task-3 other - review: wave W1\n")
        _write(
            os.path.join(phase_dir, "TASKS.md"),
            "Goal: ship\n- task-1 fix task-2 (item 5) item 6 items 18 and 11 (item 26 addendum) in 03-fixer-pr under .work/feat/phases/03-fixer-pr - review: wave W1\n",
        )
        _jsonl(
            os.path.join(phase_dir, "orch.jsonl"),
            [{"ev": "skip", "task": "task-1", "timed_out": True, "note": "task-1 ran out, (item 7), .work/feat/x"}],
        )
        body = pr_body.build(self.a_dir, "feat/phases/03-fixer-pr")
        for heading in ("## Cost", "## Gates", "## Audits", "## Task outcomes"):
            self.assertNotIn(heading, body)
        for word in ("task-", "item", "03-fixer-pr", ".work", "phases"):
            self.assertNotIn(word, body)
        self.assertIn("- fix", body)
        self.assertIn("SKIPPED: ran out", body)

    def test_phase_stage_lists_titles_of_every_phase_and_plan_goal(self):
        feat = os.path.join(self.a_dir, ".work", "feat")
        _write(os.path.join(feat, "Plan.md"), "# Plan: feat\n\n## Goal\nthe whole feature\n\n## Checklist\nx\n")
        _write(os.path.join(feat, "phases", "01-a", "TASKS.md"), "Goal: one\n- task-1 alpha - review: wave W1\n")
        _write(os.path.join(feat, "phases", "02-b", "TASKS.md"), "Goal: two\n- task-2 beta - review: wave W1\n")
        body = pr_body.build(self.a_dir, PHASE_STAGE)
        self.assertIn("## Summary\nthe whole feature\n- alpha\n- beta", body)

    def test_added_changelog_line_shows_under_effects(self):
        _write(os.path.join(self.a_dir, "pipeline.json"), json.dumps({"branch_release": "main"}))
        _git(self.a_dir, "init", "-q", "-b", "main")
        _write(os.path.join(self.a_dir, "CHANGELOG.md"), "# Changelog\n\n## [Unreleased]\n\n- old line\n")
        _git(self.a_dir, "add", "-A")
        _git(self.a_dir, "commit", "-q", "-m", "base")
        _git(self.a_dir, "checkout", "-q", "-b", "work")
        _write(os.path.join(self.a_dir, "CHANGELOG.md"), "# Changelog\n\n## [Unreleased]\n\n- old line\n- new line\n")
        _git(self.a_dir, "commit", "-q", "-am", "feat: new")
        self.write_full_stage()
        body = pr_body.build(self.a_dir, STAGE)
        self.assertIn("## User-visible effects\n- new line", body)
        self.assertNotIn("old line", body)

    def test_old_unreleased_heading_below_the_newest_section_does_not_hide_its_lines(self):
        old = "## [1.0.0]\n\n- shipped line\n\n## [Unreleased]\n\n- old history line\n"
        _write(os.path.join(self.a_dir, "pipeline.json"), json.dumps({"branch_release": "main"}))
        _git(self.a_dir, "init", "-q", "-b", "main")
        _write(os.path.join(self.a_dir, "CHANGELOG.md"), f"# Changelog\n\n{old}")
        _git(self.a_dir, "add", "-A")
        _git(self.a_dir, "commit", "-q", "-m", "base")
        _git(self.a_dir, "checkout", "-q", "-b", "work")
        _write(os.path.join(self.a_dir, "CHANGELOG.md"), f"# Changelog\n\n## [1.0.1]\n\n- new line\n\n{old}")
        _git(self.a_dir, "commit", "-q", "-am", "feat: new")
        self.write_full_stage()
        body = pr_body.build(self.a_dir, STAGE)
        self.assertIn("## User-visible effects\n- new line", body)

    def branch_repo(self, name="CHANGELOG.md", added="", **cfg):
        """A git repo on a work branch off main; the branch adds ADDED to the file NAME (None: no such file)."""
        _write(os.path.join(self.a_dir, "pipeline.json"), json.dumps({"branch_release": "main", **cfg}))
        _git(self.a_dir, "init", "-q", "-b", "main")
        if name:
            _write(os.path.join(self.a_dir, name), "# Changelog\n\n## [Unreleased]\n\n- old line\n")
        _git(self.a_dir, "add", "-A")
        _git(self.a_dir, "commit", "-q", "-m", "base")
        _git(self.a_dir, "checkout", "-q", "-b", "work")
        if added:
            with open(os.path.join(self.a_dir, name), "a", encoding="utf-8") as f:
                f.write(added)
            _git(self.a_dir, "commit", "-q", "-am", "feat: branch")

    def test_changelog_file_name_is_a_project_setting(self):
        self.branch_repo("NEWS.md", "- renamed file line\n", changelog_file="NEWS.md")
        body = pr_body.build(self.a_dir, STAGE)
        self.assertIn("## User-visible effects\n- renamed file line", body)

    def test_changelog_file_outside_the_repo_is_not_read(self):
        outside = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, outside, ignore_errors=True)
        path = os.path.join(outside, "NEWS.md")
        _write(path, "## [Unreleased]\n\n- outside line\n")
        for name in (path, os.path.relpath(path, self.a_dir)):
            with self.subTest(name=name):
                shutil.rmtree(os.path.join(self.a_dir, ".git"), ignore_errors=True)
                self.branch_repo(added="- inside line\n", changelog_file=name)
                self.assertNotIn("outside line", pr_body.build(self.a_dir, STAGE))

    def test_git_repo_without_changelog_reads_not_recorded(self):
        self.branch_repo(name=None)
        body = pr_body.build(self.a_dir, STAGE)
        self.assertIn("## User-visible effects\nnot recorded", body)

    def test_unchanged_changelog_reads_not_recorded(self):
        self.branch_repo()
        body = pr_body.build(self.a_dir, STAGE)
        self.assertIn("## User-visible effects\nnot recorded", body)

    def test_home_and_workspace_prefixes_scrubbed(self):
        # Built from parts so the public-words scan does not flag the probes.
        workspace_probe = "/" + "workspace" + "/"
        text = pr_body._scrub(f"see {HOME_PROBE}user/x/CHANGELOG.md and {workspace_probe}app/a.py done")
        self.assertEqual(text, "see and done")

    def test_root_home_keeps_relative_paths(self):
        # HOME=/ (root container): the home-dir alternative must not become "/\S*" and eat every path.
        with unittest.mock.patch.dict(os.environ, {"HOME": "/"}):
            text = pr_body._scrub("edit src/app.py and tests/x.py")
        self.assertEqual(text, "edit src/app.py and tests/x.py")

    def test_numbers_in_prose_survive_scrubbing(self):
        _write(os.path.join(self.a_dir, "pipeline.json"), json.dumps({"branch_release": "main"}))
        _git(self.a_dir, "init", "-q", "-b", "main")
        _write(os.path.join(self.a_dir, "CHANGELOG.md"), "# Changelog\n\n## [Unreleased]\n\n- old line\n")
        _git(self.a_dir, "add", "-A")
        _git(self.a_dir, "commit", "-q", "-m", "base")
        _git(self.a_dir, "checkout", "-q", "-b", "work")
        _write(
            os.path.join(self.a_dir, "CHANGELOG.md"),
            "# Changelog\n\n## [Unreleased]\n\n- old line\n- Keep logs for 30-day retention\n- Add 24-hour cache\n- Item 2 is kept\n",
        )
        _git(self.a_dir, "commit", "-q", "-am", "feat: prose")
        _write(os.path.join(self.w, "TASKS.md"), "Goal: keep numbers\n- task-1 Add 24-hour cache - review: wave W1\n")
        body = pr_body.build(self.a_dir, STAGE)
        self.assertIn("- Keep logs for 30-day retention", body)
        self.assertIn("- Add 24-hour cache", body)
        self.assertNotIn("Item 2", body)  # a bare item number is an item number too
        self.assertIn("- is kept", body)
