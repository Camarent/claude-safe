"""No test or agent run changes the real queue of the main checkout. A wake without a queue store refuses; the loop and backlog tests run in a child interpreter whose audit hook records every write to that queue file (the trap's self-check proves it records); an agent's python path to the store is refused by the guard."""

import dataclasses
import glob
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

import cmd_guard
import ptest
from cmd_guard_rules import backlog_why
from pipeline.backlog_file import main_checkout
from pipeline.backlog_wake import RunRefusedError, run_chosen, wake
from pipeline.configuration import BACKLOG_NOTES_PATH, BACKLOG_PYTHON_WORD, BACKLOG_SCRIPT, BACKLOG_WRAPPER
from tests.backlog_test_fakes import FakeGit, FakePorts, _add, _project, _settings, _store

TESTS_DIR = Path(__file__).resolve().parent
TOOLS_DIR = TESTS_DIR.parent

# The child interpreter: an audit hook logs each write-like event on the target path, then the runner. The hook only appends to a list.
CHILD = """
import atexit, json, os, sys
record, target, runner, *args = sys.argv[1:]
hits = []
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
WRITE_EVENTS = ("os.rename", "os.replace", "os.remove", "os.unlink", "os.truncate")


def is_target(value):
    if not isinstance(value, (str, bytes, os.PathLike)):
        return False
    text = os.fsdecode(value)
    return os.path.basename(text) == os.path.basename(target) and os.path.realpath(text) == target


def hook(event, values):
    if event == "open":
        path, mode, flags = values
        writes = (isinstance(mode, str) and any(c in mode for c in "wax+")) or (isinstance(flags, int) and flags & WRITE_FLAGS)
        if writes and is_target(path):
            hits.append([event, os.fsdecode(path)])
    elif event in WRITE_EVENTS and any(is_target(v) for v in values[:2]):
        hits.append([event, os.fsdecode(values[0])])


def dump():
    with open(record, "w", encoding="utf-8") as out:
        json.dump(hits, out)


sys.addaudithook(hook)
atexit.register(dump)
if runner == "probe":
    with open(target, "w", encoding="utf-8") as out:
        out.write("probe")
else:
    import pytest
    sys.exit(pytest.main(["-q", "-p", "no:cacheprovider", *args]))
"""


def _run_child(target: Path, runner: str, *args: str) -> tuple[list, subprocess.CompletedProcess]:
    """-> (the writes the child recorded to TARGET, the child process). RUNNER `probe` writes TARGET; `pytest` runs the test files ARGS. The child runs isolated with a temp HOME."""
    with tempfile.TemporaryDirectory() as home:
        record = Path(home) / "writes.json"
        env = {**os.environ, "HOME": home}
        done = subprocess.run(
            [sys.executable, "-I", "-c", CHILD, str(record), str(target.resolve()), runner, *args],
            cwd=TESTS_DIR,
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )
        return json.loads(record.read_text(encoding="utf-8")), done


def _real_queue() -> Path:
    """-> the queue file of the main checkout that holds these tests: the one no test may write."""
    return main_checkout(TESTS_DIR) / BACKLOG_NOTES_PATH


class QueueIsolationTest(unittest.TestCase):
    def test_c1_wake_without_store_refuses_and_starts_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _project(Path(tmp))
            entry = _add(_store(repo), "a problem")
            ports = FakePorts()
            settings = dataclasses.replace(_settings(FakeGit()), store=None)
            with self.assertRaises(RunRefusedError):
                wake(repo, ports.as_ports(), settings)
            with self.assertRaises(RunRefusedError):
                run_chosen(repo, [entry], ports.as_ports(), settings)
            self.assertEqual(ports.commands, [])
            self.assertEqual(ports.sessions, [])

    def test_c1_wake_takes_its_queue_store_from_the_caller(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = _project(Path(tmp))
            handed = []

            def store(folder: Path):
                handed.append(folder)
                return _store(repo)

            wake(repo, FakePorts().as_ports(), dataclasses.replace(_settings(FakeGit()), store=store))
            self.assertEqual(handed, [repo])

    def test_c2_loop_and_backlog_tests_write_no_real_queue(self):
        tests = sorted(glob.glob(str(TESTS_DIR / "test_backlog_*.py")))
        hits, done = _run_child(_real_queue(), "pytest", *tests)
        self.assertEqual(done.returncode, 0, done.stdout[-2000:])
        self.assertIn("passed", done.stdout)
        self.assertEqual(hits, [], "a test wrote the real queue of the main checkout")

    def test_c3_trap_records_a_write_to_a_temp_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / BACKLOG_NOTES_PATH
            target.parent.mkdir(parents=True)
            hits, done = _run_child(target, "probe")
            self.assertEqual(done.returncode, 0, done.stderr[-2000:])
            self.assertEqual(hits, [["open", str(target)]])

    def test_every_write_of_a_test_process_to_the_trapped_queue_raises_and_changes_nothing(self):
        script = """
import os, shutil, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from pipeline import queue_trap
target = Path(sys.argv[2])
other = target.with_name("other.md")
queue_trap.arm(str(target))
for write in (
    lambda: target.write_text("x"), lambda: open(target, "a"), lambda: open(target, "r+"), lambda: os.replace(other, target), lambda: shutil.copyfile(other, target),
    lambda: target.unlink(), lambda: os.truncate(target, 0), lambda: os.open(target, os.O_RDWR),
):
    try:
        write()
    except PermissionError as err:
        assert "its own store" in str(err)
    else:
        raise SystemExit("a write passed the trap")
other.write_text(target.read_text() + "a read and a write next to it pass")
"""
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp).resolve() / "backlog.md"
            target.write_text("the queue", encoding="utf-8")
            (target.parent / "other.md").write_text("other", encoding="utf-8")
            done = subprocess.run([sys.executable, "-I", "-c", script, str(TOOLS_DIR), str(target)], capture_output=True, text=True, check=False)
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            self.assertEqual(target.read_text(encoding="utf-8"), "the queue")

    def test_a_folder_move_and_a_started_writer_are_trapped_too(self):
        script = """
import os, shutil, subprocess, sys
sys.path.insert(0, sys.argv[1])
from pipeline import queue_trap
target = sys.argv[2]
folder = os.path.dirname(target)
queue_trap.arm(target)
fd = os.open(folder, os.O_RDONLY)
for write in (
    lambda: os.rename(folder, folder + "2"), lambda: shutil.rmtree(folder), lambda: os.rename("other.md", "backlog.md", src_dir_fd=fd, dst_dir_fd=fd),
    lambda: subprocess.run(["sed", "-i", "1d", target]), lambda: subprocess.run(f"echo x >> {target}", shell=True), lambda: os.system(f"rm {target}"),
    lambda: subprocess.run(["bash", "-c", "echo x > backlog.md"], cwd=folder),
):
    try:
        write()
    except PermissionError as err:
        assert "its own store" in str(err)
    else:
        raise SystemExit("a write passed the trap")
subprocess.run(["cat", target], check=True, stdout=subprocess.DEVNULL)
subprocess.run([sys.executable, "-c", "pass", target], check=True)
"""
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp).resolve() / "notes" / "backlog.md"
            target.parent.mkdir()
            target.write_text("the queue", encoding="utf-8")
            (target.parent / "other.md").write_text("other", encoding="utf-8")
            done = subprocess.run([sys.executable, "-I", "-c", script, str(TOOLS_DIR), str(target)], capture_output=True, text=True, check=False)
            self.assertEqual((done.returncode, done.stderr), (0, ""))
            self.assertEqual(target.read_text(encoding="utf-8"), "the queue")

    def test_ptest_arms_the_trap_with_the_real_queue_of_the_main_checkout(self):
        self.assertEqual(ptest.QUEUE_FILE, str(_real_queue().resolve()))
        with tempfile.TemporaryDirectory() as tmp:
            queue = Path(tmp).resolve() / "backlog.md"
            (Path(tmp) / "test_probe.py").write_text(
                f"import unittest\nfrom pathlib import Path\nclass T(unittest.TestCase):\n    def test_a(self):\n        Path({str(queue)!r}).write_text('x')\n",
                encoding="utf-8",
            )
            with mock.patch.object(ptest, "QUEUE_FILE", str(queue)):
                result = ptest.run_file(tmp, "test_probe.py")
            self.assertIn("a test wrote the real backlog queue", result[-1])
            self.assertFalse(queue.exists())

    def test_c4_agent_python_path_to_the_store_is_refused(self):
        script = str(TOOLS_DIR / BACKLOG_SCRIPT)
        denied = [
            f"{BACKLOG_PYTHON_WORD} -I {script} close 3",
            f'{BACKLOG_PYTHON_WORD} -I -c \'from pipeline.backlog_file import backlog_store; backlog_store(".").add("nit", "p", "d")\'',
            f'{BACKLOG_PYTHON_WORD} -c "from pipeline.backlog_file import BacklogStore"',
        ]
        for cmd in denied:
            with self.subTest(cmd=cmd):
                self.assertNotEqual(backlog_why([cmd]), "")
                self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "backlog")

    def test_c4_agent_add_and_list_pass_the_guard(self):
        script = str(TOOLS_DIR / BACKLOG_SCRIPT)
        allowed = [
            f"{BACKLOG_PYTHON_WORD} -I {script} add --kind nit --problem p --done d",
            f"{BACKLOG_PYTHON_WORD} -I {script} list",
            f"{BACKLOG_WRAPPER} list",
            f"{BACKLOG_PYTHON_WORD} -c 'print(1)'",
        ]
        for cmd in allowed:
            with self.subTest(cmd=cmd):
                self.assertEqual(backlog_why([cmd]), "")


if __name__ == "__main__":
    unittest.main()
