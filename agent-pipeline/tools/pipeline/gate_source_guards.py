"""Task gate: the project's test source guards run when a test file changes.

A source guard is a test that scans the test tree (for example the subprocess env HOME check). The `source_guard_tests`
setting lists them. When the job diff changes a test file, the listed files that exist run through `affected_test_cmd`."""

import os
import shlex

from pipeline import gitx
from pipeline.configuration import AFFECTED_TEST_CMD_KEY, GIT_TIMEOUT_S, SOURCE_GUARD_TESTS_KEY
from pipeline.gate_paths import TEST_PREFIX, TEST_SUFFIX


def _changes_test(cwd, base):
    """True when the job diff against BASE changes a test file that still exists in CWD. A git failure -> False."""
    out = gitx.try_out(cwd, "diff", "--name-only", "--diff-filter=d", base, timeout=GIT_TIMEOUT_S)
    if out is None:
        return False
    return any(os.path.basename(n).startswith(TEST_PREFIX) and n.endswith(TEST_SUFFIX) for n in out.splitlines())


def guard_cmd(cfg, cwd, base):
    """-> the `affected_test_cmd` line that runs the listed guard files present in CWD, or "" when nothing runs: the setting is empty, there is no `affected_test_cmd`, the job diff against BASE changes no test file, or no listed file exists."""
    listed = cfg.get(SOURCE_GUARD_TESTS_KEY) or []
    template = cfg.get(AFFECTED_TEST_CMD_KEY)
    if not listed or not template or not _changes_test(cwd, base):
        return ""
    files = [f for f in listed if os.path.isfile(os.path.join(cwd, f))]
    if not files:
        return ""
    return template.replace("{files}", " ".join(shlex.quote(f) for f in files))
