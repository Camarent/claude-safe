"""ptest --shuffle: the seed sets the file order, never the selected set; the seed is printed first."""

import contextlib
import io
import os
import sys
import tempfile
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import ptest

PATTERNS = ["test_*.py"]


def synthetic_tests_dir(test_case, count):
    """A tests dir with count test files of distinct sizes, removed at test end."""
    d = tempfile.TemporaryDirectory()
    test_case.addCleanup(d.cleanup)
    for i in range(count):
        with open(os.path.join(d.name, f"test_{i:02d}.py"), "w", encoding="utf-8") as f:
            f.write("#" * (i + 1) + "\n")
    return d.name


class ShuffleOrderTest(unittest.TestCase):
    def setUp(self):
        self.tests_dir = synthetic_tests_dir(self, 10)

    def test_same_seed_gives_same_order(self):
        first = ptest.select_files(self.tests_dir, PATTERNS, seed=1)
        second = ptest.select_files(self.tests_dir, PATTERNS, seed=1)
        self.assertEqual(first, second)

    def test_different_seeds_give_different_orders(self):
        one = ptest.select_files(self.tests_dir, PATTERNS, seed=1)
        two = ptest.select_files(self.tests_dir, PATTERNS, seed=2)
        self.assertNotEqual(one, two)

    def test_shuffle_keeps_the_selected_set(self):
        plain = ptest.select_files(self.tests_dir, PATTERNS)
        shuffled = ptest.select_files(self.tests_dir, PATTERNS, seed=3)
        self.assertEqual(sorted(shuffled), sorted(plain))
        self.assertEqual(len(shuffled), 10)

    def test_no_seed_keeps_largest_first_order(self):
        names = ptest.select_files(self.tests_dir, PATTERNS)
        self.assertEqual(names, sorted(names, key=lambda n: -os.path.getsize(os.path.join(self.tests_dir, n))))


class ShuffleOptionTest(unittest.TestCase):
    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = ptest.main(argv)
            except SystemExit as exit_info:
                rc = exit_info.code
        return rc, out.getvalue(), err.getvalue()

    def test_given_seed_is_printed_first(self):
        d = synthetic_tests_dir(self, 2)
        rc, out, _ = self.run_main(["--dir", d, "--shuffle", "7", "test_none.py"])
        self.assertEqual(rc, 1)
        self.assertEqual(out.splitlines()[0], "ptest: shuffle seed 7")

    def test_bare_shuffle_draws_and_prints_a_seed(self):
        d = synthetic_tests_dir(self, 2)
        rc, out, _ = self.run_main(["--dir", d, "test_none.py", "--shuffle"])
        self.assertEqual(rc, 1)
        first = out.splitlines()[0]
        self.assertTrue(first.startswith("ptest: shuffle seed "), first)
        self.assertGreater(int(first.rsplit(" ", 1)[1]), 0)

    def test_no_option_prints_no_seed(self):
        d = synthetic_tests_dir(self, 2)
        _, out, _ = self.run_main(["--dir", d, "test_none.py"])
        self.assertNotIn("shuffle seed", out)

    def test_non_integer_seed_is_a_usage_error(self):
        d = synthetic_tests_dir(self, 2)
        rc, _, err = self.run_main(["--dir", d, "--shuffle", "abc", "test_none.py"])
        self.assertEqual(rc, 2)
        self.assertIn("--shuffle needs an integer seed", err)


if __name__ == "__main__":
    unittest.main()
