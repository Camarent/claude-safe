"""pipeline.pr_dep_fix: a Dependabot alert is fixed on the PR head only when every copy of the package in the head manifest is at the patched version; every problem answers not fixed."""

import json
import os
import subprocess
import sys
import unittest
from unittest import mock

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS_DIR)
from pipeline import pr_base, pr_dep_fix

REPO = "/work/repo"
HEAD = "feature-x"


def _show(stdout, returncode=0):
    """The `git show` answer of pr_base.git."""
    return mock.patch.object(pr_dep_fix.pr_base, "git", return_value=subprocess.CompletedProcess([], returncode, stdout, ""))


def _fixed(path, package, patched, stdout):
    with _show(stdout):
        return pr_dep_fix.fixed_on_branch(REPO, HEAD, path, package, patched)


class RequirementsTest(unittest.TestCase):
    def test_exact_pin_at_patched_version_is_fixed(self):
        self.assertTrue(_fixed("requirements.txt", "requests", "2.31.0", "requests==2.31.0\n"))

    def test_pin_above_patched_version_is_fixed(self):
        self.assertTrue(_fixed("requirements.txt", "requests", "2.31.0", "requests==2.32.1\n"))

    def test_pin_below_patched_version_is_not_fixed(self):
        self.assertFalse(_fixed("requirements.txt", "requests", "2.31.0", "requests==2.30.0\n"))

    def test_comments_markers_and_hashes_are_ignored(self):
        text = "# pinned\nrequests[socks]==2.31.0 ; python_version>'3'  # why\nurllib3==1.26 --hash=sha256:abc\n"
        self.assertTrue(_fixed("requirements-dev.txt", "requests", "2.31.0", text))

    def test_package_name_is_normalised(self):
        self.assertTrue(_fixed("requirements.txt", "Flask_SQLAlchemy", "3.0.0", "flask-sqlalchemy==3.0.0\n"))

    def test_package_not_in_file_is_not_fixed(self):
        self.assertFalse(_fixed("requirements.txt", "requests", "2.31.0", "flask==3.0.0\n"))

    def test_range_without_exact_pin_is_not_fixed(self):
        self.assertFalse(_fixed("requirements.txt", "requests", "2.31.0", "requests>=2.31.0\n"))

    def test_pre_release_pin_is_not_fixed(self):
        self.assertFalse(_fixed("requirements.txt", "requests", "2.31.0", "requests==2.31.0rc1\n"))

    def test_version_part_over_the_int_digit_limit_is_not_fixed(self):
        huge = "9" * (sys.get_int_max_str_digits() + 1)
        self.assertFalse(_fixed("requirements.txt", "requests", "2.31.0", f"requests=={huge}\n"))

    def test_wildcard_pin_is_not_fixed(self):
        self.assertFalse(_fixed("requirements.txt", "requests", "2.31.0", "requests==2.*\n"))

    def test_pre_release_patched_version_is_not_fixed(self):
        self.assertFalse(_fixed("requirements.txt", "requests", "2.31.0rc1", "requests==2.31.0\n"))

    def test_patched_pin_with_range_line_of_same_package_is_not_fixed(self):
        text = 'requests==2.31.0 ; python_version>="3.8"\nrequests<2.0 ; python_version<"3.8"\n'
        self.assertFalse(_fixed("requirements.txt", "requests", "2.31.0", text))

    def test_patched_pin_with_bare_line_of_same_package_is_not_fixed(self):
        self.assertFalse(_fixed("requirements.txt", "requests", "2.31.0", "requests==2.31.0\nrequests\n"))

    def test_short_pin_equal_to_patched_version_is_fixed(self):
        self.assertTrue(_fixed("requirements.txt", "requests", "2.31.0", "requests==2.31\n"))


class PackageLockTest(unittest.TestCase):
    def test_v3_packages_at_patched_version_is_fixed(self):
        doc = {"packages": {"": {}, "node_modules/lodash": {"version": "4.17.21"}}}
        self.assertTrue(_fixed("package-lock.json", "lodash", "4.17.21", json.dumps(doc)))

    def test_v3_nested_copy_below_patched_is_not_fixed(self):
        doc = {"packages": {"node_modules/lodash": {"version": "4.17.21"}, "node_modules/a/node_modules/lodash": {"version": "4.17.10"}}}
        self.assertFalse(_fixed("package-lock.json", "lodash", "4.17.21", json.dumps(doc)))

    def test_v1_dependencies_tree_is_read(self):
        doc = {"dependencies": {"minimist": {"version": "1.2.6", "dependencies": {"x": {"version": "1.0.0"}}}}}
        self.assertTrue(_fixed("web/package-lock.json", "minimist", "1.2.6", json.dumps(doc)))
        self.assertFalse(_fixed("web/package-lock.json", "minimist", "1.2.8", json.dumps(doc)))

    def test_v3_alias_copy_below_patched_is_not_fixed(self):
        doc = {"packages": {"node_modules/lodash": {"version": "4.17.21"}, "node_modules/lodash-old": {"name": "lodash", "version": "4.17.10"}}}
        self.assertFalse(_fixed("package-lock.json", "lodash", "4.17.21", json.dumps(doc)))

    def test_v1_alias_copy_below_patched_is_not_fixed(self):
        doc = {"dependencies": {"lodash": {"version": "4.17.21"}, "lodash-old": {"version": "npm:lodash@4.17.10"}}}
        self.assertFalse(_fixed("package-lock.json", "lodash", "4.17.21", json.dumps(doc)))

    def test_v1_alias_at_patched_version_is_fixed_under_real_name(self):
        doc = {"dependencies": {"lodash-old": {"version": "npm:lodash@4.17.21"}}}
        self.assertTrue(_fixed("package-lock.json", "lodash", "4.17.21", json.dumps(doc)))

    def test_non_numeric_version_is_not_fixed(self):
        doc = {"packages": {"node_modules/lodash": {"version": "latest"}}}
        self.assertFalse(_fixed("package-lock.json", "lodash", "4.17.21", json.dumps(doc)))

    def test_missing_package_is_not_fixed(self):
        doc = {"packages": {"node_modules/react": {"version": "18.0.0"}}}
        self.assertFalse(_fixed("package-lock.json", "lodash", "4.17.21", json.dumps(doc)))

    def test_parse_error_is_not_fixed(self):
        self.assertFalse(_fixed("package-lock.json", "lodash", "4.17.21", "{not json"))

    def test_non_object_document_is_not_fixed(self):
        self.assertFalse(_fixed("package-lock.json", "lodash", "4.17.21", "[1, 2]"))


class TomlLockTest(unittest.TestCase):
    UV_LOCK = '[[package]]\nname = "requests"\nversion = "2.31.0"\n\n[[package]]\nname = "idna"\nversion = "3.4"\n'
    POETRY_LOCK = '[[package]]\nname = "Requests"\nversion = "2.30.0"\n'

    def test_uv_lock_at_patched_version_is_fixed(self):
        self.assertTrue(_fixed("uv.lock", "requests", "2.31.0", self.UV_LOCK))

    def test_uv_lock_below_patched_version_is_not_fixed(self):
        self.assertFalse(_fixed("uv.lock", "idna", "3.7", self.UV_LOCK))

    def test_poetry_lock_below_patched_version_is_not_fixed(self):
        self.assertFalse(_fixed("services/api/poetry.lock", "requests", "2.31.0", self.POETRY_LOCK))

    def test_poetry_lock_name_is_normalised(self):
        self.assertTrue(_fixed("poetry.lock", "requests", "2.30.0", self.POETRY_LOCK))

    def test_toml_parse_error_is_not_fixed(self):
        self.assertFalse(_fixed("uv.lock", "requests", "2.31.0", "[[package"))


class MultiRangeTest(unittest.TestCase):
    """An advisory with a second vulnerable range: HEAD must clear the highest first patched version, not only the alert's own range."""

    def test_head_in_second_range_is_not_fixed(self):
        patched = pr_dep_fix.highest_patched(["4.2.10", "5.0.3"])
        self.assertFalse(_fixed("requirements.txt", "requests", patched, "requests==5.0.0\n"))

    def test_head_at_highest_patched_version_is_fixed(self):
        patched = pr_dep_fix.highest_patched(["4.2.10", "5.0.3"])
        self.assertTrue(_fixed("requirements.txt", "requests", patched, "requests==5.0.3\n"))

    def test_highest_patched_picks_the_largest_release(self):
        self.assertEqual(pr_dep_fix.highest_patched(["4.2.10", "5.0.3", "2.31"]), "5.0.3")

    def test_highest_patched_with_a_missing_range_is_empty(self):
        self.assertEqual(pr_dep_fix.highest_patched(["4.2.10", ""]), "")

    def test_highest_patched_with_a_non_numeric_range_is_that_version(self):
        self.assertEqual(pr_dep_fix.highest_patched(["4.2.10", "5.0.3rc1"]), "5.0.3rc1")
        self.assertFalse(_fixed("requirements.txt", "requests", "5.0.3rc1", "requests==5.0.3rc1\n"))


class FailClosedTest(unittest.TestCase):
    def test_unknown_manifest_type_is_not_fixed_and_not_read(self):
        with _show("x") as git:
            self.assertFalse(pr_dep_fix.fixed_on_branch(REPO, HEAD, "pom.xml", "log4j", "2.17.1"))
        git.assert_not_called()

    def test_git_error_is_not_fixed(self):
        self.assertFalse(_fixed_with_rc("requirements.txt", "requests", "2.31.0", 128))

    def test_blocked_git_is_not_fixed(self):
        with mock.patch.object(pr_dep_fix.pr_base, "git", side_effect=pr_base.BlockedError("git timed out")):
            self.assertFalse(pr_dep_fix.fixed_on_branch(REPO, HEAD, "requirements.txt", "requests", "2.31.0"))

    def test_os_error_is_not_fixed(self):
        with mock.patch.object(pr_dep_fix.pr_base, "git", side_effect=OSError("git")):
            self.assertFalse(pr_dep_fix.fixed_on_branch(REPO, HEAD, "requirements.txt", "requests", "2.31.0"))

    def test_no_patched_version_is_not_fixed_and_not_read(self):
        with _show("requests==2.31.0\n") as git:
            self.assertFalse(pr_dep_fix.fixed_on_branch(REPO, HEAD, "requirements.txt", "requests", ""))
        git.assert_not_called()

    def test_no_package_name_is_not_fixed(self):
        self.assertFalse(_fixed("requirements.txt", "", "2.31.0", "requests==2.31.0\n"))


def _fixed_with_rc(path, package, patched, returncode):
    with _show("", returncode):
        return pr_dep_fix.fixed_on_branch(REPO, HEAD, path, package, patched)


if __name__ == "__main__":
    unittest.main()
