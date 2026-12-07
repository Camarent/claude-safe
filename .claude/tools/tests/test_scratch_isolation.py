"""Scratch TMPDIR isolation from conftest.py: per-test dirs, worker dir naming, cleanup on failure and session dir removal."""

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_FIRST_TMPDIR: list[str] = []

_INNER_TEST = """
import tempfile
from pathlib import Path


def test_fails():
    Path("seen.txt").write_text(tempfile.gettempdir())
    assert False


def test_runs_after_failure():
    assert not Path(Path("seen.txt").read_text()).exists()
"""


def test_first_test_records_its_tmpdir() -> None:
    assert os.environ["TMPDIR"] == tempfile.gettempdir()
    _FIRST_TMPDIR.append(tempfile.gettempdir())
    assert Path(tempfile.gettempdir()).is_dir()


def test_second_test_gets_other_tmpdir() -> None:
    assert _FIRST_TMPDIR, "first test must run before this one"
    assert tempfile.gettempdir() != _FIRST_TMPDIR[0]
    assert Path(tempfile.gettempdir()).is_dir()


def test_tmpdir_sits_under_worker_dir_named_with_worker_id() -> None:
    worker = os.environ.get("PYTEST_XDIST_WORKER", "main")
    parent = Path(tempfile.gettempdir()).parent
    assert parent.name == f"worker-{worker}"


def test_failing_test_tmpdir_and_session_dir_removed(tmp_path: Path) -> None:
    shutil.copy(_HERE / "conftest.py", tmp_path / "conftest.py")
    (tmp_path / "test_fails.py").write_text(_INNER_TEST)
    inner_tmp = tmp_path / "inner-tmp"
    inner_tmp.mkdir()
    env = {**os.environ, "TMPDIR": str(inner_tmp)}
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "test_fails.py"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert "1 failed, 1 passed" in result.stdout, result.stdout
    seen = Path((tmp_path / "seen.txt").read_text())
    assert seen.parent.parent.parent == inner_tmp  # test dir / worker dir / session dir
    assert not seen.exists(), "per-test TMPDIR must be removed after a failing test"
    assert list(inner_tmp.iterdir()) == [], "session dir must be removed at session end"
