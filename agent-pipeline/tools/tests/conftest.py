"""pytest session setup: scratch TMPDIR per xdist worker and per test, removed when done.

Tests (and the tools they start as child processes) create temp dirs and never remove them; a few suite runs used up all inodes of a tmpfs /tmp.
`ptest.py` does the same per test file.

Env and tempfile changes are made in pytest_configure and restored in pytest_unconfigure; nothing is set at import time.
Each worker gets a session dir (named with the worker id); each test gets its own dir under the worker dir, removed on teardown even when the test fails.
"""

import os
import shutil
import sqlite3
import sys
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from pipeline.cmd_trap import CALL_PREVIEW, logged_calls, trapped_path, write_trap
from pipeline.configuration import DRIVER_STEP_ENV, ENV_NO_INDEX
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
# ENV_NO_INDEX: no detached background indexer (warm_index) may start during the suite.
_SUITE_ENV = {
    "PIPELINE_NO_LEADS": "1",
    "LOCALDEV_HOME": str(Path(__file__).resolve().parents[1] / "localmodel" / "data"),
    ENV_NO_INDEX: "1",
}

# Unit-gate markers, deselected by `scripts/dev.sh pytest` (-m "not db and not integration"):
# a test under the integration folder is marked `integration` by path, a test using the `db` fixture is marked `db`.
INTEGRATION_MARKER = "integration"
INTEGRATION_DIR = Path(__file__).resolve().parent / "integration"
DB_MARKER = "db"
DB_FIXTURE = "db"


@dataclass
class _SessionState:
    """Session-wide state of the pytest run, kept in one holder so no module global is rebound."""

    session_dir: Path | None = None
    trap_log: Path | None = None  # calls of the trapped claude and gh commands, read at session end
    trap_charged: int = 0  # trap-log lines already charged to a test by the per-test check
    saved_env: dict[str, str | None] = field(default_factory=dict)
    saved_tempdir: str | None = None


_session = _SessionState()


def _worker_id() -> str:
    return os.environ.get("PYTEST_XDIST_WORKER", "main")


def _worker_dir() -> Path:
    if _session.session_dir is None:
        raise RuntimeError("scratch session dir not set: pytest_configure did not run")
    path = _session.session_dir / f"w-{_worker_id()}"
    path.mkdir(exist_ok=True)
    return path


def pytest_configure(config: pytest.Config) -> None:
    del config  # pytest hook signature; unused here
    _session.session_dir = Path(tempfile.mkdtemp(prefix=f"ps-{_worker_id()}-"))
    _session.saved_env.update({key: os.environ.get(key) for key in ("TMPDIR", "PATH", *_GIT_QUIET, *_SUITE_ENV, *DRIVER_STEP_ENV)})
    _session.saved_tempdir = tempfile.tempdir
    os.environ["TMPDIR"] = str(_session.session_dir)
    tempfile.tempdir = str(_session.session_dir)
    if "GIT_CONFIG_COUNT" not in os.environ:
        os.environ.update(_GIT_QUIET)
    os.environ.update(_SUITE_ENV)
    for key in DRIVER_STEP_ENV:  # a suite run by a driver step: the tests assert the agent-side defaults
        os.environ.pop(key, None)
    trap_dir = _session.session_dir / "trap"
    trap_dir.mkdir()
    _session.trap_log = write_trap(trap_dir)
    os.environ["PATH"] = trapped_path(trap_dir, os.environ.get("PATH"))
    install_start_recorder()


def pytest_unconfigure(config: pytest.Config) -> None:
    del config  # pytest hook signature; unused here
    _session.trap_log = None
    remove_start_recorder()
    for key, value in _session.saved_env.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    _session.saved_env.clear()
    tempfile.tempdir = _session.saved_tempdir
    _session.saved_tempdir = None


def _charge_trapped_calls() -> None:
    """Fail the running test when it let a real claude/gh call through. Per test, not only at session end: an xdist worker's session exitstatus does not reach the controller, a failed test does."""
    if _session.trap_log is None:
        return
    calls = logged_calls(_session.trap_log)
    new = calls[_session.trap_charged :]
    _session.trap_charged = len(calls)
    if new:
        lines = "\n".join(f"  {call[:CALL_PREVIEW]}" for call in new)
        raise RuntimeError(f"claude or gh was called for real during this test (inject a fake instead):\n{lines}")


@pytest.fixture
def db() -> Iterator[sqlite3.Connection]:
    """In-memory scratch database; tests using it are auto-marked `db` and deselected from the unit gate."""
    con = sqlite3.connect(":memory:")
    try:
        yield con
    finally:
        con.close()


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Auto-mark for the unit gate: `db` on every test using the DB fixture, `integration` on the integration folder."""
    del config  # pytest hook signature; unused here
    for item in items:
        if isinstance(item, pytest.Function) and DB_FIXTURE in item.fixturenames:
            item.add_marker(DB_MARKER)
        if INTEGRATION_DIR in Path(item.path).parents:
            item.add_marker(INTEGRATION_MARKER)


@pytest.fixture(autouse=True)
def _scratch_tmpdir(monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    test_dir = Path(tempfile.mkdtemp(prefix="t-", dir=_worker_dir()))
    monkeypatch.setenv("TMPDIR", str(test_dir))
    monkeypatch.setattr(tempfile, "tempdir", str(test_dir))
    try:
        yield test_dir
    finally:
        shutil.rmtree(test_dir, ignore_errors=True)
        _charge_trapped_calls()


def _is_xdist_controller(config: pytest.Config) -> bool:
    return bool(getattr(config.option, "numprocesses", None)) and not hasattr(config, "workerinput")


def pytest_sessionfinish(session, exitstatus):
    del exitstatus  # pytest hook signature; unused here
    trapped = logged_calls(_session.trap_log) if _session.trap_log is not None else []  # read before the session dir (and the log) is removed
    if _session.session_dir is not None:
        shutil.rmtree(_session.session_dir, ignore_errors=True)
    if trapped:
        lines = "\n".join(f"  {call[:CALL_PREVIEW]}" for call in trapped)
        sys.stderr.write(f"\nclaude or gh was called for real during the run (a test must inject its own fake):\n{lines}\n")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
    if _is_xdist_controller(session.config):
        return  # its children are the xdist workers; each worker checks its own
    leaked = live_children(started=started_pids())  # only children this session started; adopted orphans of others are not ours
    if leaked:
        lines = "\n".join(f"  pid {pid}: {cmd[:120]}" for pid, cmd in leaked)
        sys.stderr.write(f"\nleaked child processes at session end (a test started them and did not stop them):\n{lines}\n")
        session.exitstatus = pytest.ExitCode.TESTS_FAILED
