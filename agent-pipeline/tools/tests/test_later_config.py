"""Settings of cs-later and the later.md loop: named values, the later_loop PROJECT_DEFAULTS key, and their facade wiring."""

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

from pipeline import configuration as cfg
from pipeline.configuration import later, later_loop
from tests.support.tmpdirs import tracked_mkdtemp

LATER_NAMES = (
    "LATER_KINDS",
    "LATER_PROBLEM_MAX",
    "LATER_DONE_MAX",
    "LATER_FIELD_SEP",
    "LATER_FIELD_DONE",
    "LATER_FIELD_SRC",
    "LATER_FIELD_FROM",
    "LATER_FIELD_BLOCKED",
    "LATER_NEXT_ID_MARK",
    "LATER_LOCK_WAIT_S",
    "LATER_DETAIL_DIR",
    "ENV_LATER_BATCH",
    "LATER_BATCH",
    "LATER_AGENT_SUBCOMMANDS",
    "LATER_SCRIPT",
    "LATER_LOOP_SCRIPT",
    "LATER_WRAPPER",
)
LOOP_NAMES = (
    "LATER_LOOP_STATE_DIR",
    "LATER_LOOP_BATCH_FILE",
    "LATER_LOOP_PAUSE_FILE",
    "LATER_LOOP_LOCK_FILE",
    "LATER_LOOP_HISTORY_FILE",
    "LATER_LOOP_LAST_SKIP_FILE",
    "LATER_LOOP_OUTBOX_FILE",
    "LATER_PHASE_PREPARED",
    "LATER_PHASE_PLANNED",
    "LATER_PHASE_LANDED",
    "LATER_PHASE_SYNCED",
    "LATER_PHASE_GIVING_UP",
    "LATER_BATCH_PREFIX",
    "LATER_UNIT_SERVICE",
    "LATER_UNIT_TIMER",
    "LATER_TIMER_CALENDAR",
    "LATER_SECRETS_PATH",
    "LATER_SECRET_TOKEN_KEY",
    "LATER_SECRET_CHAT_KEY",
    "LATER_SENDER_TELEGRAM",
    "LATER_TELEGRAM_API",
    "LATER_TELEGRAM_TIMEOUT_S",
    "LATER_TELEGRAM_MAX_CHARS",
    "LATER_WIP_SUBJECT",
    "LATER_RETRY_PROMPT",
    "LATER_RETRO_PROMPT",
    "LATER_SYNC_CMD",
    "LATER_LIST_STALE_CMD",
    "LATER_LOOP_KEY",
    "LATER_LOOP_SENDER_KEY",
    "LATER_LOOP_REPLANS_KEY",
    "LATER_LOOP_RETRY_KEY",
    "LATER_LOOP_RESUME_KEY",
    "LATER_LOOP_DEFAULT",
)
LOOP_SETTINGS = {"sender": "telegram", "replans": 1, "retry_sessions": 2, "resume_max": 3}


def _project_with(workspace: str, loop_setting: dict) -> dict:
    """-> project(workspace) after writing pipeline.json with the later_loop setting."""
    Path(workspace, "pipeline.json").write_text(json.dumps({"later_loop": loop_setting}), encoding="utf-8")
    cfg.clear_cache()
    return cfg.project(workspace)


class LaterConfigValuesTest(unittest.TestCase):
    def test_later_values(self):
        self.assertEqual(later.LATER_KINDS, ("bug", "change", "lesson", "nit", "docs"))
        self.assertEqual((later.LATER_PROBLEM_MAX, later.LATER_DONE_MAX), (200, 200))
        self.assertEqual(later.LATER_LOCK_WAIT_S, 10.0)
        self.assertTrue(later.LATER_WRAPPER.endswith("later"))
        self.assertEqual(later.LATER_AGENT_SUBCOMMANDS, ("add", "list"))

    def test_loop_values(self):
        self.assertEqual(later_loop.LATER_LOOP_STATE_DIR, "later-loop-state")
        self.assertEqual(later_loop.LATER_TELEGRAM_MAX_CHARS, 4096)
        self.assertEqual(later_loop.LATER_TIMER_CALENDAR, "hourly")
        self.assertEqual(later_loop.LATER_SECRETS_PATH, ".config/secrets.env")
        self.assertEqual(
            (later_loop.LATER_SECRET_TOKEN_KEY, later_loop.LATER_SECRET_CHAT_KEY),
            ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"),
        )
        self.assertEqual(later_loop.LATER_LOOP_DEFAULT, LOOP_SETTINGS)


class LaterLoopProjectDefaultsTest(unittest.TestCase):
    def setUp(self):
        cfg.clear_cache()
        self.addCleanup(cfg.clear_cache)

    def test_default_without_file(self):
        self.assertEqual(cfg.project(tracked_mkdtemp())[later_loop.LATER_LOOP_KEY], LOOP_SETTINGS)

    def test_each_project_value_replaces_its_default(self):
        for key, new in (("sender", "none"), ("replans", 4), ("retry_sessions", 5), ("resume_max", 6)):
            with self.subTest(key=key):
                workspace = tracked_mkdtemp()
                setting = {**LOOP_SETTINGS, key: new}
                self.assertEqual(_project_with(workspace, setting)[later_loop.LATER_LOOP_KEY], setting)

    def test_project_object_replaces_whole_default(self):
        workspace = tracked_mkdtemp()
        self.assertEqual(_project_with(workspace, {"replans": 0})[later_loop.LATER_LOOP_KEY], {"replans": 0})

    def test_default_is_not_shared_between_calls(self):
        first = cfg.project(tracked_mkdtemp())
        first[later_loop.LATER_LOOP_KEY]["replans"] = 99
        self.assertEqual(cfg.project(tracked_mkdtemp())[later_loop.LATER_LOOP_KEY]["replans"], 1)


class LaterFacadeWiringTest(unittest.TestCase):
    def test_both_modules_listed_in_submodules(self):
        self.assertIn("later", cfg._SUBMODULES)
        self.assertIn("later_loop", cfg._SUBMODULES)

    def test_every_name_imports_from_package(self):
        for module, names in ((later, LATER_NAMES), (later_loop, LOOP_NAMES)):
            for name in names:
                with self.subTest(name=name):
                    self.assertIs(getattr(cfg, name), getattr(module, name))

    def test_names_resolve_to_their_module(self):
        self.assertIs(cfg.LATER_KINDS, later.LATER_KINDS)
        self.assertIs(cfg.LATER_LOOP_DEFAULT, later_loop.LATER_LOOP_DEFAULT)
