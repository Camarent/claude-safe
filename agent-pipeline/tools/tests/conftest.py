"""pytest session setup: scratch TMPDIR per xdist worker and per test, removed when done.

Tests (and the tools they start as child processes) create temp dirs and never remove them; a few suite runs used up all inodes of a tmpfs /tmp.
`ptest.py` does the same per test file.

Env and tempfile changes are made in pytest_configure and restored in pytest_unconfigure; nothing is set at import time.
Each worker gets a session dir (named with the worker id); each test gets its own dir under the worker dir, removed on teardown even when the test fails.
"""

import os
import shutil
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from tests.support.child_leak import install_start_recorder, live_children, remove_start_recorder, started_pids

# No background `git maintenance` / gc in test repos (same as ptest.py QUIET_GIT).
_GIT_QUIET = {
    "GIT_CONFIG_COUNT": "2",
    "GIT_CONFIG_KEY_0": "gc.auto",
    "GIT_CONFIG_VALUE_0": "0",
    "GIT_CONFIG_KEY_1": "maintenance.auto",
    "GIT_CONFIG_VALUE_1": "false",
}

# Suite-wide env, set once per session in pytest_configure (not at test-module import time).
# PIPELINE_NO_LEADS: skip the first code search in pipeline runs; LOCALDEV_HOME: local model data dir.
_SUITE_ENV = {
    "PIPELINE_NO_LEADS": "1",
    "LOCALDEV_HOME": str(Path(__file__).resolve().parents[1] / "localmodel" / "data"),
}

_session_dir: Path | None = None
_saved_env: dict[str, str | None] = {}
_saved_tempdir: str | None = None


def _worker_id() -> str:
    return os.environ.get("PYTEST_XDIST_WORKER", "main")


def _worker_dir() -> Path:
    if _session_dir is None:
        raise RuntimeError("scratch session dir not set: pytest_configure did not run")
    path = _session_dir / f"w-{_worker_id()}"
    path.mkdir(exist_ok=True)
    return path


def pytest_configure(config: pytest.Config) -> None:
    del config  # pytest hook signature; unused here
    global _session_dir, _saved_tempdir
    _session_dir = Path(tempfile.mkdtemp(prefix=f"ps-{_worker_id()}-"))
    _saved_env.update({key: os.environ.get(key) for key in ("TMPDIR", *_GIT_QUIET, *_SUITE_ENV)})
    _saved_tempdir = tempfile.tempdir
    os.environ["TMPDIR"] = str(_session_dir)
    tempfile.tempdir = str(_session_dir)
    if "GIT_CONFIG_COUNT" not in os.environ:
        os.environ.update(_GIT_QUIET)
    os.environ.update(_SUITE_ENV)
    install_start_recorder()


def pytest_unconfigure(config: pytest.Config) -> None:
    del config  # pytest hook signature; unused here
    global _saved_tempdir
    remove_start_recorder()
    for key, value in _saved_env.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    _saved_env.clear()
    tempfile.tempdir = _saved_tempdir
    _saved_tempdir = None


@pytest.fixture(autouse=True)
def _scratch_tmpdir(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    test_dir = Path(tempfile.mkdtemp(prefix="t-", dir=_worker_dir()))
    monkeypatch.setenv("TMPDIR", str(test_dir))
    monkeypatch.setattr(tempfile, "tempdir", str(test_dir))
    try:
        yield test_dir
    finally:
        shutil.rmtree(test_dir, ignore_errors=True)


def _is_xdist_controller(config: pytest.Config) -> bool:
    return bool(getattr(config.option, "numprocesses", None)) and not hasattr(config, "workerinput")


def pytest_sessionfinish(session, exitstatus):
    del exitstatus  # pytest hook signature; unused here
    if _session_dir is not None:
        shutil.rmtree(_session_dir, ignore_errors=True)
    if _is_xdist_controller(session.config):
        return  # its children are the xdist workers; each worker checks its own
    leaked = live_children(started=started_pids())  # only children this session started; adopted orphans of others are not ours
    if leaked:
        lines = "\n".join(f"  pid {pid}: {cmd[:120]}" for pid, cmd in leaked)
        sys.stderr.write(f"\nleaked child processes at session end (a test started them and did not stop them):\n{lines}\n")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
