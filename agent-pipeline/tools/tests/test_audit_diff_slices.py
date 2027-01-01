"""Diff slices for the auditors (audit/diff_slices.py) on a synthetic git repo: order, cuts, total size, settings, git failure, and the context lines."""

import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import audit_context as C
from audit import diff_slices as DS
from pipeline.configuration import AUDIT_DIFF_SLICE_NAME, AUDITOR_DIFF_MAX_CHARS, AUDITOR_DIFF_PART_CHARS
from tests.support.gitrepo import git

BIG_LINES = 50  # lines of the big file in the total-size case: longer than the total budget


def _make_repo(d):
    """master: src/app.py; dev adds src/app.py lines, a_test.py (sorts before src/) and tests/test_app.py."""
    git(d, "init", "-q", "-b", "master")
    Path(d, "src").mkdir()
    Path(d, "src", "app.py").write_text("x = 1\n")
    git(d, "add", ".")
    git(d, "commit", "-qm", "base")
    git(d, "switch", "-q", "-c", "dev")
    Path(d, "src", "app.py").write_text("x = 1\ny = 2\n")
    Path(d, "a_test.py").write_text("assert 1\n")
    git(d, "add", ".")
    git(d, "commit", "-qm", "change")


class SliceTestCase(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.repo = os.path.join(self.d, "repo")
        self.out = os.path.join(self.d, "audits")
        os.makedirs(self.repo)
        _make_repo(self.repo)

    def slices(self, part_chars=AUDITOR_DIFF_PART_CHARS, max_chars=AUDITOR_DIFF_MAX_CHARS, base="master", head="dev"):
        return DS.write_slices(self.repo, base, head, self.out, part_chars, max_chars)


class WriterOrderTest(SliceTestCase):
    def test_writes_code_files_before_test_files(self):
        got = self.slices()
        self.assertEqual(got.parts, [(AUDIT_DIFF_SLICE_NAME.format(part="01"), ["src/app.py", "a_test.py"])])
        self.assertEqual(got.left_out, [])
        self.assertEqual(sorted(os.listdir(self.out)), [AUDIT_DIFF_SLICE_NAME.format(part="01")])

    def test_removes_stale_slices_first(self):
        os.makedirs(self.out)
        stale = os.path.join(self.out, AUDIT_DIFF_SLICE_NAME.format(part="09"))
        Path(stale).write_text("old\n")
        self.slices(base="nope")  # git fails: nothing new is written, the stale file is still removed
        self.assertFalse(os.path.exists(stale))


class PartSizeTest(SliceTestCase):
    def test_cuts_a_file_longer_than_the_part_at_line_ends(self):
        Path(self.repo, "big.py").write_text("".join(f"value_{n:03d} = {n}\n" for n in range(40)))
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "big")
        got = self.slices(part_chars=200, base="HEAD~1", head="HEAD")
        bodies = [Path(self.out, name).read_text(encoding="utf-8") for name, _ in got.parts]
        self.assertGreater(len(bodies), 1)
        for body in bodies:
            self.assertLessEqual(len(body), 200)
            self.assertTrue(body.endswith("\n"))
        self.assertEqual("".join(bodies).strip(), git(self.repo, "diff", "--no-color", "HEAD~1..HEAD").strip())

    def test_names_files_past_the_total_size_as_left_out(self):
        Path(self.repo, "src", "big.py").write_text("".join(f"value_{n:03d} = {n}\n" for n in range(BIG_LINES)))
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "big")
        got = self.slices(max_chars=400, base="master", head="HEAD")
        self.assertEqual(got.left_out, ["src/big.py"])
        self.assertEqual(got.parts, [(AUDIT_DIFF_SLICE_NAME.format(part="01"), ["src/app.py", "a_test.py"])])

    def test_part_and_total_sizes_come_from_the_workspace_pipeline_json(self):
        ws = os.path.join(self.d, "ws")
        os.makedirs(ws)
        Path(ws, "pipeline.local.json").write_text(json.dumps({"auditor_diff_part_chars": 123}))
        part_chars, max_chars = DS.slice_settings(ws)
        self.assertEqual(part_chars, 123)
        self.assertEqual(max_chars, AUDITOR_DIFF_MAX_CHARS)


class GitFailureTest(SliceTestCase):
    def test_unknown_base_writes_no_slice_and_no_error(self):
        got = self.slices(base="no-such-ref")
        self.assertEqual(got.parts, [])
        self.assertFalse(os.path.isdir(self.out) and os.listdir(self.out))

    def test_empty_diff_writes_no_slice(self):
        got = self.slices(base="dev", head="dev")
        self.assertEqual(got.parts, [])
        self.assertFalse(os.path.isdir(self.out) and os.listdir(self.out))


class RangeTest(SliceTestCase):
    def test_commit_on_base_after_branch_point_is_left_out(self):
        git(self.repo, "switch", "-q", "master")
        Path(self.repo, "base_only.py").write_text("y = 3\n")
        git(self.repo, "add", ".")
        git(self.repo, "commit", "-qm", "base moves on")
        got = self.slices()
        listed = [path for _, paths in got.parts for path in paths]
        self.assertIn("src/app.py", listed)
        self.assertNotIn("base_only.py", listed)


class ContextLinesTest(SliceTestCase):
    def test_context_lists_each_slice_with_its_files_near_the_top(self):
        Path(self.out).mkdir()
        out_file = os.path.join(self.out, "audit-context.md")
        with mock.patch.object(C, "lp", return_value=""), contextlib.redirect_stdout(io.StringIO()):
            rc = C.main([self.repo, "--base", "master", "--head", "dev", "--out", out_file, "--no-model"])
        self.assertEqual(rc, 0)
        text = Path(out_file).read_text(encoding="utf-8").splitlines()
        self.assertEqual(text[2], "Diff slices, beside this file (the whole stage diff, code files first, test files last; read these instead of git diff):")
        self.assertEqual(text[3], f"- {AUDIT_DIFF_SLICE_NAME.format(part='01')}: src/app.py, a_test.py")


if __name__ == "__main__":
    unittest.main()
