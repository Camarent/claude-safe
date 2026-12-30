import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import docs_links


class DocsLinksTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "b.md").write_text("# Intro\n\ntext\n", encoding="utf-8")
        (self.root / "a.md").write_text(
            "[ok](b.md)\n"
            "[missing](nope.md)\n"
            "[anchor](b.md#intro)\n"
            "[badanchor](b.md#nowhere)\n"
            "`nope.md` is a plain backticked name\n"
            "`[code](gone.md)` is inline code, not a link\n",
            encoding="utf-8",
        )

    def test_a_broken_reference_link_is_reported(self):
        doc = self.root / "r.md"
        doc.write_text('[good]: b.md#intro\n[gone]: <nope.md> "t"\n[web]: https://example.com\n[^1]: a footnote\n[anchor]: b.md#no\n', encoding="utf-8")
        self.assertEqual(docs_links.problems(doc), [f"{doc}: [gone](nope.md): no such file", f"{doc}: [anchor](b.md#no): no such anchor"])

    def test_missing_file_and_missing_anchor_fail_naming_doc_and_link(self):
        errors = docs_links.problems(self.root / "a.md")
        self.assertEqual(len(errors), 2, errors)
        self.assertTrue(any("a.md" in e and "[missing](nope.md)" in e and "no such file" in e for e in errors), errors)
        self.assertTrue(any("a.md" in e and "[badanchor](b.md#nowhere)" in e and "no such anchor" in e for e in errors), errors)

    def test_existing_file_and_existing_anchor_pass(self):
        errors = docs_links.problems(self.root / "a.md")
        self.assertFalse(any("[ok]" in e or "[anchor]" in e for e in errors), errors)

    def test_backticked_names_are_not_checked(self):
        errors = docs_links.problems(self.root / "a.md")
        self.assertFalse(any("nope.md`" in e or "gone.md" in e for e in errors), errors)

    def test_heading_with_inline_code_gives_the_plain_anchor(self):
        (self.root / "d.md").write_text("## The `links` gate\n", encoding="utf-8")
        (self.root / "e.md").write_text("[gate](d.md#the-links-gate)\n[bad](d.md#the--gate)\n", encoding="utf-8")
        errors = docs_links.problems(self.root / "e.md")
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("[bad](d.md#the--gate)", errors[0])
        self.assertIn("no such anchor", errors[0])

    def test_repeated_heading_gets_github_numbered_anchor(self):
        (self.root / "g.md").write_text("## Notes\n\n## Notes\n", encoding="utf-8")
        (self.root / "h.md").write_text("[first](g.md#notes)\n[second](g.md#notes-1)\n[third](g.md#notes-2)\n", encoding="utf-8")
        errors = docs_links.problems(self.root / "h.md")
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("[third](g.md#notes-2)", errors[0])
        self.assertIn("no such anchor", errors[0])

    def test_link_inside_fenced_block_is_not_checked(self):
        (self.root / "f.md").write_text("```\n[x](gone.md)\n```\n", encoding="utf-8")
        self.assertEqual(docs_links.problems(self.root / "f.md"), [])

    def test_main_exit_code_follows_broken_links(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(docs_links.main([str(self.root / "a.md")]), 1)
        (self.root / "c.md").write_text("[ok](b.md)\n", encoding="utf-8")
        self.assertEqual(docs_links.main([str(self.root / "c.md")]), 0)

    def test_missing_argument_exits_1_with_error_line_not_traceback(self):
        missing = self.root / "absent.md"
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(docs_links.main([str(missing)]), 1)
        self.assertIn(f"{missing}: no such file or directory", out.getvalue())


if __name__ == "__main__":
    unittest.main()
