"""pipeline.gate_workers: the per-step test worker env (host CPUs shared by the steps running at once) and ptest's --jobs default lowered by PIPELINE_TEST_WORKERS. Env changes go through mock.patch.dict, so the process env is restored after each case."""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ptest
from pipeline import gate_workers
from pipeline.configuration import ENV_TEST_WORKERS, TEST_WORKER_ENV_NAMES


class EnvTest(unittest.TestCase):
    def test_every_worker_name_gets_the_share(self):
        cases = [
            ("16 cpus, 1 step", 16, 1, "16"),
            ("16 cpus, 5 steps", 16, 5, "3"),
            ("4 cpus, 8 steps, share below 1", 4, 8, "1"),
            ("8 cpus, 0 steps counts as 1", 8, 0, "8"),
        ]
        for label, cpus, parallel, want in cases:
            with self.subTest(label):
                got = gate_workers.env(parallel, cpus=cpus)
                self.assertEqual(got, dict.fromkeys(TEST_WORKER_ENV_NAMES, want))

    def test_names_are_the_pipeline_and_xdist_worker_vars(self):
        self.assertEqual(TEST_WORKER_ENV_NAMES, (ENV_TEST_WORKERS, "PYTEST_XDIST_AUTO_NUM_WORKERS"))
        self.assertEqual(ENV_TEST_WORKERS, "PIPELINE_TEST_WORKERS")


class JobsDefaultTest(unittest.TestCase):
    def test_unset_or_unusable_value_keeps_the_cap(self):
        for label, value in [("unset", None), ("empty", ""), ("text", "many"), ("zero", "0"), ("negative", "-2")]:
            with self.subTest(label):
                environ = {} if value is None else {ENV_TEST_WORKERS: value}
                self.assertEqual(gate_workers.jobs_default(environ, 32), 32)

    def test_positive_value_lowers_the_cap(self):
        self.assertEqual(gate_workers.jobs_default({ENV_TEST_WORKERS: "3"}, 32), 3)

    def test_value_above_the_cap_keeps_the_cap(self):
        self.assertEqual(gate_workers.jobs_default({ENV_TEST_WORKERS: "64"}, 8), 8)


class RaisedTest(unittest.TestCase):
    def test_share_below_the_minimum_is_raised_to_it(self):
        got = gate_workers.raised({ENV_TEST_WORKERS: "1"}, 4, cpus=8)
        self.assertEqual(got, dict.fromkeys(TEST_WORKER_ENV_NAMES, "4"))

    def test_minimum_never_exceeds_the_cpus(self):
        got = gate_workers.raised({ENV_TEST_WORKERS: "1"}, 4, cpus=2)
        self.assertEqual(got, dict.fromkeys(TEST_WORKER_ENV_NAMES, "2"))

    def test_nothing_to_raise(self):
        for label, value in [("unset", None), ("text", "many"), ("zero", "0"), ("at the minimum", "4"), ("above", "6")]:
            with self.subTest(label):
                environ = {} if value is None else {ENV_TEST_WORKERS: value}
                self.assertEqual(gate_workers.raised(environ, 4, cpus=8), {})


class PtestJobsTest(unittest.TestCase):
    def test_ptest_default_follows_pipeline_test_workers(self):
        with mock.patch.dict(os.environ, {ENV_TEST_WORKERS: "2"}):
            self.assertEqual(ptest.build_parser().parse_args([]).jobs, 2)

    def test_explicit_jobs_wins_over_pipeline_test_workers(self):
        with mock.patch.dict(os.environ, {ENV_TEST_WORKERS: "2"}):
            self.assertEqual(ptest.build_parser().parse_args(["--jobs", "5"]).jobs, 5)


if __name__ == "__main__":
    unittest.main()
