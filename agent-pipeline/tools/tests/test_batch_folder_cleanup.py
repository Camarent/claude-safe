"""The backlog batch folder prune (pipeline/backlog_prune.py): one test per keep rule and one per delete rule, on real folders with a fake clock and fake probes."""

import dataclasses
import os
import shutil
import subprocess
import sys
import unittest
import unittest.mock
from datetime import UTC, datetime, timedelta
from pathlib import Path

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline import backlog_prune
from pipeline.backlog_prune import PruneProbes, folder_days_of, git_worktrees, is_batch_name, prune_batch_folders
from pipeline.backlog_state import BacklogStateError, LoopState
from pipeline.backlog_wake import wake
from pipeline.configuration import (
    BACKLOG_FOLDER_DAYS_DEFAULT,
    BACKLOG_LOOP_BATCH_FILE,
    BACKLOG_LOOP_FOLDER_DAYS_KEY,
    BACKLOG_LOOP_STATE_DIR,
    WORK_DIR,
)
from tests.backlog_test_fakes import FakeGit, FakePorts, _settings
from tests.support.tmpdirs import tracked_mkdtemp

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)  # the fake clock
OLD = NOW - timedelta(days=40)  # older than the 30-day limit
RECENT = NOW - timedelta(days=1)  # inside the limit
OLD_BATCH = "backlog-auto-20261001-000000"
OTHER_BATCH = "backlog-auto-20261002-000000"
LOGGER = "pipeline.backlog_prune"


def fake_probes(**over) -> PruneProbes:
    """Probes that report no doubt and no worktree; a test overrides the one fact it needs."""
    base = PruneProbes(
        clock=lambda: NOW,
        worktrees=lambda repo: [],
        wave_held=lambda repo: False,
        plan_run_held=lambda repo: False,
        loop_lock_held=lambda repo: False,
        open_batch=lambda repo: False,
        feature_lock_held=lambda folder: False,
    )
    return dataclasses.replace(base, **over)


def age(path, when):
    """Set the mtime of PATH and of every entry under it (links themselves, never their targets) to WHEN."""
    ts = when.timestamp()
    for d, dirs, files in os.walk(path):
        for n in [*dirs, *files]:
            os.utime(os.path.join(d, n), (ts, ts), follow_symlinks=False)
    os.utime(path, (ts, ts))


class BatchPruneTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tracked_mkdtemp())
        self.repo = self.make_project("p")

    def make_project(self, name):
        repo = self.root / name
        (repo / WORK_DIR).mkdir(parents=True)
        return repo

    def make_folder(self, name, when=OLD, repo=None):
        folder = (repo or self.repo) / WORK_DIR / name
        (folder / "feedback").mkdir(parents=True)
        (folder / "prompt.md").write_text("batch\n")
        age(folder, when)
        return folder

    def prune(self, probes=None, repos=None, days=30, dry_run=False):
        return prune_batch_folders(repos or [self.repo], probes or fake_probes(), days, dry_run=dry_run)

    def test_c1_folder_newer_than_limit_is_kept(self):
        folder = self.make_folder(OLD_BATCH, when=RECENT)
        self.prune()
        self.assertTrue(folder.is_dir())

    def test_c1_one_newer_file_inside_keeps_old_folder(self):
        folder = self.make_folder(OLD_BATCH)
        (folder / "fresh.md").write_text("new\n")
        os.utime(folder / "fresh.md", (RECENT.timestamp(), RECENT.timestamp()))
        os.utime(folder, (OLD.timestamp(), OLD.timestamp()))
        self.prune()
        self.assertTrue(folder.is_dir())

    def test_c2_other_names_and_suffixed_names_are_kept(self):
        names = [BACKLOG_LOOP_STATE_DIR, f"{OLD_BATCH}-2", "other-20261001-000000", "backlog-auto-20261001-0000", "backlog-auto-20261301-000000"]
        folders = [self.make_folder(n) for n in names]
        self.prune()
        for folder in folders:
            with self.subTest(folder=folder.name):
                self.assertTrue(folder.is_dir())

    def test_c2_batch_name_must_be_prefix_plus_time_stamp(self):
        self.assertTrue(is_batch_name(OLD_BATCH))
        self.assertFalse(is_batch_name(f"{OLD_BATCH}-2"))
        self.assertFalse(is_batch_name(BACKLOG_LOOP_STATE_DIR))

    def test_c3_symlink_batch_folder_is_kept_and_target_untouched(self):
        target = self.root / "elsewhere"
        target.mkdir()
        (target / "keep.md").write_text("x\n")
        age(target, OLD)
        link = self.repo / WORK_DIR / OLD_BATCH
        os.symlink(target, link)
        self.prune()
        self.assertTrue(os.path.islink(link))
        self.assertTrue((target / "keep.md").is_file())

    def test_c3_work_dir_that_is_a_symlink_keeps_everything(self):
        real = self.root / "real-work"
        (real / OLD_BATCH).mkdir(parents=True)
        age(real / OLD_BATCH, OLD)
        repo = self.make_project("q")
        shutil.rmtree(repo / WORK_DIR)
        os.symlink(real, repo / WORK_DIR)
        self.prune(repos=[repo])
        self.assertTrue((real / OLD_BATCH).is_dir())

    def test_c3_symlink_inside_is_removed_and_its_target_kept(self):
        external = self.root / "external"
        external.mkdir()
        (external / "data.md").write_text("keep\n")
        folder = self.make_folder(OLD_BATCH)
        os.symlink(external, folder / "link")
        age(folder, OLD)
        self.prune()
        self.assertFalse(folder.exists())
        self.assertTrue((external / "data.md").is_file())

    def test_c4_open_batch_keeps_every_folder_of_the_project(self):
        folder = self.make_folder(OLD_BATCH)
        self.prune(probes=fake_probes(open_batch=lambda repo: True))
        self.assertTrue(folder.is_dir())

    def test_c4_unreadable_batch_state_keeps_every_folder_of_the_project(self):
        folder = self.make_folder(OLD_BATCH)

        def unreadable(repo):
            raise BacklogStateError("bad batch state")

        self.prune(probes=fake_probes(open_batch=unreadable))
        self.assertTrue(folder.is_dir())

    def test_c4_unreadable_batch_file_keeps_the_project_and_prunes_the_other(self):
        other = self.make_project("other")
        mine_kept = self.make_folder(OLD_BATCH)
        theirs_gone = self.make_folder(OLD_BATCH, repo=other)
        state = self.repo / WORK_DIR / BACKLOG_LOOP_STATE_DIR
        state.mkdir()
        batch_file = state / BACKLOG_LOOP_BATCH_FILE
        batch_file.write_text('{"version": 1}\n')
        os.chmod(batch_file, 0)  # the real load_batch read raises PermissionError, an OSError
        self.addCleanup(os.chmod, batch_file, 0o644)
        self.prune(probes=fake_probes(open_batch=backlog_prune._open_batch), repos=[self.repo, other])
        self.assertTrue(mine_kept.is_dir())
        self.assertFalse(theirs_gone.exists())

    def test_c5_live_wave_driver_keeps_every_folder_of_the_project(self):
        folder = self.make_folder(OLD_BATCH)
        self.prune(probes=fake_probes(wave_held=lambda repo: True))
        self.assertTrue(folder.is_dir())

    def test_c6_held_feature_lock_keeps_that_folder(self):
        kept = self.make_folder(OLD_BATCH)
        gone = self.make_folder(OTHER_BATCH)
        self.prune(probes=fake_probes(feature_lock_held=lambda folder: folder.name == OLD_BATCH))
        self.assertTrue(kept.is_dir())
        self.assertFalse(gone.exists())

    def test_c7_plan_run_lock_keeps_every_folder_of_the_project(self):
        folder = self.make_folder(OLD_BATCH)
        self.prune(probes=fake_probes(plan_run_held=lambda repo: True))
        self.assertTrue(folder.is_dir())

    def test_c8_registered_worktree_inside_keeps_that_folder(self):
        kept = self.make_folder(OLD_BATCH)
        gone = self.make_folder(OTHER_BATCH)
        worktree = kept / "wt"
        self.prune(probes=fake_probes(worktrees=lambda repo: [worktree]))
        self.assertTrue(kept.is_dir())
        self.assertFalse(gone.exists())

    def test_c8_failed_worktree_list_keeps_every_folder_of_the_project(self):
        folder = self.make_folder(OLD_BATCH)

        def listing_fails(repo):
            raise OSError("git worktree list failed")

        self.prune(probes=fake_probes(worktrees=listing_fails))
        self.assertTrue(folder.is_dir())

    def test_c9_another_projects_loop_lock_keeps_only_that_project(self):
        other = self.make_project("other")
        mine_gone = self.make_folder(OLD_BATCH)
        theirs_kept = self.make_folder(OLD_BATCH, repo=other)
        self.prune(probes=fake_probes(loop_lock_held=lambda repo: repo == other), repos=[self.repo, other])
        self.assertFalse(mine_gone.exists())
        self.assertTrue(theirs_kept.is_dir())

    def test_c10_walk_error_keeps_the_folder(self):
        folder = self.make_folder(OLD_BATCH)
        real_walk = os.walk

        def failing_walk(path, *args, **kwargs):
            onerror = kwargs.get("onerror")
            if onerror is not None:
                onerror(PermissionError(13, "denied", str(path)))
            yield from real_walk(path, *args, **kwargs)

        with unittest.mock.patch.object(os, "walk", side_effect=failing_walk), self.assertLogs(LOGGER, level="WARNING"):
            self.prune()
        self.assertTrue(folder.is_dir())

    def test_c11_old_folder_is_deleted_and_logged_with_its_age(self):
        folder = self.make_folder(OLD_BATCH)
        with self.assertLogs(LOGGER, level="INFO") as logs:
            out = self.prune()
        self.assertFalse(folder.exists())
        self.assertEqual([(r.name, r.deleted) for r in out], [(OLD_BATCH, True)])
        self.assertIn("age 40.0 days", "\n".join(logs.output))

    def test_c11_error_on_one_folder_is_logged_and_the_rest_goes_on(self):
        stuck = self.make_folder(OLD_BATCH)
        gone = self.make_folder(OTHER_BATCH)
        real_rmtree = shutil.rmtree

        def rmtree_fails_for_one(path, *args, **kwargs):
            if Path(path).name == OLD_BATCH:
                raise PermissionError(13, "denied", str(path))
            real_rmtree(path, *args, **kwargs)

        with (
            unittest.mock.patch.object(backlog_prune.shutil, "rmtree", side_effect=rmtree_fails_for_one),
            self.assertLogs(LOGGER, level="ERROR"),
        ):
            self.prune()
        self.assertTrue(stuck.is_dir())
        self.assertFalse(gone.exists())

    def test_c12_folder_days_zero_deletes_nothing(self):
        folder = self.make_folder(OLD_BATCH)
        out = self.prune(days=0)
        self.assertEqual(out, [])
        self.assertTrue(folder.is_dir())

    def test_dry_run_is_the_default_and_deletes_nothing(self):
        folder = self.make_folder(OLD_BATCH)
        out = prune_batch_folders([self.repo], fake_probes(), 30)
        self.assertEqual([(r.name, r.deleted) for r in out], [(OLD_BATCH, False)])
        self.assertTrue(folder.is_dir())

    def test_folder_days_setting_default_zero_and_refusals(self):
        self.assertEqual(folder_days_of({}), BACKLOG_FOLDER_DAYS_DEFAULT)
        self.assertEqual(folder_days_of({BACKLOG_LOOP_FOLDER_DAYS_KEY: 0}), 0)
        for bad in (-1, 2.5, True, "30"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                folder_days_of({BACKLOG_LOOP_FOLDER_DAYS_KEY: bad})

    def test_git_lister_names_the_main_worktree_and_refuses_a_non_repo(self):
        repo = self.root / "git-repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
        self.assertIn(repo.resolve(), [p.resolve() for p in git_worktrees(repo)])
        with self.assertRaises(OSError):
            git_worktrees(self.root)


class WakePruneTest(unittest.TestCase):
    """The prune as a wake runs it: after the pause check, under the loop lock, with the settings' prune port (none: nothing deleted)."""

    def setUp(self):
        self.root = Path(tracked_mkdtemp())
        self.repo = self.root / "p"
        (self.repo / WORK_DIR).mkdir(parents=True)
        self.old = self.make_folder(OLD_BATCH, OLD)
        self.recent = self.make_folder(OTHER_BATCH, RECENT)

    def make_folder(self, name, when):
        folder = self.repo / WORK_DIR / name
        (folder / "feedback").mkdir(parents=True)
        (folder / "prompt.md").write_text("batch\n")
        age(folder, when)
        return folder

    def settings(self, prune):
        return dataclasses.replace(_settings(FakeGit()), prune=prune)

    def prune_port(self, repo, dry_run):
        return prune_batch_folders([repo], fake_probes(), 30, dry_run=dry_run)

    def test_c1_wake_deletes_the_old_batch_folder_and_keeps_the_recent_one(self):
        wake(self.repo, FakePorts().as_ports(), self.settings(self.prune_port))

        self.assertFalse(self.old.exists())
        self.assertTrue(self.recent.is_dir())

    def test_c2_paused_wake_deletes_nothing(self):
        LoopState(self.repo).pause()

        wake(self.repo, FakePorts().as_ports(), self.settings(self.prune_port))

        self.assertTrue(self.old.is_dir())
        self.assertTrue(self.recent.is_dir())

    def test_c4_wake_without_a_prune_port_deletes_nothing(self):
        wake(self.repo, FakePorts().as_ports(), self.settings(None))

        self.assertTrue(self.old.is_dir())
        self.assertTrue(self.recent.is_dir())
