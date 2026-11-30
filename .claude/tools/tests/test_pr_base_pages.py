"""pr_base.json_pages: the shared reader of `gh api --paginate` output: one JSON document per page, concatenated; a page that is not JSON raises the error the caller gives."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_base


class PageError(Exception):
    pass


def fail():
    return PageError("gh api gave no JSON")


class JsonPages(unittest.TestCase):
    def test_two_concatenated_pages_are_both_read(self):
        text = '[{"a": 1}]\n[{"a": 2}]\n'
        self.assertEqual(pr_base.json_pages(text, fail), [[{"a": 1}], [{"a": 2}]])

    def test_bad_json_raises_the_given_error(self):
        with self.assertRaises(PageError) as cm:
            pr_base.json_pages('[{"a": 1}]\n[{"a": ', fail)
        self.assertEqual(str(cm.exception), "gh api gave no JSON")

    def test_empty_text_gives_no_documents(self):
        self.assertEqual(pr_base.json_pages("", fail), [])
        self.assertEqual(pr_base.json_pages(None, fail), [])
        self.assertEqual(pr_base.json_pages("  \n", fail), [])

    def test_second_page_is_not_skipped(self):
        # mutation guard: a reader that stops after the first document drops page two
        docs = pr_base.json_pages('{"n": 1} {"n": 2} {"n": 3}', fail)
        self.assertEqual(docs, [{"n": 1}, {"n": 2}, {"n": 3}])


if __name__ == "__main__":
    unittest.main()
