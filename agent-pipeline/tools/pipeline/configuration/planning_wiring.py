"""Wiring and repo-scope settings of PROJECT_DEFAULTS: the orphan check (plan_wiring_orphans.py), the knip entry globs,
and the scope, generated-file and test-command entries. Moved out of planning.py to keep it under LINE_LIMIT."""

from .planning import GENERATED_MARKER_RE, WIRING_DIRS_KEY

# wiring (orphan check, plan_wiring_orphans.py) and the knip entry globs
WIRING_SOURCE_EXTS = (".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")  # source files the orphan check reads and checks
WIRING_PY_EXT = ".py"  # the Python source extension: its import lines name dotted modules, not quoted paths
WIRING_ALIAS_PREFIXES = ("@/",)  # JS/TS path-alias prefixes of an import specifier: the rest is a repo path
WIRING_TEST_RE = r"(^|/)(test_[^/]*|[^/]*\.(test|spec)\.[^/]+)$|(^|/)tests?/"  # regex: a test file, never an orphan
WIRING_IMPORT_LINE_RE = r"^\s*(?:\}\s*)?(?:from\s|import\b|export\b.*\bfrom\b|(?:const|let|var)\s.*\brequire\s*\(|require\s*\(|(?:await\s+)?import\s*\()"  # regex: a line that starts an import (a comment or a string never does)
WIRING_QUOTED_RE = r"""['"]([^'"]+)['"]"""  # regex: the module specifier of a JS/TS import line
WIRING_PY_FROM_RE = r"^\s*from\s+([\w.]+)\s+import\s+(.+)$"  # regex: a Python `from X import Y` line
WIRING_PY_IMPORT_RE = r"^\s*import\s+([\w.]+)"  # regex: a Python `import X` line
WIRING_SPLIT_RE = r"[^\w-]+"  # regex: splits a module specifier into the names it is made of
KNIP_CONFIG_FILE = "knip.json"  # the knip config at the repo root; its `entry` globs are never orphans
KNIP_ENTRY_KEY = "entry"  # the knip.json key that lists the entry files
WIRING_ORPHAN_LINE = "- orphan: {}"  # one line of the orphan report per orphan file
WIRING_NONE_TEXT = "No orphans: every new file under wiring_dirs has an importer.\n"  # the report text when no orphan is found

# the repo-scope and wiring entries of PROJECT_DEFAULTS; defaults.py merges this dict in
__project_defaults__: dict = {
    WIRING_DIRS_KEY: [],  # repo folders whose new source files must be imported by another tracked file (orphan check, plan_wiring_orphans.py); [] = no check
    "e2e_globs": [],  # globs of Predicted paths that make a task end-to-end (plan_e2e.py); [] = no check
    "e2e_harness": [],  # repo files of the end-to-end harness (plan_e2e.py); [] = no harness check
    "scope_allow": [
        "tests",
        "docs",
        "notes",
    ],  # kinds of outside file that are no finding: tests (path holds a predicted file's name stem), docs (under docs_dir, or .md), notes (.notes/); [] = every outside file counts
    "generated_marker": GENERATED_MARKER_RE,  # regex; a tracked file whose first 5 lines match is a generated file: `plan check` warns when one is in Predicted paths, the scope guard allows it when a predicted source changed
    "test_command_hint": None,  # the project's real test command, e.g. a wrapper that sets up the environment; a task `Test:` line that runs bare pytest/python -m pytest gets a `testcmd:` error naming it; None = take the first `gates` command that runs pytest behind a wrapper
    "test_ban": [],  # list of {"pattern": regex, "use": text}: a task `Test:` command part matching a pattern is a plan error naming `use`; a malformed entry is ignored
    "test_roots": [],  # repo-relative test folders (tasks 3, 4 read them); [] = none
    "test_wrap": [],  # test wrapper command parts (tasks 3, 4 read them); [] = none
    "testrun_sync_cmd": None,  # command the plan testrun runs once in its fresh checkout when a Test line exits 127 (its runner is missing), then runs that line again; None = no sync, the line only gets a `setup:` note
    "acceptance_prep": [],  # setup commands (npm ci, a venv, a build) the acceptance step runs first in its fresh worktree, before the checklist commands; a failing one fails the step
    "acceptance_timing_flag": None,  # flag appended to the project test command in the acceptance command lines (timing output goes to the stage reports folder); None = no flag
}
