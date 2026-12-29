"""pipeline.empty_tests.find with an injected import reader: a test whose assert sits in an imported helper passes; one level only; an unresolved or broken helper module is still reported. testrun._import_reader resolves in-repo modules only and never imports them."""

import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from pipeline import empty_tests
from pipeline.configuration import EMPTY_TEST_FILE_RE

PATH = "tests/test_x.py"
FILE_RE = re.compile(EMPTY_TEST_FILE_RE)
HELPER = "def check(x):\n    assert x\n\ndef run(x):\n    print(x)\n\ndef outer(x):\n    check(x)\n"


def reader_of(sources):
    """A reader that maps a module name to a canned source text, or None when the module is not in SOURCES."""
    return lambda module, _name: sources.get(module)


def names(source, reader=None):
    return [name for name, _ in empty_tests.find(source, PATH, reader=reader)]


class TestImportedHelper(unittest.TestCase):
    def test_assert_in_imported_helper_passes(self):
        src = "from tests.helpers import check\n\ndef test_a():\n    check(1)\n"
        self.assertEqual(names(src, reader_of({"tests.helpers": HELPER})), [])

    def test_aliased_import_of_helper_passes(self):
        src = "from tests.helpers import check as verify\n\ndef test_a():\n    verify(1)\n"
        self.assertEqual(names(src, reader_of({"tests.helpers": HELPER})), [])

    def test_module_dot_helper_passes(self):
        src = "import tests.helpers as h\n\ndef test_a():\n    h.check(1)\n"
        self.assertEqual(names(src, reader_of({"tests.helpers": HELPER})), [])

    def test_dotted_module_attribute_helper_passes(self):
        src = "import tests.helpers\n\ndef test_a():\n    tests.helpers.check(1)\n"
        self.assertEqual(names(src, reader_of({"tests.helpers": HELPER})), [])

    def test_imported_helper_without_assert_is_reported(self):
        src = "from tests.helpers import run\n\ndef test_a():\n    run(1)\n"
        self.assertEqual(names(src, reader_of({"tests.helpers": HELPER})), ["test_a"])

    def test_imported_helper_calling_second_helper_with_assert_is_reported(self):
        src = "from tests.helpers import outer\n\ndef test_a():\n    outer(1)\n"
        self.assertEqual(names(src, reader_of({"tests.helpers": HELPER})), ["test_a"])

    def test_import_resolving_outside_repo_is_reported(self):
        src = "from outside_lib import check\n\ndef test_a():\n    check(1)\n"
        self.assertEqual(names(src, reader_of({})), ["test_a"])

    def test_no_reader_keeps_old_behaviour(self):
        src = "from tests.helpers import check\n\ndef test_a():\n    check(1)\n"
        self.assertEqual(names(src), ["test_a"])

    def test_syntax_broken_helper_module_is_reported_without_error(self):
        src = "from tests.helpers import check\n\ndef test_a():\n    check(1)\n"
        self.assertEqual(names(src, reader_of({"tests.helpers": "def check(:\n"})), ["test_a"])

    def test_helper_name_missing_from_module_is_reported(self):
        src = "from tests.helpers import gone\n\ndef test_a():\n    gone(1)\n"
        self.assertEqual(names(src, reader_of({"tests.helpers": HELPER})), ["test_a"])

    def test_submodule_from_package_import_dot_helper_passes(self):
        src = "from tests import helpers\n\ndef test_a():\n    helpers.check(1)\n"
        self.assertEqual(names(src, reader_of({"tests.helpers": HELPER})), [])

    def test_relative_submodule_import_dot_helper_passes(self):
        src = "from . import helpers\n\ndef test_a():\n    helpers.check(1)\n"
        self.assertEqual(names(src, reader_of({".helpers": HELPER})), [])

    def test_submodule_from_package_import_dot_helper_without_assert_is_reported(self):
        src = "from tests import helpers\n\ndef test_a():\n    helpers.run(1)\n"
        self.assertEqual(names(src, reader_of({"tests.helpers": HELPER})), ["test_a"])

    def test_local_imports_of_same_name_do_not_leak_between_tests(self):
        src = "def test_a():\n    from tests.noop import check\n    check(1)\n\ndef test_b():\n    from tests.helpers import check\n    check(1)\n"
        sources = {"tests.helpers": HELPER, "tests.noop": "def check(x):\n    print(x)\n"}
        self.assertEqual(names(src, reader_of(sources)), ["test_a"])

    def test_import_local_to_a_helper_is_not_a_binding_of_the_test(self):
        src = "def other():\n    from tests.helpers import check\n\ndef test_a():\n    check(1)\n"
        self.assertEqual(names(src, reader_of({"tests.helpers": HELPER})), ["test_a"])

    def test_class_method_of_same_name_is_not_an_imported_helper(self):
        src = "from tests.helpers import check\n\ndef test_a():\n    check(1)\n"
        text = "from elsewhere import check\n\nclass C:\n    def check(self):\n        assert self\n"
        self.assertEqual(names(src, reader_of({"tests.helpers": text})), ["test_a"])


class TestImportReader(unittest.TestCase):
    def _repo(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        os.makedirs(os.path.join(tmp.name, "tests"))
        with open(os.path.join(tmp.name, "tests", "helpers.py"), "w", encoding="utf-8") as f:
            f.write(HELPER)
        with open(os.path.join(outside.name, "escape.py"), "w", encoding="utf-8") as f:
            f.write(HELPER)
        return tmp.name, outside.name

    def test_reader_returns_in_repo_module_text(self):
        repo, _ = self._repo()
        reader = empty_tests._import_reader(repo, PATH, FILE_RE)
        self.assertEqual(reader("tests.helpers", "check"), HELPER)

    def test_reader_returns_none_for_missing_module(self):
        repo, _ = self._repo()
        reader = empty_tests._import_reader(repo, PATH, FILE_RE)
        self.assertIsNone(reader("tests.nope", "check"))

    def test_reader_returns_none_for_undecodable_module(self):
        repo, _ = self._repo()
        with open(os.path.join(repo, "tests", "bad.py"), "wb") as f:
            f.write(b"\xff\xfe\x80")
        reader = empty_tests._import_reader(repo, PATH, FILE_RE)
        self.assertIsNone(reader("tests.bad", "check"))

    def test_reader_refuses_path_escaping_repo(self):
        repo, outside = self._repo()
        rel = os.path.relpath(os.path.join(outside, "escape"), repo).replace(os.sep, ".")
        reader = empty_tests._import_reader(repo, PATH, FILE_RE)
        self.assertIsNone(reader(rel, "check"))

    def test_reader_resolves_absolute_module_beside_test_file(self):
        repo, _ = self._repo()
        reader = empty_tests._import_reader(repo, PATH, FILE_RE)
        self.assertEqual(reader("helpers", "check"), HELPER)

    def test_reader_returns_test_named_module_outside_tests_folder(self):
        repo, _ = self._repo()
        with open(os.path.join(repo, "checks_test.py"), "w", encoding="utf-8") as f:
            f.write(HELPER)
        reader = empty_tests._import_reader(repo, PATH, FILE_RE)
        self.assertEqual(reader("checks_test", "check"), HELPER)

    def test_production_module_with_assert_is_not_a_helper(self):
        repo, _ = self._repo()
        os.makedirs(os.path.join(repo, "app"))
        with open(os.path.join(repo, "app", "checks.py"), "w", encoding="utf-8") as f:
            f.write(HELPER)
        src = "from app.checks import check\n\ndef test_a():\n    check(1)\n"
        reader = empty_tests._import_reader(repo, PATH, FILE_RE)
        self.assertEqual([name for name, _ in empty_tests.find(src, PATH, reader=reader)], ["test_a"])

    def test_spec_named_production_module_with_assert_is_not_a_helper(self):
        repo, _ = self._repo()
        os.makedirs(os.path.join(repo, "app", "checks"))
        with open(os.path.join(repo, "app", "checks", "spec.py"), "w", encoding="utf-8") as f:
            f.write(HELPER)
        src = "from app.checks.spec import check\n\ndef test_a():\n    check(1)\n"
        reader = empty_tests._import_reader(repo, PATH, FILE_RE)
        self.assertIsNone(reader("app.checks.spec", "check"))
        self.assertEqual([name for name, _ in empty_tests.find(src, PATH, reader=reader)], ["test_a"])


NESTED_PATH = "a/tests/test_x.py"
NESTED_SRC = "from tests.support.checks import check_ok\n\ndef test_a():\n    check_ok(1)\n"
CHECK_OK_ASSERTS = "def check_ok(x):\n    assert x\n"
CHECK_OK_NO_ASSERT = "def check_ok(x):\n    print(x)\n"


class TestNestedPackageRoot(unittest.TestCase):
    """A non-relative import resolves against each ancestor folder of the test file up to the repo root, nearest first; no folder above the repo root is read."""

    def _repo(self, checks_src, outside_src=None):
        outer = tempfile.TemporaryDirectory()
        self.addCleanup(outer.cleanup)
        root = os.path.realpath(os.path.join(outer.name, "repo"))
        os.makedirs(os.path.join(root, "a", "tests"))
        os.makedirs(os.path.join(root, "a", "tests", "support"))
        for rel, text in (("a/tests/support/__init__.py", ""), ("a/tests/support/checks.py", checks_src)):
            with open(os.path.join(root, *rel.split("/")), "w", encoding="utf-8") as f:
                f.write(text)
        if outside_src is not None:
            os.makedirs(os.path.join(outer.name, "tests", "support"))
            with open(os.path.join(outer.name, "tests", "support", "checks.py"), "w", encoding="utf-8") as f:
                f.write(outside_src)
        return root

    def _names(self, root):
        reader = empty_tests._import_reader(root, NESTED_PATH, FILE_RE)
        return [name for name, _ in empty_tests.find(NESTED_SRC, NESTED_PATH, reader=reader)]

    def test_helper_in_ancestor_package_root_with_assert_passes(self):
        self.assertEqual(self._names(self._repo(CHECK_OK_ASSERTS)), [])

    def test_helper_in_ancestor_package_root_without_assert_is_reported(self):
        self.assertEqual(self._names(self._repo(CHECK_OK_NO_ASSERT)), ["test_a"])

    def test_helper_only_outside_repo_is_not_read(self):
        self.assertEqual(self._names(self._repo(CHECK_OK_NO_ASSERT, outside_src=CHECK_OK_ASSERTS)), ["test_a"])


class TestFindingsWiring(unittest.TestCase):
    """testrun._empty_test_findings passes the in-repo reader to empty_tests.find: an assert in an imported helper keeps the test out of the findings."""

    def test_test_file_importing_in_repo_helper_has_no_finding(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        repo = tmp.name
        os.makedirs(os.path.join(repo, "tests"))
        with open(os.path.join(repo, "tests", "helpers.py"), "w", encoding="utf-8") as f:
            f.write(HELPER)
        src = "from tests.helpers import check\n\ndef test_a():\n    check(1)\n"
        with open(os.path.join(repo, PATH), "w", encoding="utf-8") as f:
            f.write(src)
        diff = f"+++ b/{PATH}\n@@ -0,0 +1,4 @@\n" + "".join(f"+{ln}\n" for ln in src.splitlines())
        self.assertEqual(empty_tests.empty_test_findings(repo, repo, diff), ("", ""))


if __name__ == "__main__":
    unittest.main()
