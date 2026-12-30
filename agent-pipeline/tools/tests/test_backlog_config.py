"""Settings of cs-backlog and the backlog.md loop: named values, the backlog_loop PROJECT_DEFAULTS key, and their facade wiring."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline import configuration as cfg
from pipeline.configuration import backlog, backlog_loop
from tests.support.tmpdirs import tracked_mkdtemp

BACKLOG_NAMES = (
    "BACKLOG_KINDS",
    "BACKLOG_FEATURE_KIND",
    "BACKLOG_PROBLEM_MAX",
    "BACKLOG_DONE_MAX",
    "BACKLOG_FIELD_SEP",
    "BACKLOG_FIELD_DONE",
    "BACKLOG_FIELD_SRC",
    "BACKLOG_FIELD_FROM",
    "BACKLOG_FIELD_BLOCKED",
    "BACKLOG_NEXT_ID_MARK",
    "BACKLOG_LOCK_WAIT_S",
    "BACKLOG_DETAIL_DIR",
    "ENV_BACKLOG_BATCH",
    "BACKLOG_BATCH",
    "BACKLOG_AGENT_SUBCOMMANDS",
    "BACKLOG_SCRIPT",
    "BACKLOG_LOOP_SCRIPT",
    "BACKLOG_LOOP_FORWARDER",
    "BACKLOG_WRAPPER",
)
LOOP_NAMES = (
    "BACKLOG_LOOP_STATE_DIR",
    "BACKLOG_LOOP_BATCH_FILE",
    "BACKLOG_LOOP_PAUSE_FILE",
    "BACKLOG_LOOP_LOCK_FILE",
    "BACKLOG_LOOP_HISTORY_FILE",
    "BACKLOG_LOOP_LAST_SKIP_FILE",
    "BACKLOG_LOOP_OUTBOX_FILE",
    "BACKLOG_PHASE_PREPARED",
    "BACKLOG_PHASE_PLANNED",
    "BACKLOG_PHASE_LANDED",
    "BACKLOG_PHASE_SYNCED",
    "BACKLOG_PHASE_GIVING_UP",
    "BACKLOG_BATCH_PREFIX",
    "BACKLOG_UNIT_SERVICE",
    "BACKLOG_UNIT_TIMER",
    "BACKLOG_TIMER_CALENDAR",
    "BACKLOG_SECRETS_PATH",
    "BACKLOG_SECRET_TOKEN_KEY",
    "BACKLOG_SECRET_CHAT_KEY",
    "BACKLOG_SENDER_TELEGRAM",
    "BACKLOG_TELEGRAM_API",
    "BACKLOG_TELEGRAM_TIMEOUT_S",
    "BACKLOG_TELEGRAM_MAX_CHARS",
    "BACKLOG_WIP_SUBJECT",
    "BACKLOG_RETRY_PROMPT",
    "BACKLOG_RETRO_PROMPT",
    "BACKLOG_SYNC_CMD",
    "BACKLOG_LIST_STALE_CMD",
    "BACKLOG_LOOP_KEY",
    "BACKLOG_LOOP_SENDER_KEY",
    "BACKLOG_LOOP_REPLANS_KEY",
    "BACKLOG_LOOP_RETRY_KEY",
    "BACKLOG_LOOP_RESUME_KEY",
    "BACKLOG_LOOP_CAP_KEY",
    "BACKLOG_LOOP_CAP",
    "BACKLOG_LOOP_DEFAULT",
    "BACKLOG_MANUAL_BLOCK",
    "BACKLOG_REASON_MANUAL",
)
LOOP_SETTINGS = {"sender": "telegram", "replans": 1, "retry_sessions": 2, "resume_max": 3, "batch_cap": 30}


def _project_with(workspace: str, loop_setting: dict) -> dict:
    """-> project(workspace) after writing pipeline.json with the backlog_loop setting."""
    Path(workspace, "pipeline.json").write_text(json.dumps({"backlog_loop": loop_setting}), encoding="utf-8")
    cfg.clear_cache()
    return cfg.project(workspace)


class BacklogConfigValuesTest(unittest.TestCase):
    def test_backlog_values(self):
        self.assertEqual(backlog.BACKLOG_KINDS, ("bug", "change", "lesson", "nit", "docs"))
        self.assertEqual((backlog.BACKLOG_PROBLEM_MAX, backlog.BACKLOG_DONE_MAX), (200, 200))
        self.assertEqual(backlog.BACKLOG_LOCK_WAIT_S, 10.0)
        self.assertTrue(backlog.BACKLOG_WRAPPER.endswith("backlog"))
        self.assertEqual(backlog.BACKLOG_AGENT_SUBCOMMANDS, ("add", "list"))

    def test_feature_kind_is_not_an_entry_kind(self):
        self.assertEqual(backlog.BACKLOG_FEATURE_KIND, "feature")
        self.assertNotIn(backlog.BACKLOG_FEATURE_KIND, backlog.BACKLOG_KINDS)

    def test_loop_values(self):
        self.assertEqual(backlog_loop.BACKLOG_LOOP_STATE_DIR, "backlog-loop-state")
        self.assertEqual(backlog_loop.BACKLOG_TELEGRAM_MAX_CHARS, 4096)
        self.assertEqual(backlog_loop.BACKLOG_TIMER_CALENDAR, "hourly")
        self.assertEqual(backlog_loop.BACKLOG_SECRETS_PATH, ".config/secrets.env")
        self.assertEqual(
            (backlog_loop.BACKLOG_SECRET_TOKEN_KEY, backlog_loop.BACKLOG_SECRET_CHAT_KEY),
            ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"),
        )
        self.assertEqual(backlog_loop.BACKLOG_LOOP_DEFAULT, LOOP_SETTINGS)
        self.assertEqual((backlog_loop.BACKLOG_LOOP_CAP_KEY, backlog_loop.BACKLOG_LOOP_CAP), ("batch_cap", 30))
        self.assertEqual(backlog_loop.BACKLOG_LOOP_DEFAULT[backlog_loop.BACKLOG_LOOP_CAP_KEY], backlog_loop.BACKLOG_LOOP_CAP)


class BacklogLoopProjectDefaultsTest(unittest.TestCase):
    def setUp(self):
        cfg.clear_cache()
        self.addCleanup(cfg.clear_cache)

    def test_default_without_file(self):
        self.assertEqual(cfg.project(tracked_mkdtemp())[backlog_loop.BACKLOG_LOOP_KEY], LOOP_SETTINGS)

    def test_each_project_value_replaces_its_default(self):
        for key, new in (("sender", "none"), ("replans", 4), ("retry_sessions", 5), ("resume_max", 6), ("batch_cap", 7)):
            with self.subTest(key=key):
                workspace = tracked_mkdtemp()
                setting = {**LOOP_SETTINGS, key: new}
                self.assertEqual(_project_with(workspace, setting)[backlog_loop.BACKLOG_LOOP_KEY], setting)

    def test_project_object_replaces_whole_default(self):
        workspace = tracked_mkdtemp()
        self.assertEqual(_project_with(workspace, {"replans": 0})[backlog_loop.BACKLOG_LOOP_KEY], {"replans": 0})

    def test_default_is_not_shared_between_calls(self):
        first = cfg.project(tracked_mkdtemp())
        first[backlog_loop.BACKLOG_LOOP_KEY]["replans"] = 99
        self.assertEqual(cfg.project(tracked_mkdtemp())[backlog_loop.BACKLOG_LOOP_KEY]["replans"], 1)


class BacklogFacadeWiringTest(unittest.TestCase):
    def test_both_modules_listed_in_submodules(self):
        self.assertIn("backlog", cfg._SUBMODULES)
        self.assertIn("backlog_loop", cfg._SUBMODULES)

    def test_every_name_imports_from_package(self):
        for module, names in ((backlog, BACKLOG_NAMES), (backlog_loop, LOOP_NAMES)):
            for name in names:
                with self.subTest(name=name):
                    self.assertIs(getattr(cfg, name), getattr(module, name))

    def test_names_resolve_to_their_module(self):
        self.assertIs(cfg.BACKLOG_KINDS, backlog.BACKLOG_KINDS)
        self.assertIs(cfg.BACKLOG_LOOP_DEFAULT, backlog_loop.BACKLOG_LOOP_DEFAULT)
