"""pipeline.phases behaviour: the web-test ids, the started-before and fix-round splits, the recorded head, the release
message and the env hint keep their output on small fixtures."""

import os
import sys
import tempfile
import types
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import phases, phases_test, pr_mode
from pipeline.configuration import (
    EV_DISPATCH,
    FIX_WEB_STEP,
    WEBTEST_AGAIN_SUFFIX,
    WEBTEST_BATCH_SUFFIX,
    WEBTEST_FIX_SUFFIX,
    WEBTEST_STEP,
)


class WebTestIdTest(unittest.TestCase):
    def test_first_batch_keeps_webtest_step(self):
        self.assertEqual(phases_test._web_test_id(0), WEBTEST_STEP)

    def test_backlog_batch_numbered_from_two(self):
        self.assertEqual(phases_test._web_test_id(1), WEBTEST_STEP + WEBTEST_BATCH_SUFFIX + "2")

    def test_fix_batch_numbered_apart(self):
        self.assertEqual(phases_test._web_test_id(0, fix=True), WEBTEST_STEP + WEBTEST_FIX_SUFFIX + "1")

    def test_again_suffix_appended(self):
        self.assertEqual(phases_test._web_test_id(0, again=True), WEBTEST_STEP + WEBTEST_AGAIN_SUFFIX)


class StartedBeforeTest(unittest.TestCase):
    def test_only_start_events_before_time_counted(self):
        evs = [
            {"ev": EV_DISPATCH, "task": "alpha", "t": 5},
            {"ev": EV_DISPATCH, "task": "beta", "t": 20},
            {"ev": "note", "task": "gamma", "t": 1},
        ]
        self.assertEqual(phases_test._started_before(evs, 10), {"alpha"})


class SplitFixTasksTest(unittest.TestCase):
    TASKS = [{"id": "alpha"}, {"id": "beta"}]

    def test_no_fix_round_keeps_every_task_original(self):
        self.assertEqual(phases_test._split_fix_tasks([], self.TASKS), (self.TASKS, []))

    def test_tasks_added_by_fix_round_split_off(self):
        evs = [
            {"ev": EV_DISPATCH, "task": "alpha", "t": 5},
            {"ev": EV_DISPATCH, "task": FIX_WEB_STEP, "t": 10},
            {"ev": EV_DISPATCH, "task": "beta", "t": 20},
        ]
        self.assertEqual(phases_test._split_fix_tasks(evs, self.TASKS), ([{"id": "alpha"}], [{"id": "beta"}]))


class RecordedHeadTest(unittest.TestCase):
    def test_first_dispatch_head_returned(self):
        evs = [{"ev": EV_DISPATCH, "task": "step-x", "head": "abc123"}]
        self.assertEqual(phases_test._recorded_head(evs, "step-x"), "abc123")

    def test_no_dispatch_gives_empty_string(self):
        self.assertEqual(phases_test._recorded_head([], "step-x"), "")


class ReleaseMessageTest(unittest.TestCase):
    def test_plain_merge_message_when_no_pr_flow(self):
        a = types.SimpleNamespace(stage="backlog-batch-12", feature=None, dir=".")
        cfg = {"branch_release": "release", "branch_prefix": "stage/"}
        with mock.patch.object(pr_mode, "derived", return_value=False), mock.patch.object(pr_mode, "gh_down", return_value=False):
            msg = phases._release_message(a, cfg, "master-merged")
        self.assertIn("git merge --ff-only", msg)
        self.assertIn("--step master-merged", msg)


class PreApprovedMergeTest(unittest.TestCase):
    def _final(self, tasks_text):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        work = os.path.join(d.name, ".work", "stage-x")
        os.makedirs(work)
        with open(os.path.join(work, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write(tasks_text)
        a = types.SimpleNamespace(stage="stage-x", feature=None, dir=d.name)
        return phases._Final(a, {"release": False}, {})

    def test_pre_approved_merge_line_sets_pre(self):
        self.assertIsNotNone(self._final("PRE-APPROVED: master merge\n").pre)

    def test_other_pre_approved_value_leaves_pre_unset(self):
        self.assertIsNone(self._final("PRE-APPROVED: something else\n").pre)


class EnvHintTest(unittest.TestCase):
    def test_lists_env_names_for_qrun(self):
        cfg = {"test_env": {"NODE_ENV": "test", "CI": "1"}}
        self.assertEqual(phases_test.env_hint(cfg), "qrun sets NODE_ENV CI itself (no prefix, no export), ")

    def test_empty_without_test_env(self):
        self.assertEqual(phases_test.env_hint({}), "")


if __name__ == "__main__":
    unittest.main()
