"""Per-run gate TMPDIR: run_tmpdir removes its dir whole (also on an error), the pr-ready gate runner hands it out as TMPDIR."""

import os
import pathlib
import sys
import tempfile
import unittest
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import pr_checks
from pipeline.configuration.limits import QRUN_TMP_BASE, QRUN_TMP_PREFIX
from pipeline.scratch import run_tmpdir

# Short base for the run dirs: the driver's TMPDIR is long, and a child under it can exceed QRUN_TMP_MAX_PATH, which would trigger the fallback these tests do not mean to hit.
_SHORT_BASE = "/tmp"


def _browser_profile(d: str) -> pathlib.Path:
    """Nested subdirs and a file like a browser profile leaves in TMPDIR."""
    cache = pathlib.Path(d, "browser-profile", "cache2")
    cache.mkdir(parents=True)
    (cache / "lock").write_text("x")
    return pathlib.Path(d, "browser-profile")


class RunTmpdirTest(unittest.TestCase):
    def test_dir_exists_during_run_and_is_named_with_prefix_and_pid(self) -> None:
        with tempfile.TemporaryDirectory(dir=_SHORT_BASE) as base, run_tmpdir(base) as d:
            name = pathlib.Path(d).name
            self.assertTrue(name.startswith(f"{QRUN_TMP_PREFIX}{os.getpid()}-"), name)
            self.assertEqual(pathlib.Path(d).parent, pathlib.Path(base))
            _browser_profile(d)
            self.assertTrue(pathlib.Path(d, "browser-profile", "cache2", "lock").is_file())

    def test_dir_and_nested_subdirs_removed_after_normal_end(self) -> None:
        with tempfile.TemporaryDirectory(dir=_SHORT_BASE) as base:
            with run_tmpdir(base) as d:
                _browser_profile(d)
            self.assertFalse(pathlib.Path(d).exists())
            self.assertEqual(list(pathlib.Path(base).iterdir()), [])

    def test_dir_and_nested_subdirs_removed_after_exception(self) -> None:
        with tempfile.TemporaryDirectory(dir=_SHORT_BASE) as base:
            seen = []
            with self.assertRaisesRegex(RuntimeError, "gate blew up"), run_tmpdir(base) as d:
                seen.append(d)
                _browser_profile(d)
                raise RuntimeError("gate blew up")
            self.assertFalse(pathlib.Path(seen[0]).exists())
            self.assertEqual(list(pathlib.Path(base).iterdir()), [])

    def test_missing_base_falls_back_to_the_tempfile_default_dir(self) -> None:
        with tempfile.TemporaryDirectory() as parent:
            base = pathlib.Path(parent, "no-such-dir")
            with run_tmpdir(str(base)) as d:
                self.assertTrue(pathlib.Path(d).is_dir())
                self.assertNotEqual(pathlib.Path(d).parent, base)
                self.assertTrue(pathlib.Path(d).name.startswith(f"{QRUN_TMP_PREFIX}{os.getpid()}-"))
            self.assertFalse(pathlib.Path(d).exists())

    def test_over_length_path_falls_back_and_fallback_dir_removed(self) -> None:
        with tempfile.TemporaryDirectory(dir=_SHORT_BASE) as base:
            with run_tmpdir(base, max_path=len(base)) as d:
                self.assertNotEqual(pathlib.Path(d).parent, pathlib.Path(base))
                self.assertTrue(pathlib.Path(d).is_dir())
            self.assertFalse(pathlib.Path(d).exists())
            self.assertEqual(list(pathlib.Path(base).iterdir()), [])


class RedGateTmpdirTest(unittest.TestCase):
    def test_gate_runs_with_own_tmpdir_removed_after(self) -> None:
        seen = []

        def run_cmd(argv, cwd, timeout, env, **_kw):
            tmp = env["TMPDIR"]
            seen.append(tmp)
            _browser_profile(tmp)
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as repo:
            verdict = pr_checks._red_gate(repo, {}, {"cmd": "scripts/dev.sh check", "name": "check"}, run_cmd, 0)
        self.assertIsNone(verdict)
        self.assertEqual(len(seen), 1)
        self.assertTrue(pathlib.Path(seen[0]).name.startswith(f"{QRUN_TMP_PREFIX}{os.getpid()}-"))
        self.assertEqual(pathlib.Path(seen[0]).parent, pathlib.Path(QRUN_TMP_BASE))
        self.assertFalse(pathlib.Path(seen[0]).exists(), "the gate's TMPDIR must be removed after the gate")

    def test_project_test_env_tmpdir_wins(self) -> None:
        kw = {"env": {"PATH": "/bin"}}
        with tempfile.TemporaryDirectory() as repo:
            cfg = {"test_env": {"TMPDIR": "scratch-here"}}
            self.assertIs(pr_checks._gate_tmp_kw(kw, cfg, repo, "/tmp/x"), kw)


if __name__ == "__main__":
    unittest.main()
