import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import worktree_merge


class SubjectTest(unittest.TestCase):
    def test_no_trailing_newline_and_revert_wraps_a_valid_subject(self):
        self.assertTrue(worktree_merge.subject_ok("feat(x): add thing"))
        self.assertFalse(worktree_merge.subject_ok("feat(x): add thing\n"))
        self.assertTrue(worktree_merge.subject_ok('Revert "feat(x): add thing"'))
        self.assertTrue(worktree_merge.subject_ok('Reapply "Revert "fix(a): do thing""'))
        self.assertFalse(worktree_merge.subject_ok('Revert "whatever goes here"'))
        self.assertFalse(worktree_merge.subject_ok('Revert "feat(x): add thing"\n'))

    def test_predicted_suffix_needs_a_directory_part(self):
        self.assertFalse(worktree_merge.predicted_match("sub/x.py", ["x.py"], ""))
        self.assertTrue(worktree_merge.predicted_match("sub/x.py", ["sub/x.py"], ""))
        self.assertTrue(worktree_merge.predicted_match("x.py", ["pkg/x.py"], "pkg"))
        self.assertTrue(worktree_merge.predicted_match("x.py", ["x.py"], ""))
        self.assertTrue(worktree_merge.predicted_match("x.py", ["sub/x.py"], "pkg/sub"))  # only the suffix rule matches this
        self.assertTrue(worktree_merge.predicted_match("lib/x.py", ["lib/x.py"], "pkg"))

    def test_absolute_predicted_matches_relative_edit(self):
        self.assertTrue(worktree_merge.predicted_match("src/x.py", ["/ws/proj/course-a/src/x.py"], "course-a"))
        self.assertTrue(worktree_merge.predicted_match("course-a/src/x.py", ["/ws/proj/course-a/src/x.py"], ""))
        self.assertTrue(worktree_merge.predicted_match("src/a/x.py", ["/ws/proj/course-a/src"], "course-a"))
        self.assertFalse(worktree_merge.predicted_match("src/y.py", ["/ws/proj/course-a/src/x.py"], "course-a"))
        self.assertFalse(worktree_merge.predicted_match("x.py", ["/ws/proj/x.py"], "other"))

    def test_record_scope_strips_workspace_root(self):
        import json
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            os.makedirs(os.path.join(d, ".work", "s"))
            with open(os.path.join(d, ".work", "s", "t1.md"), "w") as fh:
                fh.write(f"Predicted paths: `{d}/course-a/src/x.py`, `{d}/course-a/doc/`\n")
            worktree_merge._record_scope(d, "s", "t1", "course-a", ["src/x.py", "doc/a.md", "other.py"])
            with open(os.path.join(d, ".work", "s", "metrics.jsonl")) as fh:
                rec = json.loads(fh.readline())
        self.assertEqual(rec["extra"], ["other.py"])


if __name__ == "__main__":
    unittest.main()
