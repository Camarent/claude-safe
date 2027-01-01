"""The run notice: one start and one end message per driver run, the forms that name a run, the marker of the process, the batch and dry-run cases, and every error case that must not change the exit code."""

import fcntl
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from pathlib import Path

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS_DIR)
from pipeline import run_notice
from pipeline.claude import session_env
from pipeline.configuration import (
    BACKLOG_LOOP_LOCK_FILE,
    BACKLOG_LOOP_STATE_DIR,
    BACKLOG_SECRET_CHAT_KEY,
    BACKLOG_SECRET_TOKEN_KEY,
    BLOCKED_FILE,
    ENV_AGENT_SESSION,
    ENV_BACKLOG_BATCH,
    ENV_RUN_NOTICE,
    EXIT_BLOCKED,
    FEATURE_LOCK,
    FIXER_ENABLED_KEY,
    FIXER_KEY,
    FIXER_MAX_RUNS_DEFAULT,
    FIXER_MAX_RUNS_KEY,
    LIVE_LOG_FILE,
    METRICS_LOG,
    NO_FIXER_FLAG,
    STAGE_LOCK,
    WEBTEST_SKIP_MARK,
    WEBTEST_STEP,
    WORK_DIR,
)

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)  # the start of every fake run
T1 = T0 + timedelta(seconds=90)  # the end of every fake run
# The wrapper configures INFO logging, then runs wave as __main__ through runpy without changing sys.argv[0]: the supervised child is started from sys.argv[0], so it is the wrapper too and logs INFO.
WRAPPER_SOURCE = (
    "import logging, runpy, sys\n"
    "logging.basicConfig(level=logging.INFO, format='%(levelname)s:%(name)s:%(message)s')\n"
    f"sys.path.insert(0, {TOOLS_DIR!r})\n"
    "runpy.run_module('wave', run_name='__main__')\n"
)
NOTICE_MARK = "notification:"  # the logger text of the sender of the `none` setting (backlog_send._log_sender)


class _Clock:
    """A fake clock: reads T0 until the test moves it to T1."""

    def __init__(self) -> None:
        self.value = T0

    def __call__(self) -> datetime:
        return self.value


class _Sent:
    """A fake sender: records every text and reports it sent."""

    def __init__(self, error: Exception | None = None, ok: bool = True) -> None:
        self.texts: list[str] = []
        self.error = error  # raised instead of sending, when set
        self.ok = ok  # the value returned after recording the text

    def __call__(self, text: str) -> bool:
        if self.error is not None:
            raise self.error
        self.texts.append(text)
        return self.ok


class _Live:
    """A fake live scope: records the log paths it is opened for and copies nothing; raises ERROR instead when set."""

    def __init__(self, error: Exception | None = None) -> None:
        self.paths: list[str] = []
        self.error = error

    def __call__(self, path: str):
        if self.error is not None:
            raise self.error
        self.paths.append(path)
        return nullcontext()


def _task(folder: Path, tid: str, title: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{tid}.md").write_text(f"# {tid}: {title}\n\nbody\n", encoding="utf-8")


def _add_cost(folder: Path, cost: float) -> None:
    """Appends one session row of COST USD to the metrics log of FOLDER."""
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / METRICS_LOG).open("a", encoding="utf-8") as log:
        log.write(json.dumps({"ev": "session", "cost_usd": cost}) + "\n")


def _block(folder: Path, text: str, mtime: datetime) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / BLOCKED_FILE
    path.write_text(text, encoding="utf-8")
    os.utime(path, (mtime.timestamp(), mtime.timestamp()))


class RunNoticeBase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = os.path.join(tmp.name, "proj")
        os.makedirs(self.project)
        self.work = Path(self.project, ".work")
        self.clock = _Clock()
        self.sender = _Sent()
        self.environ: dict[str, str] = {}
        self.costs = [2.5]  # batch_cost of the feature folder at the end

    def cost_of(self, _path: Path) -> float:
        return self.costs.pop(0)

    def drive(self, args: list[str], run=lambda: 0) -> int:
        return run_notice.driver_run(args, self.environ, run, lambda _work: self.sender, self.clock, cost_of=self.cost_of)


class RunNoticeTest(RunNoticeBase):
    def drive_metrics(self, args: list[str], run) -> int:
        """Runs the driver with the real batch_cost, so the cost is read from the metrics logs of the project."""
        return run_notice.driver_run(args, self.environ, run, lambda _work: self.sender, self.clock)

    def ends(self, code: int):
        """-> a run that moves the fake clock to the end time (after the start) and exits with CODE."""

        def run() -> int:
            self.clock.value = T1
            return code

        return run

    def seed_stages(self) -> None:
        _task(self.work / "F", "task-1", "first feature task")
        _task(self.work / "S", "task-2", "stage task")

    def test_forms_send_one_start_and_one_end(self):
        self.seed_stages()
        forms = [
            (["run", "F"], "F"),
            (["run", "--stage", "S"], "S"),
            (["run", "--stage=S"], "S"),
            (["feature", "--feature", "F"], "F"),
        ]
        for args, name in forms:
            with self.subTest(args=args):
                self.sender.texts.clear()
                self.environ.clear()
                self.costs = [2.5]
                self.clock.value = T0
                code = self.drive([*args, "--dir", self.project], run=self.ends(0))
                self.assertEqual(code, 0)
                self.assertEqual(len(self.sender.texts), 2)
                self.assertIn(f"proj {name}: started", self.sender.texts[0])
                self.assertIn("Tasks: 1", self.sender.texts[0])
                self.assertIn(f"proj {name}: done", self.sender.texts[1])
                self.assertIn("Duration: 1m", self.sender.texts[1])
                self.assertIn("Run cost $2.50", self.sender.texts[1])

    def test_feature_task_count_is_planned_plus_unplanned_estimate(self):
        Path(self.work / "F").mkdir(parents=True)
        Path(self.work / "F" / "Plan.md").write_text("| 01-a | goal | done | | | open | 2 |\n| 02-b | goal | done | 01-a | | open | 3 |\n", encoding="utf-8")
        _task(self.work / "F" / "phases" / "01-a", "task-1", "a")
        _task(self.work / "F" / "phases" / "01-a", "task-2", "b")
        self.drive(["run", "F", "--dir", self.project])
        self.assertIn("Tasks: 5", self.sender.texts[0])

    def test_exit_zero_reports_done_with_titles(self):
        self.seed_stages()
        self.drive(["run", "--stage", "S", "--dir", self.project], run=self.ends(0))
        self.assertEqual(len(self.sender.texts), 2)
        self.assertIn("proj S: done", self.sender.texts[1])
        self.assertIn("stage task", self.sender.texts[1])

    def test_end_message_carries_the_unverified_web_lines_of_the_stage(self):
        self.seed_stages()
        report = self.work / "S" / "reports" / f"report-{WEBTEST_STEP}-r1.md"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text("VERDICT: DONE\n" + WEBTEST_SKIP_MARK + ": skipped: x\n", encoding="utf-8")
        self.drive(["run", "--stage", "S", "--dir", self.project], run=self.ends(0))
        self.assertEqual(len(self.sender.texts), 2)
        self.assertIn(WEBTEST_SKIP_MARK + ": skipped: x", self.sender.texts[1])

    def test_end_message_of_a_feature_carries_the_unverified_web_lines_of_its_phases(self):
        Path(self.work / "F").mkdir(parents=True)
        Path(self.work / "F" / "Plan.md").write_text("| 01-a | goal | done | | | open | 1 |\n", encoding="utf-8")
        _task(self.work / "F" / "phases" / "01-a", "task-1", "a")
        report = self.work / "F" / "phases" / "01-a" / "reports" / f"report-{WEBTEST_STEP}-r1.md"
        report.parent.mkdir(parents=True, exist_ok=True)
        report.write_text("VERDICT: DONE\n" + WEBTEST_SKIP_MARK + ": skipped: phase\n", encoding="utf-8")
        self.drive(["run", "F", "--dir", self.project], run=self.ends(0))
        self.assertEqual(len(self.sender.texts), 2)
        self.assertIn(WEBTEST_SKIP_MARK + ": skipped: phase", self.sender.texts[1])

    def test_end_message_without_a_skipped_check_has_no_unverified_web_line(self):
        self.seed_stages()
        self.drive(["run", "--stage", "S", "--dir", self.project], run=self.ends(0))
        self.assertEqual(len(self.sender.texts), 2)
        self.assertNotIn(WEBTEST_SKIP_MARK, self.sender.texts[1])

    def test_other_exit_sends_start_only_and_keeps_exit_code(self):
        self.seed_stages()
        _block(self.work / "S" / "phases" / "01-old", "old reason\n", T0 - timedelta(hours=1))
        _block(self.work / "S", "new reason\nmore\n", T0 + timedelta(seconds=5))
        code = self.drive(["run", "--stage", "S", "--dir", self.project], run=self.ends(3))
        self.assertEqual(code, 3)
        self.assertEqual(len(self.sender.texts), 1)
        self.assertIn("proj S: start", self.sender.texts[0])

    def test_end_cost_is_the_stage_folder_total_with_no_start_cost(self):
        self.seed_stages()
        _add_cost(self.work / "S", 5.0)  # the architect session before the run
        _add_cost(self.work / "other", 100.0)  # another stage folder, not counted

        def run() -> int:
            _add_cost(self.work / "S", 2.0)  # a session of the run
            self.clock.value = T1
            return 0

        self.drive_metrics(["run", "--stage", "S", "--dir", self.project], run)
        self.assertEqual(len(self.sender.texts), 2)
        self.assertIn("Run cost $7.00", self.sender.texts[1])

    def test_phase_run_cost_counts_feature_and_phase_metrics(self):
        _task(self.work / "F" / "phases" / "01-a", "task-1", "a")
        _add_cost(self.work / "F", 1.0)  # the feature metrics log
        _add_cost(self.work / "F" / "phases" / "01-a", 2.0)  # the phase metrics log
        self.drive_metrics(["run", "--stage", "F/phases/01-a", "--dir", self.project], self.ends(0))
        self.assertIn("Run cost $3.00", self.sender.texts[1])

    def test_exception_sends_no_end_then_propagates(self):
        self.seed_stages()

        def boom() -> int:
            raise RuntimeError("crash")

        with self.assertRaises(RuntimeError):
            self.drive(["run", "--stage", "S", "--dir", self.project], run=boom)
        self.assertEqual(len(self.sender.texts), 1)

    def test_system_exit_sends_no_end_and_exits_with_its_code(self):
        self.seed_stages()

        def leave() -> int:
            raise SystemExit(4)

        with self.assertRaises(SystemExit) as caught:
            self.drive(["run", "--stage", "S", "--dir", self.project], run=leave)
        self.assertEqual(caught.exception.code, 4)
        self.assertEqual(len(self.sender.texts), 1)

    def test_marker_of_this_process_is_written_at_start(self):
        self.seed_stages()
        self.drive(["run", "--stage", "S", "--dir", self.project])
        self.assertTrue(self.environ[ENV_RUN_NOTICE].startswith(f"{os.getpid()} "))

    def test_restart_of_same_pid_sends_no_second_start_but_the_end(self):
        self.seed_stages()
        self.environ[ENV_RUN_NOTICE] = f"{os.getpid()} {T0.isoformat()} 1.0"  # a marker of older code with a third field
        self.costs = [1.0]
        self.drive(["run", "--stage", "S", "--dir", self.project], run=self.ends(0))
        self.assertEqual(len(self.sender.texts), 1)
        self.assertIn("proj S: done", self.sender.texts[0])
        self.assertIn("Run cost $1.00", self.sender.texts[0])

    def test_another_pid_sends_nothing(self):
        self.seed_stages()
        self.environ[ENV_RUN_NOTICE] = f"{os.getpid() + 1} {T0.isoformat()} 1.0"
        ran: list[int] = []
        code = self.drive(["run", "--stage", "S", "--dir", self.project], run=lambda: ran.append(1) or 0)
        self.assertEqual(code, 0)
        self.assertEqual(ran, [1])
        self.assertEqual(self.sender.texts, [])

    def test_batch_sends_neither_start_nor_end(self):
        self.seed_stages()
        self.environ[ENV_BACKLOG_BATCH] = "b1"
        self.drive(["run", "--stage", "S", "--dir", self.project])
        self.assertEqual(self.sender.texts, [])

    def drive_live(self, args: list[str], live: _Live, run=lambda: 0) -> int:
        return run_notice.driver_run(args, self.environ, run, lambda _work: self.sender, self.clock, cost_of=self.cost_of, live=live)

    def test_first_process_opens_live_log_in_run_folder_and_start_names_it(self):
        self.seed_stages()
        live = _Live()
        code = self.drive_live(["run", "F", "--dir", self.project], live, run=self.ends(0))
        self.assertEqual(code, 0)
        log = self.work / "F" / LIVE_LOG_FILE
        self.assertEqual(live.paths, [str(log)])
        self.assertTrue(log.exists())
        self.assertIn(LIVE_LOG_FILE, self.sender.texts[0])

    def assert_live_log_named_in_start(self, args: list[str], name: str) -> None:
        self.seed_stages()
        live = _Live()
        self.drive_live(args, live, run=self.ends(0))
        log = self.work / name / LIVE_LOG_FILE
        self.assertEqual(live.paths, [str(log)])
        self.assertTrue(log.exists())
        self.assertIn(LIVE_LOG_FILE, self.sender.texts[0])

    def test_run_stage_opens_live_log_and_start_names_it(self):
        self.assert_live_log_named_in_start(["run", "--stage", "S", "--dir", self.project], "S")

    def test_feature_call_opens_live_log_and_start_names_it(self):
        self.assert_live_log_named_in_start(["feature", "--feature", "F", "--dir", self.project], "F")

    def test_no_sender_still_opens_live_log(self):
        self.seed_stages()
        live = _Live()
        run_notice.driver_run(["run", "F", "--dir", self.project], self.environ, lambda: 0, lambda _work: None, self.clock, cost_of=self.cost_of, live=live)
        self.assertEqual(live.paths, [str(self.work / "F" / LIVE_LOG_FILE)])

    def test_missing_run_folder_sends_start_without_command_and_creates_nothing(self):
        live = _Live()
        code = self.drive_live(["run", "F", "--dir", self.project], live)
        self.assertEqual(code, 0)
        self.assertEqual(live.paths, [])
        self.assertFalse((self.work / "F").exists())
        self.assertNotIn(LIVE_LOG_FILE, self.sender.texts[0])

    def test_batch_marker_and_other_pid_open_no_live_log(self):
        self.seed_stages()
        cases = {
            "batch": {ENV_BACKLOG_BATCH: "1"},
            "marker set": {ENV_RUN_NOTICE: run_notice._marker_text(os.getpid(), T0)},
            "other pid": {ENV_RUN_NOTICE: run_notice._marker_text(os.getpid() + 1, T0)},
        }
        for case, environ in cases.items():
            with self.subTest(case=case):
                self.environ.clear()
                self.environ.update(environ)
                live = _Live()
                self.drive_live(["run", "F", "--dir", self.project], live)
                self.assertEqual(live.paths, [])
                self.assertFalse((self.work / "F" / LIVE_LOG_FILE).exists())

    def test_unwritable_live_log_keeps_run_and_start_without_command(self):
        self.seed_stages()
        (self.work / "F" / LIVE_LOG_FILE).symlink_to(self.work / "missing" / "live.log")
        live = _Live()
        code = self.drive_live(["run", "F", "--dir", self.project], live, run=self.ends(0))
        self.assertEqual(code, 0)
        self.assertEqual(live.paths, [])
        self.assertNotIn(LIVE_LOG_FILE, self.sender.texts[0])

    def test_failing_live_scope_keeps_exit_code(self):
        self.seed_stages()
        code = self.drive_live(["run", "F", "--dir", self.project], _Live(error=RuntimeError("no tee")), run=self.ends(3))
        self.assertEqual(code, 3)

    def test_dry_run_status_and_no_name_send_nothing(self):
        self.seed_stages()
        calls = [
            ["run", "--stage", "S", "--dry-run", "--dir", self.project],
            ["status", "--stage", "S", "--dir", self.project],
            ["run", "--dir", self.project],
        ]
        for args in calls:
            with self.subTest(args=args):
                ran: list[int] = []
                self.assertEqual(self.drive(args, run=lambda ran=ran: ran.append(1) or 0), 0)
                self.assertEqual(ran, [1])
        self.assertEqual(self.sender.texts, [])

    def test_missing_secrets_sends_nothing_and_logs_nothing(self):
        secrets = Path(self.project, "secrets.env")
        with self.assertNoLogs("pipeline.run_notice", level="ERROR"):
            self.assertIsNone(run_notice.make_notice_sender(self.project, secrets, lambda _url, _body: 200))

    def test_one_secret_key_sends_nothing(self):
        secrets = Path(self.project, "secrets.env")
        secrets.write_text("=".join((BACKLOG_SECRET_TOKEN_KEY, "abc")) + "\n", encoding="utf-8")
        self.assertIsNone(run_notice.make_notice_sender(self.project, secrets, lambda _url, _body: 200))
        secrets.write_text("=".join((BACKLOG_SECRET_CHAT_KEY, "42")) + "\n", encoding="utf-8")
        self.assertIsNone(run_notice.make_notice_sender(self.project, secrets, lambda _url, _body: 200))

    def test_both_secret_keys_give_a_sender(self):
        secrets = Path(self.project, "secrets.env")
        lines = ["=".join((BACKLOG_SECRET_TOKEN_KEY, "abc")), "=".join((BACKLOG_SECRET_CHAT_KEY, "42"))]
        secrets.write_text("".join(f"{line}\n" for line in lines), encoding="utf-8")
        self.assertIsNotNone(run_notice.make_notice_sender(self.project, secrets, lambda _url, _body: 200))

    def test_sender_that_raises_keeps_exit_code_and_logs_class_only(self):
        self.seed_stages()
        self.sender = _Sent(RuntimeError("token 123456 chat 42"))
        with self.assertLogs("pipeline.run_notice", level="ERROR") as logs:
            code = self.drive(["run", "--stage", "S", "--dir", self.project], run=lambda: 5)
        self.assertEqual(code, 5)
        self.assertEqual(logs.output, ["ERROR:pipeline.run_notice:run notice failed: RuntimeError"])
        self.assertNotIn("123456", "".join(logs.output))

    def test_unreadable_secrets_file_gives_no_sender_and_class_only(self):
        secrets = Path(self.project, "secrets-dir")
        secrets.mkdir()
        with self.assertLogs("pipeline.run_notice", level="ERROR") as logs:
            self.assertIsNone(run_notice.make_notice_sender(self.project, secrets, lambda _url, _body: 200))
        self.assertEqual(logs.output, ["ERROR:pipeline.run_notice:run notice off: IsADirectoryError"])

    def test_dir_forms_from_another_cwd_send_start_and_end(self):
        self.seed_stages()
        elsewhere = tempfile.TemporaryDirectory()
        self.addCleanup(elsewhere.cleanup)
        previous = os.getcwd()
        os.chdir(elsewhere.name)
        self.addCleanup(os.chdir, previous)
        forms = [
            ["run", "--stage", "S", "--dir", self.project],
            ["run", "--stage", "S", f"--dir={self.project}"],
            ["feature", "--feature", "S", "--dir", self.project],
        ]
        for args in forms:
            with self.subTest(args=args):
                self.sender.texts.clear()
                self.environ.clear()
                self.costs = [2.5]
                self.clock.value = T0
                self.drive(args, run=self.ends(0))
                self.assertEqual(len(self.sender.texts), 2)
                self.assertIn("proj S: started", self.sender.texts[0])
                self.assertIn("Tasks: 1", self.sender.texts[0])
                self.assertIn("proj S: done", self.sender.texts[1])

    def test_sender_returning_false_keeps_exit_code(self):
        self.seed_stages()
        self.sender = _Sent(ok=False)
        code = self.drive(["run", "--stage", "S", "--dir", self.project], run=lambda: 2)
        self.assertEqual(code, 2)
        self.assertEqual(len(self.sender.texts), 1)

    def test_unknown_sender_name_gives_no_sender_and_class_only(self):
        self.seed_stages()
        Path(self.project, "pipeline.local.json").write_text(json.dumps({"backlog_loop": {"sender": "carrier-pigeon"}}), encoding="utf-8")
        secrets = Path(self.project, "secrets.env")
        with self.assertLogs("pipeline.run_notice", level="ERROR") as logs:
            sender = run_notice.make_notice_sender(self.project, secrets, lambda _url, _body: 200)
            code = run_notice.driver_run(
                ["run", "--stage", "S", "--dir", self.project], self.environ, lambda: 6, lambda _work: sender, self.clock, cost_of=self.cost_of
            )
        self.assertIsNone(sender)
        self.assertEqual(code, 6)
        self.assertEqual(logs.output, ["ERROR:pipeline.run_notice:run notice off: ValueError"])
        self.assertNotIn("carrier-pigeon", "".join(logs.output))

    def test_broken_plan_file_keeps_exit_code_and_logs_class_only(self):
        Path(self.work / "F" / "Plan.md").mkdir(parents=True)  # a directory where the plan file must be
        ran: list[int] = []
        with self.assertLogs("pipeline.run_notice", level="ERROR") as logs:
            code = self.drive(["run", "F", "--dir", self.project], run=lambda: ran.append(1) or 7)
        self.assertEqual(code, 7)
        self.assertEqual(ran, [1])
        self.assertEqual(logs.output, ["ERROR:pipeline.run_notice:run notice failed: IsADirectoryError"])
        self.assertEqual(self.sender.texts, [])  # the start text is lost: it reads the plan folder, and a blocked end sends nothing

    def test_end_cost_error_keeps_exit_code_and_run(self):
        self.seed_stages()

        def broken(_path: Path) -> float:
            raise OSError("metrics unreadable")

        ran: list[int] = []
        with self.assertLogs("pipeline.run_notice", level="ERROR") as logs:
            code = run_notice.driver_run(
                ["run", "--stage", "S", "--dir", self.project], self.environ, lambda: ran.append(1) or 0, lambda _work: self.sender, self.clock, cost_of=broken
            )
        self.assertEqual(code, 0)
        self.assertEqual(ran, [1])
        self.assertEqual(logs.output[0], "ERROR:pipeline.run_notice:run notice failed: OSError")
        self.assertEqual(len(self.sender.texts), 1)  # the done end is lost; the start went out
        self.assertIn("proj S: started", self.sender.texts[0])

    def test_phase_form_counts_only_that_phase(self):
        Path(self.work / "F").mkdir(parents=True)
        Path(self.work / "F" / "Plan.md").write_text("| 01-a | goal | done | | | open | 2 |\n| 02-b | goal | done | | | open | 3 |\n", encoding="utf-8")
        _task(self.work / "F" / "phases" / "01-a", "task-1", "a")
        _task(self.work / "F" / "phases" / "01-a", "task-2", "b")
        args = ["run", "--stage", "F/phases/01-a", "--dir", self.project]
        self.assertEqual(run_notice.call_of(args), ("F/phases/01-a", os.path.abspath(self.project)))
        self.drive(args)
        self.assertIn("proj F/phases/01-a: started", self.sender.texts[0])
        self.assertIn("Tasks: 2", self.sender.texts[0])

    def test_call_that_names_both_or_a_phase_as_name_is_unread(self):
        self.assertIsNone(run_notice.call_of(["run", "F", "--stage", "S", "--dir", self.project]))
        self.assertIsNone(run_notice.call_of(["run", "F/phases/01-a", "--dir", self.project]))


class QuietLaunchTest(RunNoticeBase):
    """A launch that is refused and a run an agent starts send nothing; a relaunch after a block sends no second start."""

    ARGS = ("run", "F")

    def setUp(self) -> None:
        super().setUp()
        _task(self.work / "F", "task-1", "a")

    def launch(self, code: int = 0) -> int:
        """One launch in its own process: the marker of an earlier launch is not inherited."""
        self.environ.pop(ENV_RUN_NOTICE, None)
        self.costs = [2.5]
        return self.drive([*self.ARGS, "--dir", self.project], run=lambda: code)

    def hold(self, lock: Path) -> int:
        """-> the open descriptor that holds LOCK exclusively, closed after the test."""
        lock.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o644)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return fd

    def test_a_launch_refused_by_a_running_driver_sends_no_start(self):
        for lock in (self.work / "F" / FEATURE_LOCK, self.work / "F" / "phases" / "01-a" / STAGE_LOCK, self.work / "other" / STAGE_LOCK):
            with self.subTest(lock=str(lock.relative_to(self.work))):
                fd = self.hold(lock)
                self.assertEqual(self.launch(EXIT_BLOCKED), EXIT_BLOCKED)
                fcntl.flock(fd, fcntl.LOCK_UN)
                self.assertEqual(self.sender.texts, [])

    def test_a_relaunch_after_a_block_sends_no_second_start(self):
        for code in (EXIT_BLOCKED, EXIT_BLOCKED, 0):
            self.launch(code)
        self.assertEqual([("started" in text, "done" in text) for text in self.sender.texts], [(True, False), (False, True)])

    def test_a_free_lock_file_left_by_a_dead_driver_does_not_silence_the_start(self):
        Path(self.work, "F", FEATURE_LOCK).write_text("1\n", encoding="utf-8")
        self.launch(EXIT_BLOCKED)
        self.assertEqual(len(self.sender.texts), 1)

    def test_a_run_started_in_an_agent_session_sends_nothing(self):
        self.environ.update({k: v for k, v in session_env([], None).items() if k == ENV_AGENT_SESSION})
        self.assertIn(ENV_AGENT_SESSION, self.environ)
        self.launch()
        self.assertEqual(self.sender.texts, [])


class RunNoticeEntryTest(unittest.TestCase):
    """The composition root end to end: wave.py runs in a child process with INFO logging, a scratch HOME and a scratch project whose loop lock is held, so the driver is refused before any step."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.join(tmp.name, "home")
        self.project = os.path.join(tmp.name, "proj")
        os.makedirs(self.home)
        os.makedirs(self.project)
        self.wrapper = os.path.join(tmp.name, "wave_entry.py")
        Path(self.wrapper).write_text(WRAPPER_SOURCE, encoding="utf-8")
        _task(Path(self.project, WORK_DIR, "S"), "task-2", "stage task")
        self.hold_loop_lock()

    def hold_loop_lock(self) -> None:
        """Hold the backlog loop lock exclusively, so the driver's loop lock check refuses the run."""
        folder = Path(self.project, WORK_DIR, BACKLOG_LOOP_STATE_DIR)
        folder.mkdir(parents=True)
        fd = os.open(folder / BACKLOG_LOOP_LOCK_FILE, os.O_RDWR | os.O_CREAT, 0o644)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def write_settings(self, settings: dict) -> None:
        Path(self.project, "pipeline.json").write_text("{}", encoding="utf-8")
        Path(self.project, "pipeline.local.json").write_text(json.dumps(settings), encoding="utf-8")

    def run_entry(self, extra: list[str]) -> subprocess.CompletedProcess:
        """-> the finished wave.py run of `run --stage S` in the scratch project, its own HOME and no inherited environment."""
        env = {"HOME": self.home, "PATH": os.environ.get("PATH", "")}
        cmd = [sys.executable, "-I", self.wrapper, "run", "--stage", "S", "--dir", self.project, *extra]
        return subprocess.run(cmd, env=env, cwd=self.project, capture_output=True, text=True, timeout=120, check=False)

    def notices(self, proc: subprocess.CompletedProcess) -> list[str]:
        return [line for line in proc.stderr.splitlines() if NOTICE_MARK in line]

    def test_refused_in_process_sends_no_start(self):
        self.write_settings({"backlog_loop": {"sender": "none"}})
        proc = self.run_entry([NO_FIXER_FLAG])
        notices = self.notices(proc)
        self.assertEqual(proc.returncode, EXIT_BLOCKED, proc.stderr)
        self.assertEqual(len(notices), 1, proc.stderr)
        self.assertEqual(sum("proj S: started" in line for line in notices), 0, proc.stderr)
        self.assertEqual(sum("Pipeline blocked" in line for line in notices), 1, proc.stderr)

    def test_refused_supervised_sends_no_start(self):
        self.write_settings({"backlog_loop": {"sender": "none"}, FIXER_KEY: {FIXER_ENABLED_KEY: True, FIXER_MAX_RUNS_KEY: FIXER_MAX_RUNS_DEFAULT}})
        proc = self.run_entry([])
        notices = self.notices(proc)
        self.assertEqual(proc.returncode, EXIT_BLOCKED, proc.stderr)
        self.assertEqual(len(notices), 1, proc.stderr)
        self.assertEqual(sum("proj S: started" in line for line in notices), 0, proc.stderr)
        self.assertEqual(sum("Pipeline blocked" in line for line in notices), 1, proc.stderr)


if __name__ == "__main__":
    unittest.main()
