"""configuration.openapi_pin: the `openapi_pin` project setting is read, off when absent, a ConfigError when malformed."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import ConfigError, openapi_pin

PIN = "tests/core/test_openapi_export.py"
MARKER = "openapi_export"


class T(unittest.TestCase):
    def test_valid_value_is_read(self):
        self.assertEqual(openapi_pin({"openapi_pin": {"test": PIN, "marker": MARKER}}), {"test": PIN, "marker": MARKER})

    def test_values_are_stripped(self):
        got = openapi_pin({"openapi_pin": {"test": f" {PIN} ", "marker": f"{MARKER} "}})
        self.assertEqual(got, {"test": PIN, "marker": MARKER})

    def test_absent_or_empty_is_off(self):
        self.assertIsNone(openapi_pin({}))
        self.assertIsNone(openapi_pin({"openapi_pin": None}))
        self.assertIsNone(openapi_pin({"openapi_pin": {}}))

    def test_malformed_raises_config_error(self):
        bad = [
            "tests/core/test_openapi_export.py",
            ["test", "marker"],
            {"test": PIN},
            {"marker": MARKER},
            {"test": "", "marker": MARKER},
            {"test": PIN, "marker": 7},
            {"test": PIN, "marker": "   "},
        ]
        for raw in bad:
            with self.subTest(raw=raw), self.assertRaises(ConfigError):
                openapi_pin({"openapi_pin": raw})
