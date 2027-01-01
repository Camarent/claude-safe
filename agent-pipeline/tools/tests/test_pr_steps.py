"""PR steps (pr-open, pr-push, pr-ready), release message and branch cleanup: fake `gh` on PATH, bare scratch origin, no network."""

import argparse
import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pr_steps
from pipeline import graph_merge_steps, pr_base, pr_mode, pr_ops, pr_release
from tests.support.gitrepo import git
from tests.support.pr_steps import Base

_INDEX_PATCH = mock.patch.object(graph_merge_steps, "run_index", return_value=0)


def setUpModule():
    _INDEX_PATCH.start()


def tearDownModule():
    _INDEX_PATCH.stop()


class BaseEnvTest(Base):
    def test_base_pins_no_leads_and_no_index(self):
        # Other modules may set these keys at import time, so drop them first:
        # only Base.setUp may put them back.
        # clear=True drops every key, so a leaked import-time value cannot mask a Base that sets nothing.
        # PATH is kept: Base.setUp prepends the fake gh bin to it.
        # Outer patch registered first: LIFO cleanup stops Base's inner patch first,
        # then this one, so the full environment is restored.
        clear = mock.patch.dict(os.environ, {"PATH": os.environ["PATH"]}, clear=True)
        clear.start()
        self.addCleanup(clear.stop)
        Base.setUp(self)
        self.assertEqual(os.environ["PIPELINE_NO_LEADS"], "1")
        self.assertEqual(os.environ["ORCH_NO_INDEX"], "1")


class RunTest(Base):
    def test_open_push_ready_order_and_draft(self):
        self.add_origin()
        self.commit_on_stage()
        Path(self.d, "work.txt").write_text("work\n", encoding="utf-8")  # an empty commit adds nothing: no PR
        git(self.d, "add", "work.txt")
        git(self.d, "commit", "-q", "-m", "real work")
        self.assertEqual(pr_ops.run("open", self.d, "s", "x")[0], "DONE")
        self.assertEqual(pr_ops.run("push", self.d, "s", "x")[0], "DONE")
        v, text = pr_ops.run("ready", self.d, "s", "x")
        self.assertEqual(v, "DONE", text)
        c = self.calls()
        creates = [x for x in c if x.startswith("pr create")]
        self.assertEqual(len(creates), 1)  # the second run reused the open PR
        self.assertIn("--draft --base master", creates[0])
        order = [x for x in c if x.startswith(("pr create", "pr ready", "run list"))]
        self.assertTrue(
            order[0].startswith("pr create") and order[1].startswith("run list") and order[-1].startswith("pr ready")
        )  # the CI read runs beside the gates, ready only after them
        self.assertFalse([x for x in c if x.startswith("pr checks")])
        self.assertIn("stage/x", git(self.d, "ls-remote", "--heads", "origin"))

    def test_ready_edits_the_generated_body_before_ready_and_a_failed_edit_does_not_block(self):
        self.add_origin()
        self.commit_on_stage()
        pr_ops.run("open", self.d, "s", "x")
        pr_ops.run("push", self.d, "s", "x")
        v, text = pr_ops.run("ready", self.d, "s", "x")
        self.assertEqual(v, "DONE", text)
        c = self.calls()
        edit = [i for i, x in enumerate(c) if x.startswith("pr edit")]
        ready = [i for i, x in enumerate(c) if x.startswith("pr ready")]
        self.assertTrue(edit and ready and edit[0] < ready[0])
        self.assertIn("## Summary", Path(self.log).read_text(encoding="utf-8"))
        self.assertNotIn(self.d, Path(self.log).read_text(encoding="utf-8"))
        Path(self.log + ".editfail").touch()
        v, text = pr_ops.run("ready", self.d, "s", "x")
        self.assertEqual(v, "DONE", text)
        self.assertGreater(len([x for x in self.calls() if x.startswith("pr ready")]), len(ready))

    def test_empty_stage_branch_is_not_pushed_and_gets_no_pr(self):
        self.add_origin()
        git(self.d, "switch", "-q", "-c", "stage/x")
        for what in ("open", "push", "ready", "merge"):
            v, text = pr_ops.run(what, self.d, "s", "x")
            self.assertEqual(v, "DONE", text)
            self.assertIn("no commit beyond the release branch", text)
        self.assertFalse([x for x in self.calls() if x.startswith("pr create")])
        self.assertNotIn("stage/x", git(self.d, "ls-remote", "--heads", "origin"))
        v, text = pr_ops.run("cleanup", self.d, "s", "x")
        self.assertEqual(v, "DONE", text)
        self.assertNotIn("stage/x", git(self.d, "branch", "--list"))

    def test_github_origin_check_and_slug(self):
        from pipeline import pr_mode

        git(self.d, "remote", "add", "origin", "git@gitlab.com:o/r.git")
        a = argparse.Namespace(dir=self.d, stage="s")
        self.assertFalse(pr_mode.github_origin(a))
        self.assertIn("not on a GitHub host", pr_mode.down_reason(a))
        git(self.d, "remote", "set-url", "origin", "https://github.com/o/r.git")
        self.assertTrue(pr_mode.github_origin(a))
        self.assertEqual(pr_mode.origin_parts(self.d), ("github.com", "o/r"))

    def test_red_checks_are_blocked_with_names(self):
        self.add_origin()
        self.commit_on_stage()
        Path(self.log + ".runs").write_text(
            '[{"name": "unit", "status": "completed", "conclusion": "failure"}, {"name": "lint", "status": "completed", "conclusion": "success"}]'
        )
        v, text = pr_ops.run("ready", self.d, "s", "x")
        self.assertEqual(v, "BLOCKED")
        self.assertIn("unit", text)
        self.assertNotIn("lint", text)


class MainExitCodeTest(unittest.TestCase):
    def test_non_done_verdict_exits_1_and_done_exits_0(self):
        for verdict, code in (("BLOCKED", 1), ("DONE", 0)):
            with self.subTest(verdict=verdict), mock.patch.object(pr_steps, "run", return_value=(verdict, "text")), redirect_stdout(io.StringIO()):
                self.assertEqual(pr_steps.main(["open", "--dir", "d", "--stage", "s", "--name", "x"]), code)


class MergeTest(Base):
    def setUp(self):
        super().setUp()
        Path(self.log + ".state").write_text('{"state": "OPEN"}')
        Path(f"{self.d}/.work/s/reports").mkdir(parents=True, exist_ok=True)
        Path(f"{self.d}/.work/s/TASKS.md").write_text("# Stage: s\nGoal: Add the demo link.\npr-title: docs(readme): add demo link\n", encoding="utf-8")

    def merge(self):
        self.add_origin()
        self.commit_on_stage()
        return pr_ops.run("merge", self.d, "s", "x")

    def test_squash_merges_a_green_ready_pr_with_the_title_line(self):
        v, text = self.merge()
        self.assertEqual(v, "DONE", text)
        m = [x for x in self.calls() if x.startswith("pr merge")]
        self.assertEqual(len(m), 1)
        self.assertIn("--squash --delete-branch --subject docs(readme): add demo link", m[0])

    def test_already_merged_does_nothing(self):
        Path(self.log + ".state").write_text('{"state": "MERGED"}')
        v, text = self.merge()
        self.assertEqual((v, text), ("DONE", "PR already merged"))
        self.assertFalse([x for x in self.calls() if x.startswith("pr merge")])

    def test_draft_conflict_red_and_failed_merge_are_blocked(self):
        Path(self.log + ".draft").write_text('{"isDraft": true}')
        self.assertIn("draft", self.merge()[1])
        Path(self.log + ".draft").write_text('{"isDraft": false}')
        Path(self.log + ".mergeable").write_text('{"mergeable": "CONFLICTING"}')
        self.assertIn("CONFLICTING", pr_ops.run("merge", self.d, "s", "x")[1])
        Path(self.log + ".mergeable").write_text('{"mergeable": "MERGEABLE"}')
        Path(self.log + ".runs").write_text('[{"name": "unit", "status": "completed", "conclusion": "failure"}]')
        self.assertIn("unit", pr_ops.run("merge", self.d, "s", "x")[1])
        Path(self.log + ".runs").write_text('[{"name": "ci", "status": "completed", "conclusion": "success"}]')
        Path(self.log + ".mergefail").write_text("")
        v, text = pr_ops.run("merge", self.d, "s", "x")
        self.assertEqual(v, "BLOCKED")
        self.assertIn("gh pr merge failed", text)
        self.assertFalse([x for x in self.calls() if x.startswith("pr merge") and "--subject" not in x])

    def test_title_falls_back_to_a_conventional_chore_title(self):
        Path(f"{self.d}/.work/s/TASKS.md").write_text("# Stage: s\nGoal: Add the demo link.\npr-title: not conventional\n", encoding="utf-8")
        self.assertEqual(pr_base.merge_title(self.d, "s", "stage/x"), "chore(s): add the demo link")

    def test_phase_stage_fallback_title_names_the_feature(self):
        stage = "feat/phases/01-first"
        Path(f"{self.d}/.work/{stage}").mkdir(parents=True)
        Path(f"{self.d}/.work/{stage}/TASKS.md").write_text("# Stage: x\nGoal: Add the demo link.\n", encoding="utf-8")
        self.assertEqual(pr_base.merge_title(self.d, stage, "stage/x"), "chore(feat): add the demo link")


class PhasedTitleTest(Base):
    """The finish phase lands the feature: its squash subject is the planned pr-title, not `chore(<feature>)`."""

    FINISH = "feat/phases/03-finish"

    def plan(self, titles, feature=""):
        root = Path(self.d, ".work", "feat")
        for name, title in {**titles, "03-finish": ""}.items():
            folder = root / "phases" / name
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "TASKS.md").write_text(f"# Stage: {name}\nGoal: close it.\n" + (f"pr-title: {title}\n" if title else ""), encoding="utf-8")
        if feature:
            (root / "TASKS.md").write_text(f"pr-title: {feature}\n", encoding="utf-8")
        return pr_base.merge_title(self.d, self.FINISH, "stage/feat")

    def test_the_finish_phase_takes_the_planned_title_of_highest_rank(self):
        self.assertEqual(self.plan({"01-a": "chore(x): tidy", "02-b": "fix(pipeline): close the gap"}), "fix(pipeline): close the gap")

    def test_the_title_of_the_feature_wins(self):
        self.assertEqual(self.plan({"01-a": "feat(x): one part"}, feature="fix(x): the whole"), "fix(x): the whole")

    def test_a_breaking_title_ranks_first_and_unusable_ones_are_left_out(self):
        self.assertEqual(self.plan({"01-a": "feat(x): new", "02-b": "chore(x)!: drop the old form"}), "chore(x)!: drop the old form")
        self.assertEqual(self.plan({"01-a": "no title", "02-b": ""}), "chore(feat): close it")


class ReadyFailTest(Base):
    def test_ready_failure_on_draft_is_blocked(self):
        self.add_origin()
        self.commit_on_stage()
        Path(self.log + ".readyfail").write_text("")
        Path(self.log + ".draft").write_text('{"isDraft": true}')
        v, text = pr_ops.run("ready", self.d, "s", "x")
        self.assertEqual(v, "BLOCKED")
        self.assertIn("draft", text)
        self.assertFalse([x for x in self.calls() if "--watch" in x])


class CleanupTest(Base):
    def test_unmerged_work_blocks_and_keeps_branch(self):
        self.commit_on_stage()
        Path(self.d, "g.txt").write_text("unmerged")
        git(self.d, "add", "g.txt")
        git(self.d, "commit", "-q", "-m", "more")
        v, text = pr_ops.run("cleanup", self.d, "s", "x")
        self.assertEqual(v, "BLOCKED")
        self.assertIn("not in master", text)
        self.assertIn("stage/x", git(self.d, "branch", "--list", "stage/x"))

    def test_after_real_squash_branch_is_deleted(self):
        git(self.d, "switch", "-q", "-c", "stage/x")
        Path(self.d, "f.txt").write_text("a")
        git(self.d, "add", "f.txt")
        git(self.d, "commit", "-q", "-m", "work")
        git(self.d, "switch", "-q", "master")
        git(self.d, "merge", "--squash", "stage/x")
        git(self.d, "commit", "-q", "-m", "squash")
        self.assertEqual(pr_ops.run("cleanup", self.d, "s", "x")[0], "DONE")
        self.assertEqual(git(self.d, "branch", "--list", "stage/x"), "")

    def test_merged_pr_allows_delete(self):
        self.commit_on_stage()
        git(self.d, "commit", "-q", "--allow-empty", "-m", "more")
        Path(self.log + ".state").write_text('{"state": "MERGED"}')
        self.assertEqual(pr_ops.run("cleanup", self.d, "s", "x")[0], "DONE")
        self.assertEqual(git(self.d, "branch", "--list", "stage/x"), "")

    def test_delete_failure_is_blocked(self):
        self.commit_on_stage()
        wt = os.path.join(self.root, "wt")
        git(self.d, "switch", "-q", "master")
        git(self.d, "worktree", "add", "-q", wt, "stage/x")  # a branch checked out elsewhere cannot be deleted
        v, text = pr_ops.run("cleanup", self.d, "s", "x")
        self.assertEqual(v, "BLOCKED")
        self.assertIn("could not delete", text)

    def test_local_repo_cleanup_is_idempotent(self):
        self.commit_on_stage()
        self.assertEqual(pr_ops.run("cleanup", self.d, "s", "x")[0], "DONE")
        self.assertEqual(git(self.d, "symbolic-ref", "--short", "HEAD"), "master")
        self.assertEqual(git(self.d, "branch", "--list", "stage/x"), "")
        self.assertEqual(pr_ops.run("cleanup", self.d, "s", "x")[0], "DONE")  # branch already gone

    def test_pushed_repo_deletes_remote_branch_and_fast_forwards(self):
        self.add_origin()
        self.commit_on_stage()
        git(self.d, "push", "-q", "origin", "stage/x")
        other = os.path.join(self.root, "other")
        subprocess.run(["git", "clone", "-q", self.origin, other], check=True)
        git(other, "commit", "-q", "--allow-empty", "-m", "squash on github")
        git(other, "push", "-q", "origin", "master")
        v, text = pr_ops.run("cleanup", self.d, "s", "x")
        self.assertEqual(v, "DONE", text)
        self.assertNotIn("stage/x", git(self.d, "ls-remote", "--heads", "origin"))
        self.assertEqual(git(self.d, "rev-parse", "HEAD"), git(other, "rev-parse", "HEAD"))
        self.assertEqual(pr_ops.run("cleanup", self.d, "s", "x")[0], "DONE")

    def test_fixed_branch_work_gets_no_cleanup_step(self):
        Path(self.d, "pipeline.local.json").write_text('{"branch_work": "dev"}', encoding="utf-8")
        a = argparse.Namespace(dir=self.d, stage="s", dry_run=False)
        self.assertFalse(pr_mode.cleanup_active(a))
        self.assertFalse(pr_mode.pr_active(a))


class NoChangeStageTest(unittest.TestCase):
    """A stage branch that adds nothing to the release branch gets no version bump, merge or release."""

    def test_empty_stage_branch_skips_bump_merge_and_release(self):
        with tempfile.TemporaryDirectory() as d:
            git(d, "init", "-q", "-b", "master")
            Path(d, "f").write_text("x", encoding="utf-8")
            git(d, "add", "-A")
            git(d, "commit", "-q", "-m", "base")
            git(d, "checkout", "-q", "-b", "stage/s")
            cfg = {"branch_release": "master", "release": {"version_files": [{"path": "no-such-file", "pattern": "(?P<version>.+)"}]}}
            self.assertIn("no version bump", pr_release.version_bump(d, d, cfg, "s", "stage/s"))
            with mock.patch.object(pr_base, "view", return_value=""):
                self.assertIn("nothing to merge", pr_ops._merge(d, d, cfg, "s", "stage/s"))

    def test_stage_branch_with_a_commit_still_reaches_the_version_files(self):
        with tempfile.TemporaryDirectory() as d:
            git(d, "init", "-q", "-b", "master")
            Path(d, "f").write_text("x", encoding="utf-8")
            git(d, "add", "-A")
            git(d, "commit", "-q", "-m", "base")
            git(d, "checkout", "-q", "-b", "stage/s")
            Path(d, "f").write_text("y", encoding="utf-8")
            git(d, "commit", "-q", "-am", "fix: work")
            cfg = {"branch_release": "master", "release": {"version_files": [{"path": "no-such-file", "pattern": "(?P<version>.+)"}]}}
            with self.assertRaises(pr_base.BlockedError):
                pr_release.version_bump(d, d, cfg, "s", "stage/s")


if __name__ == "__main__":
    unittest.main()
