"""Task gate: the project's test source guards run when a test file changes.

A source guard is a test that scans the test tree (for example the subprocess env HOME check). The `source_guard_tests`
setting lists them. When the job diff changes a test file, the listed files that exist run through `affected_test_cmd`."""

import os

from pipeline import gitx, lang_tests
from pipeline.configuration import AFFECTED_TEST_CMD_KEY, GIT_TIMEOUT_S, SOURCE_GUARD_TESTS_KEY


def _changes_test(cwd, base):
    """True when the job diff against BASE changes a test file that still exists in CWD. A git failure -> False."""
    out = gitx.try_out(cwd, "diff", "--name-only", "--diff-filter=d", base, timeout=GIT_TIMEOUT_S)
    if out is None:
        return False
    return any(lang_tests.is_test_file(n) for n in out.splitlines())


def guard_cmds(cfg, cwd, base):
    """-> (the `affected_test_cmd` lines that run the listed guard files present in CWD, one per crate or module; the files they cannot run); ([], [])
    when nothing runs: the setting is empty, there is no `affected_test_cmd`, the job diff against BASE changes no test file, or no listed file exists."""
    listed = cfg.get(SOURCE_GUARD_TESTS_KEY) or []
    template = cfg.get(AFFECTED_TEST_CMD_KEY)
    if not listed or not template or not _changes_test(cwd, base):
        return [], []
    files = [f for f in listed if os.path.isfile(os.path.join(cwd, f))]
    return lang_tests.fill(template, files, cwd) if files else ([], [])
