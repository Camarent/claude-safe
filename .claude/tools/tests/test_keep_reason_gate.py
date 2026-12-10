"""KEEP-reason gate: every blind-except suppression ('noqa: BLE001') states its reason after '# KEEP: '."""

import os
import unittest

from repo_layout import pipeline_src

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SCAN_ROOTS = [os.path.join(str(pipeline_src(__file__)), "tools"), os.path.join(REPO, "scripts")]
SELF = os.path.abspath(__file__)
SUPPRESSION = "noqa: BLE001"
KEEP_MARK = "# KEEP: "


def missing_keep_reason(line):
    """True when the line suppresses BLE001 but gives no '# KEEP: ' reason after the suppression."""
    at = line.find(SUPPRESSION)
    if at < 0:
        return False
    return KEEP_MARK not in line[at + len(SUPPRESSION) :]


def _violations():
    """Return 'path:lineno' for each suppression line that lacks a KEEP reason, skipping this file."""
    found = []
    for root_dir in SCAN_ROOTS:
        if not os.path.isdir(root_dir):
            continue
        for dirpath, _, files in os.walk(root_dir):
            for name in files:
                path = os.path.join(dirpath, name)
                if not name.endswith(".py") or os.path.abspath(path) == SELF:
                    continue
                with open(path, encoding="utf-8") as fh:
                    for lineno, line in enumerate(fh, start=1):
                        if missing_keep_reason(line):
                            found.append(f"{os.path.relpath(path, REPO)}:{lineno}")
    return found


class KeepReasonGateTest(unittest.TestCase):
    def test_every_ble001_suppression_has_keep_reason(self):
        self.assertEqual(_violations(), [])

    def test_suppression_without_keep_reason_is_reported(self):
        self.assertTrue(missing_keep_reason("except Exception:  # noqa: BLE001\n"))

    def test_suppression_with_keep_reason_passes(self):
        self.assertFalse(missing_keep_reason("except Exception:  # noqa: BLE001  # KEEP: fail open\n"))

    def test_line_without_suppression_is_ignored(self):
        self.assertFalse(missing_keep_reason("except OSError:\n"))


if __name__ == "__main__":
    unittest.main()
