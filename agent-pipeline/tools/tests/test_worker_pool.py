"""worker_pool: every test run on the host takes its workers from one pool sized from the free memory; a run that finds too few waits, for a limited time."""

import contextlib
import io
import multiprocessing
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ptest
import ptest_limits
import qrun
from pipeline import run_memory, worker_pool
from pipeline.configuration.gate_runs import ENV_WORKERS_HELD, WORKER_WAIT_MAX_S
from pipeline.worker_pool import held

NAME = "PIPELINE_TEST_WORKERS"
MB = 512


def _other_job(base, free_workers, has_them, end):
    """Another process on the host that runs tests until END is set."""
    host = worker_pool.Host(base=base, cpus=4, free_mb=lambda: free_workers * MB)
    with held({}, host):
        has_them.set()
        end.wait(30)


class WorkerPoolTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = folder.name
        self.free = 100.0 * MB
        self.now = 0.0
        self.err = io.StringIO()
        redirect = contextlib.redirect_stderr(self.err)
        redirect.__enter__()
        self.addCleanup(redirect.__exit__, None, None, None)

    def sleep(self, seconds):
        self.now += seconds

    def host(self, **kw):
        return worker_pool.Host(
            **{"base": self.base, "cpus": 4, "free_mb": lambda: self.free, "sleep": self.sleep, "clock": lambda: self.now, "used_mb": lambda _pid: 1e9, **kw}
        )

    def test_two_jobs_share_one_pool_and_the_second_waits_for_the_first(self):
        fork = multiprocessing.get_context("fork")
        has_them, end = fork.Event(), fork.Event()
        job = fork.Process(target=_other_job, args=(self.base, 100, has_them, end))
        job.start()
        self.addCleanup(job.join)
        self.addCleanup(end.set)
        self.assertTrue(has_them.wait(30))

        def first_ends(_seconds):
            end.set()
            job.join()

        with held({}, self.host(sleep=first_ends)) as env:  # 4 of the 6 workers are taken: 2 are not enough
            self.assertNotIn(NAME, env)
        self.assertFalse(job.is_alive())
        self.assertIn("waits for 4 test workers: 2 free", self.err.getvalue())

    def test_a_run_waits_while_memory_is_low(self):
        self.free = MB / 2

        def freed(_seconds):
            self.free = 4 * MB

        with held({}, self.host(sleep=freed)) as env:
            self.assertNotIn(NAME, env)
        self.assertIn("256 MB of memory free", self.err.getvalue())

    def test_the_wait_ends_and_the_run_goes_on_with_what_there_is(self):
        for free, count in ((0, "1"), (2 * MB, "2")):
            with self.subTest(free), held({}, self.host(free_mb=lambda free=free: free)) as env:
                self.assertEqual(env[NAME], count)
        self.assertLess(self.now, 2 * WORKER_WAIT_MAX_S + 5)

    def test_the_workers_of_a_run_that_just_started_count_as_used_memory(self):
        self.free = 5 * MB
        with held({}, self.host()), held({}, self.host(used_mb=lambda _pid: 0)) as env:
            self.assertEqual(env[NAME], "1")

    def test_a_run_inside_a_run_and_an_off_setting_hold_nothing(self):
        with held({ENV_WORKERS_HELD: "1"}, self.host()) as env:
            self.assertEqual((env, os.listdir(self.base)), ({}, []))
        with mock.patch.dict(os.environ, {"CS_TEST_WORKER_MB": "0"}), held({}, self.host()) as env:
            self.assertEqual((list(env), os.listdir(self.base)), ([ENV_WORKERS_HELD], []))

    def test_an_unusable_folder_stops_no_run(self):
        Path(self.base, "file").touch()
        with held({}, self.host(base=f"{self.base}/file")) as env:
            self.assertEqual(list(env), [ENV_WORKERS_HELD])

    def test_a_run_of_few_files_takes_no_more_workers_than_files(self):
        with held({}, self.host(), wanted=1) as env, held({}, self.host(), wanted=1), held({}, self.host()) as full:
            self.assertEqual(env[NAME], "1")
            self.assertNotIn(NAME, full)
        self.assertEqual(self.now, 0)

    def test_a_run_of_one_worker_starts_at_once_beside_heavy_runs_that_hold_the_whole_pool(self):
        host = self.host(cpus=8)
        with held({}, host), held({}, host, wanted=4), held({}, host, wanted=1) as env:  # 8 + 4 workers: the pool is empty
            self.assertEqual(env[NAME], "1")
        self.assertEqual((self.now, self.err.getvalue()), (0, ""))

    def test_a_run_of_three_files_starts_on_the_spare_workers_beside_a_full_pool(self):
        host = self.host(cpus=8)
        with held({}, host), held({}, host, wanted=4), held({}, host, wanted=3) as env:
            self.assertEqual(env[NAME], "2")
        self.assertEqual((self.now, self.err.getvalue()), (0, ""))

    def test_a_small_run_waits_when_the_free_memory_does_not_hold_it(self):
        self.free = MB / 2
        with held({}, self.host(), wanted=1) as env:
            self.assertEqual(env[NAME], "1")
        self.assertGreaterEqual(self.now, WORKER_WAIT_MAX_S)

    def test_a_heavy_run_does_not_use_the_spare_workers_of_small_runs(self):
        with held({}, self.host()), held({}, self.host()) as env:  # 4 of 6 are taken, 2 spare ones are free
            self.assertEqual(env[NAME], "2")
        self.assertGreaterEqual(self.now, WORKER_WAIT_MAX_S)

    def test_the_memory_a_run_may_still_take_counts_until_it_uses_it(self):
        for used, count in ((0, "1"), (2 * MB, "3"), (4 * MB, "5")):  # the other run holds 4 workers; 5 * MB are free
            with self.subTest(used), held({}, self.host(cpus=8), wanted=4):
                self.free = 5 * MB
                with held({}, self.host(cpus=8, used_mb=lambda pid, used=used: used if pid == os.getpid() else 0)) as env:
                    self.assertEqual(env[NAME], count)
                self.free = 100.0 * MB

    def test_a_small_run_leaves_the_pool_to_a_heavy_one(self):
        with held({}, self.host(), wanted=2), held({}, self.host(), wanted=2), held({}, self.host()) as env:  # 2 spares, 2 of 6, then 4 of 6
            self.assertNotIn(NAME, env)
        self.assertEqual(self.now, 0)

    def test_the_spare_workers_are_limited_too(self):
        with contextlib.ExitStack() as runs:
            runs.enter_context(held({}, self.host()))
            for _ in range(2 + 2):  # the 2 spare workers, then the last 2 of the pool
                runs.enter_context(held({}, self.host(), wanted=1))
            self.assertEqual(self.now, 0)
            runs.enter_context(held({}, self.host(), wanted=1))
        self.assertGreaterEqual(self.now, WORKER_WAIT_MAX_S)

    def test_a_starting_run_on_a_spare_worker_counts_as_used_memory(self):
        with held({}, self.host()), held({}, self.host(), wanted=2), held({}, self.host(), wanted=1):
            self.free = 7 * MB  # as much as the 7 workers will take
            with held({}, self.host(used_mb=lambda _pid: 0), wanted=1):
                self.assertGreaterEqual(self.now, WORKER_WAIT_MAX_S)

    def test_the_wait_for_workers_counts_in_the_time_limit_of_a_qrun(self):
        @contextlib.contextmanager
        def slow_workers(cmd):
            self.now += 60
            yield cmd, {}

        with (
            mock.patch.object(qrun.time, "monotonic", lambda: self.now),
            mock.patch.object(qrun, "_workers", slow_workers),
            mock.patch.object(qrun, "_timeout", return_value=90),
            mock.patch.object(qrun, "_run", return_value=(["x"], 1)) as run,
            mock.patch.dict(os.environ, {"QRUN_NO_RECORD": "1"}),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            qrun.main(["--log", f"{self.base}/log", "--", "true"])
        self.assertEqual(run.call_args.args[3], 90)

    def test_the_command_of_a_qrun_sees_its_worker_count(self):
        host = self.host(free_mb=lambda: 2 * MB)
        Path(self.base, "pipeline.json").write_text('{"test_runners": ["cs-qrun", "sh "]}', encoding="utf-8")
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.base)
        with (
            mock.patch.object(worker_pool, "Host", return_value=host),
            mock.patch.dict(os.environ, {ENV_WORKERS_HELD: "", NAME: ""}),
            contextlib.redirect_stdout(io.StringIO()) as out,
        ):
            self.assertEqual(qrun.main(["--log", f"{self.base}/log", "--", "sh", "-c", f"echo workers ${NAME}"]), 0)
        self.assertIn("workers 2", out.getvalue())


class PtestAloneTest(unittest.TestCase):
    """ptest started without qrun: it takes its workers and holds the memory limit of one run itself."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.d = folder.name
        for name in ("test_a.py", "test_b.py"):
            Path(self.d, name).write_text(
                "import time, unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.x = bytearray(80 << 20)\n        time.sleep(60)\n",
                encoding="utf-8",
            )

    def test_over_the_memory_limit_it_ends_red_and_starts_no_further_file(self):
        err, watched = io.StringIO(), run_memory.watched
        host = worker_pool.Host(base=f"{self.d}/pool", free_mb=lambda: 100.0 * MB)
        with (
            mock.patch.dict(os.environ, {ENV_WORKERS_HELD: ""}),
            mock.patch.object(worker_pool, "Host", return_value=host),
            mock.patch.object(run_memory, "watched", lambda pid: watched(pid, lambda: 60.0)),
            contextlib.redirect_stderr(err),
        ):
            (res, _), over = ptest_limits.capped(1, lambda jobs, stopped: ptest.run_all(self.d, ["test_a.py", "test_b.py"], None, jobs, stopped))
        self.assertTrue(over)
        self.assertTrue(all(row[1] for row in res), res)
        self.assertIn("over its limit of 60 MB (tool setting run_memory_share)", err.getvalue())
        self.assertIn("not run", str([row for row in res if row[2] == "test_b.py"]))

    def test_a_test_file_sees_the_granted_worker_count(self):
        Path(self.d, "test_a.py").write_text(
            f"import os, unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n        self.assertEqual(os.environ.get({NAME!r}), '2')\n",
            encoding="utf-8",
        )
        host = worker_pool.Host(base=f"{self.d}/pool", cpus=8, free_mb=lambda: 2.0 * MB, sleep=lambda _s: None, clock=iter(range(0, 10**6, 200)).__next__)
        with (
            mock.patch.dict(os.environ, {ENV_WORKERS_HELD: "", NAME: ""}),
            mock.patch.object(worker_pool, "Host", return_value=host),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            (res, _), _ = ptest_limits.capped(8, lambda jobs, stopped: ptest.run_all(self.d, ["test_a.py"], None, jobs, stopped))
        self.assertEqual(res[0][1], 0, res[0][-1])

    def test_ptest_ends_a_stopped_run_with_the_exit_code_of_qrun(self):
        with mock.patch.object(ptest, "capped", return_value=(([], []), True)), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(ptest.main(["--dir", self.d]), 137)


if __name__ == "__main__":
    unittest.main()
