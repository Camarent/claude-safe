"""plan_openapi_pin: a route task whose Test: line runs the openapi pin before the regenerating task is an error."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_openapi_pin

PIN = "tests/core/test_openapi_export.py"
MARKER = "openapi_export"
ROUTE = "task-1"  # adds an API route
REGEN = "task-2"  # regenerates the spec
ROUTE_TEXT = "Goal: add the route /items to the API.\n"
PLAIN_TEXT = "Goal: rename a helper.\n"
PIN_LINE = f"Test: cs-qrun -- scripts/dev.sh test {PIN}\n"
REGEN_TEXT = f"Goal: run the {MARKER} regeneration script.\n"


class T(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.ws = td.name
        self.d = os.path.join(self.ws, ".work", "s")
        os.makedirs(self.d)

    def cfg(self, value=None, absent=False):
        cfg = {} if absent else {"openapi_pin": value}
        with open(os.path.join(self.ws, "pipeline.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f)

    def task(self, tid, text):
        with open(os.path.join(self.d, tid + ".md"), "w", encoding="utf-8") as f:
            f.write(text)

    def check(self, route_wave, regen_wave, route_text=ROUTE_TEXT, route_test=PIN_LINE):
        self.task(ROUTE, route_text + route_test)
        self.task(REGEN, REGEN_TEXT)
        ents = [{"id": ROUTE, "wave": route_wave}, {"id": REGEN, "wave": regen_wave}]
        return plan_openapi_pin.check_openapi_pin(self.d, ents[0], ents, self.ws)

    def setting(self):
        self.cfg({"test": PIN, "marker": MARKER})

    def test_pin_before_regeneration_is_an_error(self):
        self.setting()
        got = self.check(route_wave=1, regen_wave=2)
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0].startswith("openapi-pin:"))
        self.assertIn(ROUTE, got[0])
        self.assertIn(PIN, got[0])

    def test_regeneration_in_an_earlier_wave_is_clean(self):
        self.setting()
        self.assertEqual(self.check(route_wave=2, regen_wave=1), [])

    def test_regeneration_in_the_same_wave_is_an_error(self):
        self.setting()
        self.assertEqual(len(self.check(route_wave=1, regen_wave=1)), 1)

    def test_deselected_pin_is_clean(self):
        self.setting()
        deselect = f"Test: cs-qrun -- scripts/dev.sh test test_api.py --deselect {PIN}::test_spec\n"
        self.assertEqual(self.check(route_wave=1, regen_wave=2, route_test=deselect), [])

    def test_pin_on_a_later_test_line_is_an_error(self):
        self.setting()
        other = "Test: cs-qrun -- pytest a.py\n"
        got = self.check(route_wave=1, regen_wave=2, route_test=other + PIN_LINE)
        self.assertEqual(len(got), 1)
        self.assertIn(PIN, got[0])

    def test_task_without_route_is_clean(self):
        self.setting()
        self.assertEqual(self.check(route_wave=1, regen_wave=2, route_text=PLAIN_TEXT), [])

    def test_empty_or_absent_setting_is_off(self):
        values: tuple[object, ...] = (None, {}, "")
        for value in values:
            self.cfg(value)
            self.assertEqual(self.check(route_wave=1, regen_wave=2), [])
        self.cfg(absent=True)
        self.assertEqual(self.check(route_wave=1, regen_wave=2), [])

    def test_regenerating_task_itself_is_clean(self):
        self.setting()
        self.task(ROUTE, ROUTE_TEXT + f"{REGEN_TEXT}{PIN_LINE}")
        ents = [{"id": ROUTE, "wave": 1}]
        self.assertEqual(plan_openapi_pin.check_openapi_pin(self.d, ents[0], ents, self.ws), [])
