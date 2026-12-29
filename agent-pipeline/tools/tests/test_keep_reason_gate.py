"""KEEP-reason gate: every suppression mark in a comment (noqa, ruff: noqa, nosec B<id>, type: ignore) states its reason after '# KEEP: '."""

import io
import os
import re
import tokenize
import unittest

from repo_layout import pipeline_src

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
SCAN_ROOTS = [os.path.join(str(pipeline_src(__file__)), "tools"), os.path.join(REPO, "scripts")]
SELF = os.path.abspath(__file__)
KEEP_MARK = "# KEEP: "
MARK = re.compile(r"#\s*(?:ruff:\s*)?noqa\b|#\s*nosec\b|#\s*type:\s*ignore\b")
NOSEC_WITHOUT_ID = re.compile(r"#\s*nosec\b(?!\s*:?\s*B\d)")


def missing_keep_reason(comment):
    """True when a comment holds a suppression mark with no non-empty '# KEEP: ' reason after its last mark, or a nosec mark with no B id."""
    marks = list(MARK.finditer(comment))
    if not marks:
        return False
    if NOSEC_WITHOUT_ID.search(comment):
        return True
    tail = comment[marks[-1].end() :]
    return not tail.partition(KEEP_MARK)[2].strip()


def _source_violations(source):
    """-> the line numbers of the comment tokens in source that lack a KEEP reason; string literals never count."""
    comments = (tok for tok in tokenize.generate_tokens(io.StringIO(source).readline) if tok.type == tokenize.COMMENT)
    return [tok.start[0] for tok in comments if missing_keep_reason(tok.string)]


def _violations():
    """Return 'path:lineno' for each comment that lacks a KEEP reason, skipping this file."""
    found: list[str] = []
    for root_dir in SCAN_ROOTS:
        if not os.path.isdir(root_dir):
            continue
        for dirpath, _, files in os.walk(root_dir):
            for name in files:
                path = os.path.join(dirpath, name)
                if not name.endswith(".py") or os.path.abspath(path) == SELF:
                    continue
                with open(path, encoding="utf-8") as fh:
                    source = fh.read()
                found.extend(f"{os.path.relpath(path, REPO)}:{lineno}" for lineno in _source_violations(source))
    return found


class KeepReasonGateTest(unittest.TestCase):
    def test_every_suppression_mark_has_keep_reason(self):
        self.assertEqual(_violations(), [])

    def test_suppression_without_keep_reason_is_reported(self):
        self.assertTrue(missing_keep_reason("# noqa: BLE001\n"))

    def test_suppression_with_keep_reason_passes(self):
        self.assertFalse(missing_keep_reason("# noqa: BLE001  # KEEP: fail open\n"))

    def test_line_without_suppression_is_ignored(self):
        self.assertFalse(missing_keep_reason("# plain comment\n"))

    def test_bare_noqa_without_keep_reason_is_reported(self):
        self.assertTrue(missing_keep_reason("# noqa\n"))

    def test_file_wide_ruff_noqa_without_keep_reason_is_reported(self):
        self.assertTrue(missing_keep_reason("# ruff: noqa\n"))

    def test_type_ignore_without_keep_reason_is_reported(self):
        self.assertTrue(missing_keep_reason("# type: ignore[assignment]\n"))

    def test_nosec_without_keep_reason_is_reported(self):
        self.assertTrue(missing_keep_reason("# nosec B101\n"))

    def test_nosec_without_b_id_is_reported(self):
        self.assertTrue(missing_keep_reason("# nosec  # KEEP: fixture reason\n"))

    def test_nosec_with_b_id_and_keep_reason_passes(self):
        self.assertFalse(missing_keep_reason("# nosec B101  # KEEP: fixture reason\n"))

    def test_empty_keep_reason_is_reported(self):
        self.assertTrue(missing_keep_reason("# noqa: F401  # KEEP:  \n"))

    def test_mark_inside_string_literal_is_not_reported(self):
        self.assertEqual(_source_violations('x = "import os  # noqa"\n'), [])

    def test_mark_in_real_comment_is_reported(self):
        self.assertEqual(_source_violations("x = 1\n# noqa\n"), [2])


if __name__ == "__main__":
    unittest.main()
