"""The systemd user timer of the backlog.md loop: install and uninstall write and remove the units in a temp folder through a fake systemctl, and the claude-safe scripts name no unit or loop script."""

import contextlib
import io
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

import backlog_loop
from pipeline.backlog_timer import TimerError, TimerPorts, install, render_service, uninstall, unit_word
from pipeline.configuration.backlog_loop import BACKLOG_UNIT_SERVICE, BACKLOG_UNIT_TIMER

TOOLS = Path(__file__).resolve().parents[1]
REPO = Path(__file__).resolve().parents[3]
SCRIPT = TOOLS / "backlog_loop.py"
CALLER_PATH = "/usr/local/bin:/usr/bin"
SECRET_WORDS = ("TELEGRAM", "chat", "token", "dangerously", "permission", "bypass")


class FakeSystemctl:
    """Records each systemctl call and answers with CODE and ERR."""

    def __init__(self, code: int = 0, err: str = "") -> None:
        self.calls: list[list[str]] = []
        self.code = code
        self.err = err

    def __call__(self, args):
        self.calls.append(list(args))
        return self.code, self.err


def _checkout(root: Path, name: str = "project") -> Path:
    project = root / name
    (project / ".git").mkdir(parents=True)
    return project


def _ports(root: Path, *, has_systemctl: bool = True, fake: FakeSystemctl | None = None) -> tuple[TimerPorts, FakeSystemctl]:
    fake = fake or FakeSystemctl()
    return TimerPorts(units_dir=root / "units", has_systemctl=has_systemctl, systemctl=fake), fake


def _units(ports: TimerPorts) -> dict[str, str]:
    return {
        name: (ports.units_dir / name).read_text(encoding="utf-8") for name in (BACKLOG_UNIT_SERVICE, BACKLOG_UNIT_TIMER) if (ports.units_dir / name).exists()
    }


def _main(argv: list[str], **kwargs) -> tuple[int, str]:
    """Run the loop entry once. -> (exit code, stderr)."""
    err = io.StringIO()
    with contextlib.redirect_stderr(err):
        code = backlog_loop.main(argv, **kwargs)
    return code, err.getvalue()


class BacklogTimerTest(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_install_writes_both_units_then_reloads_and_enables_the_timer(self):
        project = _checkout(self.tmp_dir)
        ports, fake = _ports(self.tmp_dir)

        install(ports, SCRIPT, [project], CALLER_PATH)

        self.assertEqual(set(_units(ports)), {BACKLOG_UNIT_SERVICE, BACKLOG_UNIT_TIMER})
        self.assertEqual(fake.calls, [["daemon-reload"], ["enable", "--now", BACKLOG_UNIT_TIMER]])

    def test_service_is_oneshot_runs_the_tool_isolated_with_the_caller_path(self):
        project = _checkout(self.tmp_dir)
        ports, _ = _ports(self.tmp_dir)

        install(ports, SCRIPT, [project], CALLER_PATH)
        service = _units(ports)[BACKLOG_UNIT_SERVICE]

        self.assertIn("Type=oneshot", service)
        self.assertIn(f'Environment="PATH={CALLER_PATH}"', service)
        exec_line = next(line for line in service.splitlines() if line.startswith("ExecStart="))
        self.assertEqual(exec_line, f'ExecStart="python3" "-I" "{SCRIPT}" "run" "--project" "{project}"')

    def test_timer_is_hourly_and_persistent(self):
        ports, _ = _ports(self.tmp_dir)
        install(ports, SCRIPT, [_checkout(self.tmp_dir)], CALLER_PATH)
        timer = _units(ports)[BACKLOG_UNIT_TIMER]

        self.assertIn("OnCalendar=hourly", timer)
        self.assertIn("Persistent=true", timer)
        self.assertIn("WantedBy=timers.target", timer)

    def test_path_with_spaces_and_percent_signs_is_escaped_for_systemd(self):
        project = _checkout(self.tmp_dir, "my 100% project")
        ports, _ = _ports(self.tmp_dir)

        install(ports, SCRIPT, [project], "/opt/a b:/x%y")
        service = _units(ports)[BACKLOG_UNIT_SERVICE]

        self.assertNotIn(f'"{project}"', service)
        self.assertIn('"--project" "' + str(project).replace("%", "%%") + '"', service)
        self.assertIn('Environment="PATH=/opt/a b:/x%%y"', service)

    def test_unit_word_escapes_quotes_backslashes_percent_and_dollar(self):
        self.assertEqual(unit_word('a "b" \\c %d $e'), '"a \\"b\\" \\\\c %%d $$e"')

    def test_units_hold_no_token_chat_id_or_permission_flag(self):
        ports, _ = _ports(self.tmp_dir)
        install(ports, SCRIPT, [_checkout(self.tmp_dir)], CALLER_PATH)

        for text in _units(ports).values():
            for word in SECRET_WORDS:
                self.assertNotIn(word.lower(), text.lower())

    def test_second_install_with_other_projects_replaces_the_units(self):
        first = _checkout(self.tmp_dir, "first")
        second = _checkout(self.tmp_dir, "second")
        ports, _ = _ports(self.tmp_dir)
        install(ports, SCRIPT, [first], CALLER_PATH)

        install(ports, SCRIPT, [second], CALLER_PATH)
        service = _units(ports)[BACKLOG_UNIT_SERVICE]

        self.assertIn(str(second), service)
        self.assertNotIn(str(first), service)

    def test_uninstall_disables_the_timer_removes_both_units_and_reloads(self):
        ports, fake = _ports(self.tmp_dir)
        install(ports, SCRIPT, [_checkout(self.tmp_dir)], CALLER_PATH)
        fake.calls.clear()

        self.assertIs(uninstall(ports), True)

        self.assertEqual(_units(ports), {})
        self.assertEqual(fake.calls, [["disable", "--now", BACKLOG_UNIT_TIMER], ["daemon-reload"]])
        self.assertFalse(any("stop" in call for call in fake.calls))

    def test_uninstall_removes_the_timer_file(self):
        ports, _ = _ports(self.tmp_dir)
        install(ports, SCRIPT, [_checkout(self.tmp_dir)], CALLER_PATH)

        uninstall(ports)

        self.assertFalse((ports.units_dir / BACKLOG_UNIT_TIMER).exists())

    def test_second_uninstall_is_no_error_and_calls_nothing(self):
        ports, fake = _ports(self.tmp_dir)
        install(ports, SCRIPT, [_checkout(self.tmp_dir)], CALLER_PATH)
        uninstall(ports)
        fake.calls.clear()

        self.assertIs(uninstall(ports), False)
        self.assertEqual(fake.calls, [])

    def test_missing_systemctl_refuses_and_writes_no_file(self):
        ports, fake = _ports(self.tmp_dir, has_systemctl=False)

        with self.assertRaisesRegex(TimerError, "systemctl"):
            install(ports, SCRIPT, [_checkout(self.tmp_dir)], CALLER_PATH)

        self.assertFalse(ports.units_dir.exists())
        self.assertEqual(fake.calls, [])

    def test_project_that_is_no_git_checkout_refuses_and_writes_no_file(self):
        plain = self.tmp_dir / "plain"
        plain.mkdir()
        ports, fake = _ports(self.tmp_dir)

        with self.assertRaisesRegex(TimerError, "no git checkout"):
            install(ports, SCRIPT, [plain], CALLER_PATH)

        self.assertFalse(ports.units_dir.exists())
        self.assertEqual(fake.calls, [])

    def test_failed_systemctl_raises_with_its_exit_and_stderr(self):
        ports, _ = _ports(self.tmp_dir, fake=FakeSystemctl(code=1, err="Failed to connect to bus\n"))

        with self.assertRaisesRegex(TimerError, "daemon-reload failed with exit 1: Failed to connect to bus"):
            install(ports, SCRIPT, [_checkout(self.tmp_dir)], CALLER_PATH)

    def test_render_service_names_each_project_in_order(self):
        a, b = self.tmp_dir / "a", self.tmp_dir / "b"
        text = render_service(SCRIPT, [a, b], CALLER_PATH)

        self.assertLess(text.index(str(a)), text.index(str(b)))

    def test_main_install_without_project_exits_2(self):
        ports, fake = _ports(self.tmp_dir)

        code, err = _main(["install"], timer=ports)

        self.assertEqual(code, 2)
        self.assertIn("--project", err)
        self.assertEqual(fake.calls, [])

    def test_main_install_without_timer_ports_refuses_with_exit_1(self):
        code, err = _main(["install", "--project", str(_checkout(self.tmp_dir))])

        self.assertEqual(code, 1)
        self.assertIn("refused", err)

    def test_main_install_then_uninstall_exit_0_and_second_uninstall_too(self):
        project = _checkout(self.tmp_dir)
        ports, _ = _ports(self.tmp_dir)

        self.assertEqual(_main(["install", "--project", str(project)], timer=ports)[0], 0)
        self.assertEqual(_main(["uninstall"], timer=ports)[0], 0)
        self.assertEqual(_main(["uninstall"], timer=ports)[0], 0)
        self.assertEqual(_units(ports), {})

    def test_main_install_failure_exits_1_and_names_the_cause(self):
        ports, _ = _ports(self.tmp_dir)

        code, err = _main(["install", "--project", str(self.tmp_dir / "missing")], timer=ports)

        self.assertEqual(code, 1)
        self.assertIn("no git checkout", err)
        self.assertFalse(ports.units_dir.exists())

    def _assert_names_no_loop(self, rel: str) -> None:
        text = (REPO / rel).read_text(encoding="utf-8")

        self.assertNotRegex(text, re.compile(r"cs-backlog-loop|backlog_loop\.py"))
        self.assertNotIn(BACKLOG_UNIT_SERVICE, text)
        self.assertNotIn(BACKLOG_UNIT_TIMER, text)

    def test_run_sh_names_neither_unit_nor_loop_script(self):
        self._assert_names_no_loop("run.sh")

    def test_dockerfile_names_neither_unit_nor_loop_script(self):
        self._assert_names_no_loop("Dockerfile")

    def test_entrypoint_names_neither_unit_nor_loop_script(self):
        self._assert_names_no_loop("entrypoint.sh")

    def test_install_config_names_neither_unit_nor_loop_script(self):
        self._assert_names_no_loop("scripts/install-claude-config.sh")

    def test_sync_config_names_neither_unit_nor_loop_script(self):
        self._assert_names_no_loop("scripts/sync-claude-config.sh")


if __name__ == "__main__":
    unittest.main()
