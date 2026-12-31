"""db-fixture tests: the test functions of a tests dir that take a `db` parameter.

ptest runs each test file with unittest, which never calls a module-level test function that takes a fixture (pytest does).
db_fixture_tests lists those functions and db_fixture_notice names them in one line, so the run can say which ones it does not run."""

import ast
from pathlib import Path

from pipeline.configuration import DB_FIXTURE_NOTICE_KEY, project

TEST_FILE_GLOB = "test_*.py"  # the test files ptest runs by default
TEST_FUNC_PREFIX = "test_"  # a test function is named with this prefix
DB_FIXTURE_PARAM = "db"  # the parameter name that asks pytest for the db fixture
DB_NOTICE_NAMES = 3  # db-fixture test names the notice line shows (the first ones)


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


def db_fixture_notice(tests_dir, workspace):
    """-> the `db_fixture_notice` line of WORKSPACE naming the db-fixture tests of tests_dir that ptest does not run; "" when there are none.
    Never raises on a broken pipeline.json or notice text: the line then says why, and the run keeps its own result."""
    found = db_fixture_tests(tests_dir)
    if not found:
        return ""
    files = dict.fromkeys(name.split("::")[0] for name in found)  # unique test files, in order
    try:
        template = project(workspace)[DB_FIXTURE_NOTICE_KEY]
        return template.format(count=len(found), names=", ".join(found[:DB_NOTICE_NAMES]), files=" ".join(files))
    except (OSError, ValueError, LookupError, AttributeError, TypeError) as e:  # ConfigError is a ValueError
        return f"ptest: no db-fixture notice for {len(found)} test(s) not run: `{DB_FIXTURE_NOTICE_KEY}` cannot be used ({type(e).__name__}: {e})"
