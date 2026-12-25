"""pipeline.phases split: every name stays importable from phases, the moved helpers keep their behaviour, and each module stays under 500 lines."""

import os
import sys
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import phases, pr_mode
from pipeline.configuration import (
    EV_DISPATCH,
    FIX_WEB_STEP,
    WEBTEST_AGAIN_SUFFIX,
    WEBTEST_BATCH_SUFFIX,
    WEBTEST_FIX_SUFFIX,
    WEBTEST_STEP,
)

PKG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "pipeline")
MAX_LINES = 500

# every name that phases exposed before the split (publish and test groups included)
NAMES = (
    "final_phases",
    "audit_phases",
    "_acceptance_after_ready",
    "_FINAL_BUILDERS",
    "_push_master",
    "_republish_brief",
    "_REPUBLISH_HEAD",
    "_publish_steps",
    "_cleanup_step",
    "_final_test_step",
    "_serve_stop_step",
    "_web_test_step",
    "_ui_batches",
    "_web_test_id",
    "_split_fix_tasks",
    "_started_before",
    "_webskip_step",
    "_web_test_phases",
    "_stage_head",
    "_with_head",
    "_recorded_head",
    "_head_moved",
    "_ran_on_current_head",
    "_preflight_head",
    "_triage_step",
    "_test_phases",
    "_docs_links_note",
    "_docs_step",
    "_docs_split",
)


class ReExportTest(unittest.TestCase):
    def test_every_name_importable_from_phases(self):
        missing = [n for n in NAMES if not hasattr(phases, n)]
        self.assertEqual(missing, [])


class ModuleSizeTest(unittest.TestCase):
    def test_phases_modules_under_limit(self):
        for mod in ("phases.py", "phases_publish.py", "phases_test.py"):
            with self.subTest(module=mod), open(os.path.join(PKG, mod), encoding="utf-8") as fh:
                self.assertLess(len(fh.read().splitlines()), MAX_LINES)


class WebTestIdTest(unittest.TestCase):
    def test_first_batch_keeps_webtest_step(self):
        self.assertEqual(phases._web_test_id(0), WEBTEST_STEP)

    def test_backlog_batch_numbered_from_two(self):
        self.assertEqual(phases._web_test_id(1), WEBTEST_STEP + WEBTEST_BATCH_SUFFIX + "2")

    def test_fix_batch_numbered_apart(self):
        self.assertEqual(phases._web_test_id(0, fix=True), WEBTEST_STEP + WEBTEST_FIX_SUFFIX + "1")

    def test_again_suffix_appended(self):
        self.assertEqual(phases._web_test_id(0, again=True), WEBTEST_STEP + WEBTEST_AGAIN_SUFFIX)


class StartedBeforeTest(unittest.TestCase):
    def test_only_start_events_before_time_counted(self):
        evs = [
            {"ev": EV_DISPATCH, "task": "alpha", "t": 5},
            {"ev": EV_DISPATCH, "task": "beta", "t": 20},
            {"ev": "note", "task": "gamma", "t": 1},
        ]
        self.assertEqual(phases._started_before(evs, 10), {"alpha"})


class SplitFixTasksTest(unittest.TestCase):
    TASKS = [{"id": "alpha"}, {"id": "beta"}]

    def test_no_fix_round_keeps_every_task_original(self):
        self.assertEqual(phases._split_fix_tasks([], self.TASKS), (self.TASKS, []))

    def test_tasks_added_by_fix_round_split_off(self):
        evs = [
            {"ev": EV_DISPATCH, "task": "alpha", "t": 5},
            {"ev": EV_DISPATCH, "task": FIX_WEB_STEP, "t": 10},
            {"ev": EV_DISPATCH, "task": "beta", "t": 20},
        ]
        self.assertEqual(phases._split_fix_tasks(evs, self.TASKS), ([{"id": "alpha"}], [{"id": "beta"}]))


class RecordedHeadTest(unittest.TestCase):
    def test_first_dispatch_head_returned(self):
        evs = [{"ev": EV_DISPATCH, "task": "step-x", "head": "abc123"}]
        self.assertEqual(phases._recorded_head(evs, "step-x"), "abc123")

    def test_no_dispatch_gives_empty_string(self):
        self.assertEqual(phases._recorded_head([], "step-x"), "")


class ReleaseMessageTest(unittest.TestCase):
    def test_plain_merge_message_when_no_pr_flow(self):
        a = types.SimpleNamespace(stage="backlog-batch-12", feature=None, dir=".")
        cfg = {"branch_release": "release", "branch_prefix": "stage/"}
        with mock.patch.object(pr_mode, "derived", return_value=False), mock.patch.object(pr_mode, "gh_down", return_value=False):
            msg = phases._release_message(a, cfg, "master-merged")
        self.assertIn("git merge --ff-only", msg)
        self.assertIn("--step master-merged", msg)


class EnvHintTest(unittest.TestCase):
    def test_lists_env_names_for_qrun(self):
        cfg = {"test_env": {"NODE_ENV": "test", "CI": "1"}}
        self.assertEqual(phases.env_hint(cfg), "qrun sets NODE_ENV CI itself (no prefix, no export), ")

    def test_empty_without_test_env(self):
        self.assertEqual(phases.env_hint({}), "")


if __name__ == "__main__":
    unittest.main()
