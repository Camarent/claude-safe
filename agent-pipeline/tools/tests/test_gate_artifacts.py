"""Gate artifacts: a red task gate run keeps the files it left in the job worktree (screenshots, page dumps, logs) in a run folder below the stage work folder, named in the report's last line; a green run keeps nothing."""

import os
import shutil
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from audit import taskgates
from pipeline import gate_artifacts, gate_slots
from pipeline.configuration.layout import GATE_ARTIFACT_DIR, WORK_DIR


def _touch(path, text="x", mtime=None):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    if mtime is not None:
        os.utime(path, (mtime, mtime))


def _files_below(folder):
    """-> the relative paths of every file below FOLDER, sorted."""
    return sorted(os.path.relpath(os.path.join(r, f), folder) for r, _dirs, names in os.walk(folder) for f in names)


class CollectTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.work = os.path.join(self.root, "job")  # the job worktree the gates ran in
        self.proj = os.path.join(self.root, "proj")  # the project folder (workspace) that holds .work
        os.makedirs(self.work)
        os.makedirs(os.path.join(self.proj, WORK_DIR, "s"))
        self.started = time.time()  # the gate run starts here: only files written after it count

    def collect(self, cfg=None, started=None):
        return gate_artifacts.collect(self.work, self.proj, "s", "task-1", self.started if started is None else started, {} if cfg is None else cfg)

    def test_copies_new_matching_files_keeping_relative_paths(self):
        _touch(os.path.join(self.work, "test-results", "a", "shot.png"))
        _touch(os.path.join(self.work, "logs", "run.log"))
        _touch(os.path.join(self.work, "test-results", "old.png"), mtime=0)  # written before the run: not an artifact
        _touch(os.path.join(self.work, "src", "app.py"))  # matches no default glob
        folder = self.collect()
        self.assertTrue(folder.startswith(os.path.join(self.proj, WORK_DIR, "s", GATE_ARTIFACT_DIR)))
        self.assertEqual(_files_below(folder), [os.path.join("logs", "run.log"), os.path.join("test-results", "a", "shot.png")])

    def test_file_stamped_a_few_ms_before_the_start_is_kept(self):
        _touch(os.path.join(self.work, "logs", "run.log"), mtime=self.started - 0.005)  # coarse kernel clock reads earlier than time.time()
        self.assertEqual(_files_below(self.collect()), [os.path.join("logs", "run.log")])

    def test_nothing_matched_returns_empty_text(self):
        _touch(os.path.join(self.work, "src", "app.py"))
        self.assertEqual(self.collect(), "")
        self.assertFalse(os.path.exists(os.path.join(self.proj, WORK_DIR, "s", GATE_ARTIFACT_DIR)))

    def test_symlink_and_match_resolving_outside_are_not_copied(self):
        outside = os.path.join(self.root, "outside")
        _touch(os.path.join(outside, "secret.png"))
        _touch(os.path.join(self.work, "test-results", "real.png"))
        os.symlink(os.path.join(outside, "secret.png"), os.path.join(self.work, "test-results", "link.png"))
        os.symlink(outside, os.path.join(self.work, "screenshots"))  # a symlinked folder whose files resolve outside
        folder = self.collect()
        self.assertEqual(_files_below(folder), [os.path.join("test-results", "real.png")])

    def test_file_count_cap(self):
        for name in ("a.png", "b.png", "c.png"):
            _touch(os.path.join(self.work, "test-results", name))
        with mock.patch.object(gate_artifacts, "GATE_ARTIFACT_MAX_FILES", 2):
            folder = self.collect()
        self.assertEqual(len(_files_below(folder)), 2)

    def test_total_size_cap(self):
        _touch(os.path.join(self.work, "test-results", "a.png"), text="aaaa")  # 4 bytes
        _touch(os.path.join(self.work, "test-results", "b.png"), text="bbbb")  # 4 more: 8 > 5 bytes
        with mock.patch.object(gate_artifacts, "GATE_ARTIFACT_MAX_BYTES", 5):
            folder = self.collect()
        self.assertEqual(_files_below(folder), [os.path.join("test-results", "a.png")])

    def test_configured_globs_replace_the_defaults(self):
        _touch(os.path.join(self.work, "test-results", "x.png"))
        _touch(os.path.join(self.work, "out", "y.txt"))
        folder = self.collect(cfg={"gate_artifact_globs": ["out/**"]})
        self.assertEqual(_files_below(folder), [os.path.join("out", "y.txt")])

    def test_copy_error_is_swallowed_and_returns_empty(self):
        _touch(os.path.join(self.work, "test-results", "a.png"))
        with mock.patch.object(gate_artifacts.shutil, "copy2", side_effect=OSError("disk full")):
            self.assertEqual(self.collect(), "")

    def test_directory_links_are_never_entered(self):
        _touch(os.path.join(self.work, "test-results", "a", "shot.png"))
        os.symlink(".", os.path.join(self.work, "test-results", "loop"))  # links to its own folder
        os.symlink("..", os.path.join(self.work, "test-results", "a", "up"))  # links back to test-results
        visited = []
        real_walk = os.walk

        def spy_walk(top, *args, **kwargs):
            for item in real_walk(top, *args, **kwargs):
                visited.append(item[0])
                yield item

        with mock.patch.object(gate_artifacts.os, "walk", side_effect=spy_walk):
            folder = self.collect()
        self.assertEqual([d for d in visited if os.path.islink(d)], [])
        self.assertEqual(_files_below(folder), [os.path.join("test-results", "a", "shot.png")])

    def test_walk_stops_past_the_visited_bound(self):
        for name in ("a.png", "b.png", "c.png"):
            _touch(os.path.join(self.work, "test-results", name))
        with mock.patch.object(gate_artifacts, "GATE_ARTIFACT_MAX_VISITED", 2):
            self.assertEqual(self.collect(), "")  # the folder lists 3 entries, over the bound of 2

    def test_vanished_path_after_listing_is_no_match(self):
        _touch(os.path.join(self.work, "test-results", "real.png"))
        real_walk = os.walk

        def spy_walk(top, *args, **kwargs):
            for dirpath, dirnames, filenames in real_walk(top, *args, **kwargs):
                names = [*filenames, "gone.png"] if dirpath.endswith("test-results") else filenames  # gone.png: listed, then deleted before its lookup
                yield dirpath, dirnames, names

        with mock.patch.object(gate_artifacts.os, "walk", side_effect=spy_walk):
            folder = self.collect()
        self.assertEqual(_files_below(folder), [os.path.join("test-results", "real.png")])

    def test_big_artifact_over_the_byte_budget_is_passed_over(self):
        _touch(os.path.join(self.work, "logs", "big.log"), text="x" * 10)  # sorts first, 10 bytes
        _touch(os.path.join(self.work, "test-results", "small.png"), text="ab")  # sorts later, 2 bytes
        with mock.patch.object(gate_artifacts, "GATE_ARTIFACT_MAX_BYTES", 5):
            folder = self.collect()
        self.assertEqual(_files_below(folder), [os.path.join("test-results", "small.png")])

    def test_exact_path_pattern_matches_the_file_itself(self):
        _touch(os.path.join(self.work, "build", "report.html"))
        folder = self.collect(cfg={"gate_artifact_globs": ["build/report.html"]})
        self.assertEqual(_files_below(folder), [os.path.join("build", "report.html")])

    def test_dot_folders_match_only_a_dot_pattern(self):
        _touch(os.path.join(self.work, "test-results", ".hid", "x.png"))
        _touch(os.path.join(self.work, "test-results", "y.png"))
        folder = self.collect()
        self.assertEqual(_files_below(folder), [os.path.join("test-results", "y.png")])
        folder = self.collect(cfg={"gate_artifact_globs": ["test-results/.hid/*"]})
        self.assertEqual(_files_below(folder), [os.path.join("test-results", ".hid", "x.png")])

    def test_walk_bound_keeps_early_files_and_logs_the_trip(self):
        _touch(os.path.join(self.work, "test-results", "early.png"))  # listed with the first folder, under the bound
        _touch(os.path.join(self.work, "test-results", "a", "x.png"))  # listed after the bound tripped
        with mock.patch.object(gate_artifacts, "GATE_ARTIFACT_MAX_VISITED", 2), mock.patch.object(gate_artifacts, "swallowed") as note:
            folder = self.collect()
        self.assertEqual(_files_below(folder), [os.path.join("test-results", "early.png")])
        self.assertTrue(any(call.args[0] == "gate_artifacts._walk_files" for call in note.call_args_list))


class GateArtifactRunTest(unittest.TestCase):
    """taskgates.run on a red and a green task gate run: the artifact folder is the last line of a red report only."""

    def setUp(self):
        self.proj = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.proj, True)
        self.work = tempfile.mkdtemp()  # the job worktree
        self.addCleanup(shutil.rmtree, self.work, True)
        self.slots = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.slots, True)
        os.makedirs(os.path.join(self.proj, WORK_DIR, "s"))
        with open(os.path.join(self.proj, "pipeline.json"), "w", encoding="utf-8") as f:
            f.write('{"worktrees": true, "gate_flake_rerun": false, "gate_base_check": false, "gates": [{"name": "lint", "cmd": "mylint"}]}')
        patches = [
            mock.patch.object(gate_slots, "slot_dir", return_value=self.slots),
            mock.patch.object(taskgates.testrun, "workdir", return_value=self.work),
            mock.patch.object(taskgates, "content_sha", return_value="aaaa"),
            mock.patch.object(taskgates, "no_change", return_value=False),
            mock.patch.object(taskgates, "_base_problem", return_value=""),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.red = False

    def runner(self, cmd, **kw):
        if self.red:
            _touch(os.path.join(kw["cwd"], "test-results", "fail.png"))  # the failing gate leaves a screenshot in the worktree
        return SimpleNamespace(returncode=1 if self.red else 0, stdout="boom\n" if self.red else "", stderr="")

    def run_task(self):
        return taskgates.run("s", "task-1", self.proj, runner=self.runner)

    def test_red_run_names_the_artifact_folder_as_last_line(self):
        self.red = True
        verdict, text = self.run_task()
        self.assertEqual(verdict, "FAIL")
        last = text.splitlines()[-1]
        self.assertTrue(last.startswith("gate artifacts: "), last)
        folder = last[len("gate artifacts: ") :]
        self.assertEqual(_files_below(folder), [os.path.join("test-results", "fail.png")])

    def test_green_run_copies_nothing(self):
        verdict, text = self.run_task()
        self.assertEqual(verdict, "DONE")
        self.assertNotIn("gate artifacts:", text)
        self.assertFalse(os.path.exists(os.path.join(self.proj, WORK_DIR, "s", GATE_ARTIFACT_DIR)))


if __name__ == "__main__":
    unittest.main()
