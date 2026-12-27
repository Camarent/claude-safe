"""Affected-test and snapshot rules: the literals that map a changed file to the tests that use it (affected, plan_affected_set)."""

from .pipeline_src import PIPELINE_SRC_DIR

AFFECTED_MIN_STEM = 4  # a file name stem shorter than this (`io`, `app`) matches too much to say which tests use it
AFFECTED_MAX_TESTS = 10  # more tests than this mention one name: it is too common to say which assert the old behaviour, no warning
AFFECTED_CODE_EXTS = (
    ".js",
    ".mjs",
    ".cjs",
    ".ts",
    ".py",
    ".rs",
)  # only code files and code tests are matched by name (data, docs and styles are named by far too many tests)
AFFECTED_TEST_DIRS = {"test", "tests"}  # a file under a directory of this name is a test file
# import root of the pipeline package: a planned path maps to its dotted module under it; its `tests` dir is scanned for importers
AFFECTED_SOURCE_ROOT = f"{PIPELINE_SRC_DIR}/tools"
AFFECTED_SHOWN = 5  # tests named in one `affected:` line
SNAPSHOT_SUFFIXES = (
    ".html",
    ".htm",
    ".svg",
    ".xml",
)  # default markup suffixes of a Predicted path whose snapshot tests join its Affected tests (plan_affected_set.expected_tests)
SNAPSHOT_SUFFIXES_KEY = "snapshot_suffixes"  # the project pipeline.json key that replaces SNAPSHOT_SUFFIXES
SNAPSHOT_MARKERS = (
    "toMatchSnapshot",
    "toMatchInlineSnapshot",
    "toMatchFileSnapshot",
    "assert_snapshot",
)  # default snapshot calls a test file holds to count as a snapshot test
SNAPSHOT_MARKERS_KEY = "snapshot_markers"  # the project pipeline.json key that replaces SNAPSHOT_MARKERS
AFFECTED_MARKUP_ROOTS = (
    ".",
    # repo paths searched for the snapshot tests of a markup Predicted path: the tracked test-named files under them
    # (default: the whole repo); affected.py repeats it
)
AFFECTED_MARKUP_ROOTS_KEY = "affected_markup_roots"  # the project pipeline.json key that replaces AFFECTED_MARKUP_ROOTS
