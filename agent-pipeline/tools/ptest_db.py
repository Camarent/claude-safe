"""db-fixture tests: the test functions of a tests dir that take a `db` parameter.

ptest runs each test file with unittest, which never calls a module-level test function that takes a fixture (pytest does).
db_fixture_tests lists those functions so the run can say which ones it does not run."""

import ast
from pathlib import Path

TEST_FILE_GLOB = "test_*.py"  # the test files ptest runs by default
TEST_FUNC_PREFIX = "test_"  # a test function is named with this prefix
DB_FIXTURE_PARAM = "db"  # the parameter name that asks pytest for the db fixture


def _takes_db(fn):
    """True when the function has a parameter named DB_FIXTURE_PARAM."""
    args = [*fn.args.posonlyargs, *fn.args.args, *fn.args.kwonlyargs]
    return any(a.arg == DB_FIXTURE_PARAM for a in args)


def db_fixture_tests(tests_dir):
    """-> `file::function` for each top-level test function (TEST_FUNC_PREFIX) with a DB_FIXTURE_PARAM parameter, in the test files
    (TEST_FILE_GLOB) of tests_dir: file name order, then source order. A file that cannot be read or parsed is left out (its own run reports it)."""
    found = []
    for path in sorted(Path(tests_dir).glob(TEST_FILE_GLOB)):
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        except (OSError, SyntaxError, UnicodeDecodeError):
            continue
        found += [
            f"{path.name}::{fn.name}"
            for fn in tree.body
            if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn.name.startswith(TEST_FUNC_PREFIX) and _takes_db(fn)
        ]
    return found
