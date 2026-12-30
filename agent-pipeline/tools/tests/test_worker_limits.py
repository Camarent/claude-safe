"""worker_limits: a test run of any runner is held to its worker count by env names or an option, and says so when it may not be."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import qrun
from pipeline import worker_limits, worker_pool
from pipeline.configuration import TEST_RUNNERS
from pipeline.configuration.gate_runs import WORKER_BY_ENV

BY_ENV = ("go test ./...", "go -C svc test ./...", "gotestsum", "cargo test", "cargo nextest run", "npx vitest run", "pnpm vitest", "uv run pytest -q", "ctest")
BY_OPTION = {
    "npx jest a.test.ts": "npx jest --maxWorkers=2 a.test.ts",
    "node --test a.mjs": "node --test --test-concurrency=2 a.mjs",
    "pnpm exec playwright test": "pnpm exec playwright test --workers=2",
}
UNKNOWN = ("npm test", "pnpm test", "pnpm --filter web test", "yarn run test:unit", "make test", "scripts/dev.sh test", "./gradlew :app:test", "dotnet test")
OWN_COUNT = ("go test -p 8 ./...", "ctest -j8", "npx jest --maxWorkers=8", "pytest -n 8", "cargo test -- --test-threads=8")


class WorkerLimitsTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.d = folder.name
        self.addCleanup(os.chdir, os.getcwd())
        os.chdir(self.d)

    def limited(self, text, environ=None):
        return worker_limits.limited(text.split(), environ or {}, 2)

    def test_each_runner_of_the_table_is_held_to_the_count(self):
        for text in BY_ENV:
            with self.subTest(text):
                found = self.limited(text)
                self.assertEqual((" ".join(found.cmd), found.note), (text, ""))
                self.assertLessEqual({(name, "2") for name in WORKER_BY_ENV}, set(found.env.items()))
        for text, held_to in BY_OPTION.items():
            with self.subTest(text):
                self.assertEqual((" ".join(self.limited(text).cmd), self.limited(text).note), (held_to, ""))

    def test_a_run_that_may_not_keep_to_the_count_says_so(self):
        for text in (*UNKNOWN, *OWN_COUNT):
            with self.subTest(text):
                self.assertEqual(" ".join(self.limited(text).cmd), text)
                self.assertNotEqual(self.limited(text).note, "")

    def test_every_one_of_them_takes_workers(self):
        for text in (*BY_ENV, *BY_OPTION, *UNKNOWN, *OWN_COUNT):
            with self.subTest(text):
                self.assertTrue(worker_limits.runs_tests(text, TEST_RUNNERS[1:]))
        for text in ("ls", "go build ./...", "pnpm install jest", "pnpm add vitest", "cargo build", "npm ci"):
            with self.subTest(text):
                self.assertFalse(worker_limits.runs_tests(text, TEST_RUNNERS[1:]))

    def test_a_long_run_of_options_is_matched_in_no_time(self):
        started = time.monotonic()
        worker_limits.runs_tests("pnpm " + "-- -x run a " * 2000, TEST_RUNNERS[1:])
        self.assertLess(time.monotonic() - started, 5)

    def test_a_lower_count_of_the_environment_stays(self):
        env = self.limited("cargo test", {"RUST_TEST_THREADS": "1", "GOMAXPROCS": "8"}).env
        self.assertNotIn("RUST_TEST_THREADS", env)
        self.assertEqual(env["GOMAXPROCS"], "2")

    def test_a_count_in_the_configuration_of_the_repo_stays_and_is_named(self):
        for text, path, body, name in (
            ("npx vitest run", "web/vitest.config.ts", "export default { test: { fileParallelism: false } }", "VITEST_MAX_WORKERS"),
            ("cargo test", ".cargo/config.toml", '[env]\nRUST_TEST_THREADS = "1"', "RUST_TEST_THREADS"),
            ("cargo nextest run", ".config/nextest.toml", "[profile.default]\ntest-threads = 1", "NEXTEST_TEST_THREADS"),
        ):
            with self.subTest(text):
                file = Path(self.d, path)
                file.parent.mkdir(exist_ok=True)
                file.write_text(body, encoding="utf-8")
                subprocess.run(["git", "init", "-q"], cwd=self.d, check=True)
                subprocess.run(["git", "add", "."], cwd=self.d, check=True)
                found = self.limited(text)
                self.assertNotIn(name, found.env)
                self.assertIn("own worker count", found.note)

    def test_the_files_a_command_names_are_counted(self):
        os.mkdir("tests")
        for text, count in (
            ("pytest tests/a.py tests/b.py", 2),
            ("python3 -I tools/ptest.py test_a.py", 1),
            ("npm test -- a.test.ts", 1),
            ("npx vitest run --config vitest.config.ts", None),
            ("pytest tests a.py", None),
            ("go test ./...", None),
            ("cargo test", None),
        ):
            with self.subTest(text):
                self.assertEqual(worker_limits.named_files(text.split()), count)

    def test_a_qrun_gives_the_count_to_the_command(self):
        host = worker_pool.Host(base=f"{self.d}/pool", cpus=8, free_mb=lambda: 2 * 512.0, sleep=lambda _s: None, clock=iter(range(0, 10**6, 200)).__next__)
        err = io.StringIO()
        with (
            mock.patch.object(worker_pool, "Host", return_value=host),
            mock.patch.dict(os.environ, {"PIPELINE_WORKERS_HELD": "", "PIPELINE_TEST_WORKERS": "", "GOMAXPROCS": ""}),
            contextlib.redirect_stderr(err),
        ):
            with qrun._workers(["npx", "jest"]) as (cmd, env):
                self.assertEqual((cmd, env["GOMAXPROCS"]), (["npx", "jest", "--maxWorkers=2"], "2"))
            with qrun._workers(["npm", "test"]):
                self.assertIn("more than 2 test workers may run", err.getvalue())
            with qrun._workers(["go", "build"]) as found:
                self.assertEqual(found, (["go", "build"], {}))


if __name__ == "__main__":
    unittest.main()
