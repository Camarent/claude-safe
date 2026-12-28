"""ptest --shard I/N: disjoint shards whose union is every selected file, the slowest files spread over them; --combine and --data-keep."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import ptest
from ptest_shard import parse_shard, shard_files


def sized(names, sizes):
    """{name: size} for the names, in the order given."""
    return dict(zip(names, sizes, strict=True))


class ParseShardTest(unittest.TestCase):
    def test_i_of_n_parses_to_index_and_count(self):
        self.assertEqual(parse_shard("2/5"), (2, 5))

    def test_index_outside_one_to_n_is_refused(self):
        for value in ("0/4", "5/4", "1/0"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_shard(value)

    def test_missing_slash_or_non_integer_is_refused(self):
        for value in ("3", "a/4", "1/x", "", "/2"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                parse_shard(value)


class ShardFilesTest(unittest.TestCase):
    def setUp(self):
        self.names = [f"test_{i}.py" for i in range(11)]
        self.sizes = sized(self.names, [900, 800, 700, 600, 500, 400, 300, 200, 100, 90, 10])

    def split(self, count):
        return [shard_files(self.names, self.sizes, i, count) for i in range(1, count + 1)]

    def test_shards_are_disjoint_and_cover_every_file(self):
        for count in (1, 3, 4, 11, 12):
            with self.subTest(count=count):
                shards = self.split(count)
                flat = [n for shard in shards for n in shard]
                self.assertEqual(sorted(flat), sorted(self.names))
                self.assertEqual(len(flat), len(set(flat)))

    def test_slowest_files_land_in_different_shards(self):
        shards = self.split(4)
        heads = [shard[0] for shard in shards if shard]
        self.assertEqual(heads, self.names[:4])

    def test_shards_are_balanced_by_size(self):
        totals = [sum(self.sizes[n] for n in shard) for shard in self.split(3)]
        self.assertLessEqual(max(totals) - min(totals), max(self.sizes.values()))

    def test_same_input_same_split(self):
        self.assertEqual(self.split(3), self.split(3))

    def test_more_shards_than_files_leaves_some_empty(self):
        shards = self.split(12)
        self.assertEqual(sum(1 for s in shards if not s), 1)


class ShardCliTest(unittest.TestCase):
    def make_tests_dir(self, names):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        for i, name in enumerate(names):
            with open(os.path.join(d.name, name), "w", encoding="utf-8") as f:
                f.write("x" * (i + 1))
        return d.name

    def test_shard_and_data_keep_are_parsed(self):
        a = ptest.build_parser().parse_args(["--shard", "2/4", "--data-keep", "/tmp/keep"])
        self.assertEqual(a.shard, "2/4")
        self.assertEqual(a.data_keep, "/tmp/keep")

    def test_data_keep_and_combine_are_exclusive(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            ptest.build_parser().parse_args(["--data-keep", "a", "--combine", "b"])

    def test_bad_shard_value_exits_through_parser(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            ptest.main(["--shard", "9/4", "--dir", self.make_tests_dir(["test_a.py"])])

    def test_data_keep_with_cov_xml_is_refused(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            ptest.main(["--data-keep", "/tmp/keep", "--cov-xml", "x.xml"])

    def test_shard_runs_only_its_files(self):
        names = [f"test_{c}.py" for c in "abcdef"]
        tests = self.make_tests_dir(names)
        by_size = sorted(names, key=lambda n: -os.path.getsize(os.path.join(tests, n)))
        expected = shard_files(by_size, {n: os.path.getsize(os.path.join(tests, n)) for n in names}, 1, 3)
        with mock.patch.object(ptest, "run_all", return_value=([], False)) as run, contextlib.redirect_stdout(io.StringIO()):
            ptest.main(["--shard", "1/3", "--dir", tests])
        picked = run.call_args[0][1]
        self.assertEqual(sorted(picked), sorted(expected))
        self.assertTrue(picked)


if __name__ == "__main__":
    unittest.main()
