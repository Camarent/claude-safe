"""Scratch TMPDIR isolation from conftest.py: per-test dirs, worker dir naming, cleanup on failure and session dir removal."""

import importlib.util
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

_HERE = Path(__file__).resolve().parent

# the inner suite runs under a real pytest with the repo conftest: two tests must get different TMPDIRs, a failing test must not leak its dir
_INNER_TEST = """
import tempfile
from pathlib import Path

SEEN = []


def test_fails():
    SEEN.append(tempfile.gettempdir())
    Path("seen.txt").write_text(tempfile.gettempdir())
    assert False


def test_runs_after_failure():
    assert tempfile.gettempdir() != SEEN[0]
    assert Path(tempfile.gettempdir()).is_dir()
    assert not Path(Path("seen.txt").read_text()).exists()
"""


def _pytest_command() -> list[str]:
    """The test runner may be plain python without pytest (ptest): use the pytest on PATH then."""
    if importlib.util.find_spec("pytest") is not None:
        return [sys.executable, "-m", "pytest"]
    found = shutil.which("pytest")
    if found is None:
        raise AssertionError("pytest is needed to check the conftest scratch dirs: install it or put it on PATH")
    return [found]


class ScratchIsolationTest(unittest.TestCase):
    def test_failing_test_tmpdir_and_session_dir_removed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            shutil.copy(_HERE / "conftest.py", tmp_path / "conftest.py")
            (tmp_path / "test_fails.py").write_text(_INNER_TEST)
            inner_tmp = tmp_path / "inner-tmp"
            inner_tmp.mkdir()
            env = {k: v for k, v in __import__("os").environ.items() if k != "PYTEST_XDIST_WORKER"}
            env["TMPDIR"] = str(inner_tmp)
            env["PYTHONPATH"] = str(_HERE.parent)  # the copied conftest imports tests.support
            result = subprocess.run(
                [*_pytest_command(), "-q", "-p", "no:cacheprovider", "test_fails.py"],
                cwd=tmp_path,
                env=env,
                capture_output=True,
                text=True,
                check=False,
                timeout=300,
            )
            self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
            self.assertIn("1 failed, 1 passed", result.stdout)
            seen = Path((tmp_path / "seen.txt").read_text())
            self.assertEqual(seen.parent.parent.parent, inner_tmp)  # test dir / worker dir / session dir
            self.assertTrue(seen.parent.parent.name.startswith("ps-main"))
            self.assertFalse(seen.exists(), "per-test TMPDIR must be removed after a failing test")
            self.assertEqual(list(inner_tmp.iterdir()), [], "session dir must be removed at session end")


if __name__ == "__main__":
    unittest.main()
