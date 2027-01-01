"""Driver state file names: every bare file name constant of the configuration package is protected from vibe writes or exempt with a reason; the taskgates sha name comes from layout."""

import importlib
import os
import pkgutil
import re
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import taskgates
from pipeline import configuration
from pipeline.configuration import OUTPUT_EXEMPT_NAMES, OUTPUT_PROTECTED_NAMES, OUTPUT_PROTECTED_RES, TASKGATES_FILE_RE, TASKGATES_SHA_NAME
from pipeline.configuration.layout import VERIFY_RED_LOG, WORK_DIR
from pipeline.configuration.outputs import protected_output

STATE_SUFFIXES = ("_FILE", "_LOG", "_NAME", "_MARKER", "_LOCK")  # independent expectation of the endings outputs.py derives from
TEMPLATE_FIELD = r"\{\w+\}"  # a `{field}` placeholder in a file name template
TEMPLATE_SAMPLE = "x"  # what each placeholder of a template becomes when the test checks it against the protected patterns
SAMPLE_TASK = "sample-task"  # a task name bound to a constant: the assertions must not depend on the worktree path
SAMPLE_TASK_SHA_NAME = f"taskgates-{SAMPLE_TASK}.sha"  # the expected sha file name for SAMPLE_TASK


def _bare_file_names():
    """Each constant of every configuration module whose name ends in STATE_SUFFIXES and whose value is a bare file name (or a template of one)."""
    found = {}
    for info in pkgutil.iter_modules(configuration.__path__):
        module = importlib.import_module(f"{configuration.__name__}.{info.name}")
        for name, value in vars(module).items():
            if not (name.isupper() and name.endswith(STATE_SUFFIXES) and isinstance(value, str)):
                continue
            if value and "/" not in value and not any(char.isspace() for char in value):
                found[name] = value
    return found


def _is_protected(value):
    """True when the vibe guard refuses a write to the file VALUE names (same test as protected_output)."""
    sample = re.sub(TEMPLATE_FIELD, TEMPLATE_SAMPLE, value)
    return sample in OUTPUT_PROTECTED_NAMES or any(re.match(pattern, sample) for pattern in OUTPUT_PROTECTED_RES)


class ProtectedNamesTest(unittest.TestCase):
    def test_every_driver_file_name_is_protected_or_exempt(self):
        exempt = {name for name, _ in OUTPUT_EXEMPT_NAMES}
        unprotected = sorted(f"{name}={value}" for name, value in _bare_file_names().items() if name not in exempt and not _is_protected(value))
        self.assertEqual([], unprotected, "add these to OUTPUT_PROTECTED_NAMES / OUTPUT_PROTECTED_RES or to OUTPUT_EXEMPT_NAMES with a reason")

    def test_protected_names_are_derived_from_the_driver_state_files(self):
        # no hand-maintained deny-list: every bare driver state file name of the configuration package is a protected name, no list entry needed
        exempt = {name for name, _ in OUTPUT_EXEMPT_NAMES}
        expected = {value for name, value in _bare_file_names().items() if name not in exempt and not re.search(TEMPLATE_FIELD, value)}
        self.assertEqual(expected, set(OUTPUT_PROTECTED_NAMES))

    def test_each_exemption_names_a_file_constant_and_gives_one_line_reason(self):
        known = _bare_file_names()
        for name, reason in OUTPUT_EXEMPT_NAMES:
            self.assertIn(name, known, f"{name} is no bare file name constant of the configuration package")
            self.assertTrue(reason.strip(), f"{name} has an empty reason")
            self.assertNotIn("\n", reason, f"{name} reason must be one line")

    def test_red_verify_log_is_protected_only_inside_the_work_folder(self):
        # the log of a red `retry --verify` run: a second provider must not write it inside .work, the same basename elsewhere is no driver file
        in_work = os.path.join("root", WORK_DIR, "stage", SAMPLE_TASK, VERIFY_RED_LOG.format(step=SAMPLE_TASK))
        outside_work = os.path.join("root", "docs", VERIFY_RED_LOG.format(step=SAMPLE_TASK))
        self.assertTrue(protected_output(in_work))
        self.assertFalse(protected_output(outside_work))

    def test_taskgates_sha_name_comes_from_layout(self):
        path = taskgates.sha_file("root", "stage", SAMPLE_TASK)
        self.assertEqual(TASKGATES_SHA_NAME.format(task=SAMPLE_TASK), os.path.basename(path))
        self.assertEqual(SAMPLE_TASK_SHA_NAME, os.path.basename(path))
        self.assertRegex(os.path.basename(path), TASKGATES_FILE_RE)


if __name__ == "__main__":
    unittest.main()
