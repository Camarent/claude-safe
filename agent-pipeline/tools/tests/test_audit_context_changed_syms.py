"""Changed definitions in audit_context._file_section: an existing definition whose body holds an added line is listed like a new one."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from audit import audit_context as C

OUTLINE = ["10:1  function foo", "20:1  function bar", "30:1  function baz"]


def _section(f, added, outline=OUTLINE):
    """_file_section with lp and uses_of patched: outline text for `nav outline`, one caller file for every symbol."""
    fake_lp = mock.Mock(return_value="\n".join(outline))
    fake_uses = mock.Mock(return_value=({"caller.py"}, False))
    with mock.patch.object(C, "lp", fake_lp), mock.patch.object(C, "uses_of", fake_uses):
        lines, nsym = C._file_section("/repo", f, added, 0)
    assert lines is not None  # the outline is never empty here
    return lines, nsym, fake_uses


class ChangedDefinitionTests(unittest.TestCase):
    def test_c1_existing_definition_with_added_body_line_is_listed_as_changed(self):
        # added line 12 sits in the body of foo (10..19); bar and baz are untouched
        lines, nsym, fake_uses = _section("pkg/mod.py", [(12, 13)])
        self.assertEqual(lines[0], "pkg/mod.py +12-13  changed: foo@10")
        self.assertEqual(lines[1], "  foo: 1 files: caller.py")
        self.assertEqual(nsym, 1)
        fake_uses.assert_called_once_with("/repo", "pkg/mod.py", "foo")

    def test_c2_new_definition_is_not_listed_twice_and_pre_definition_line_adds_nothing(self):
        # added 20-21 starts bar and sits in its body: bar is new and listed once; foo's span ends at 20, so foo is not changed; added line 5 is before the first definition
        lines, nsym, fake_uses = _section("pkg/mod.py", [(5, 5), (20, 21)])
        self.assertEqual(lines[0], "pkg/mod.py +5,20-21  new: bar@20")
        self.assertEqual(lines[1:], ["  bar: 1 files: caller.py"])
        self.assertEqual(nsym, 1)
        self.assertEqual([c.args[2] for c in fake_uses.call_args_list], ["bar"])

    def test_c3_test_file_gets_no_symbol_lines(self):
        lines, nsym, fake_uses = _section("tests/test_mod.py", [(12, 13)])
        self.assertEqual(lines, ["tests/test_mod.py +12-13  (test)"])
        self.assertEqual(nsym, 0)
        fake_uses.assert_not_called()


if __name__ == "__main__":
    unittest.main()
