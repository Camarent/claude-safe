"""The entry point of the backlog.md loop, cs-backlog-loop: the --project arguments, the per-project failure rule, the refusal without ports, the real ports named only in the __main__ block, the import rule of the later modules, and the run under python -I."""

import ast
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))  # -I drops the script dir; the tests import the tool modules by name

import cs_backlog_loop  # needs the sys.path insert above
from pipeline.backlog_checks import wave_held
from pipeline.backlog_file import BacklogError
from pipeline.backlog_state import LoopState
from pipeline.configuration import BACKLOG_RETRO_DIR, BACKLOG_RETRO_NUMBERS_FILE, BLOCKED_FILE, GAPS_FILE, ORCH_LOG, WORK_DIR
from tests.backlog_test_fakes import FakeGit, FakePorts, _add, _land, _project, _settings, _store

BACKLOG_MODULES = [*sorted((TOOLS / "pipeline").glob("backlog_*.py")), TOOLS / "cs_backlog_loop.py", TOOLS / "cs_backlog.py"]
ENTRY = TOOLS / "cs_backlog_loop.py"


class LoopEntryTest(unittest.TestCase):
    def setUp(self):
        self.tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(mock.patch.dict(os.environ, {"HOME": str(self.tmp_path)}))  # real_ports reads $HOME/.config/secrets.env

    def test_entry_runs_under_python_isolated_mode(self):
        done = subprocess.run([sys.executable, "-I", str(ENTRY), "--help"], capture_output=True, text=True, check=False)

        self.assertEqual(done.returncode, 0, done.stderr)

    def test_old_path_of_an_installed_timer_unit_runs_the_loop_tool(self):
        old = TOOLS / "backlog_loop.py"
        done = subprocess.run([sys.executable, "-I", str(old), "run"], capture_output=True, text=True, check=False)

        self.assertEqual(done.returncode, 2, done.stderr)  # the loop's own refusal of a run without a project
        self.assertIn("--project", done.stderr)

    def test_failure_in_one_project_is_logged_and_the_next_project_still_runs(self):
        crashing = _project(self.tmp_path / "crashing")
        healthy = _project(self.tmp_path / "healthy")
        _add(_store(crashing), "a bug")
        _add(_store(healthy), "another bug")

        def crash(cwd):
            raise RuntimeError("driver crashed")

        def build(repo: Path):
            if repo.name == "crashing":
                return FakePorts(on_driver=crash).as_ports(), _settings(FakeGit())
            return FakePorts(on_driver=lambda cwd: _land(healthy)).as_ports(), _settings(FakeGit())

        with self.assertLogs(cs_backlog_loop.logger, level="ERROR") as logs:
            code = cs_backlog_loop.main(["run", "--project", str(crashing), "--project", str(healthy)], build)

        self.assertEqual(code, 1)
        self.assertIn(f"loop wake of {crashing.resolve()} failed", [record.getMessage() for record in logs.records])
        self.assertIsNotNone(LoopState(crashing).load_batch())
        self.assertTrue(LoopState(crashing).take_lock())
        LoopState(crashing).give_lock()
        self.assertEqual([row.result for row in LoopState(healthy).read_history()], ["synced"])

    def test_no_project_named_prints_how_to_name_one_and_exits_2(self):
        with mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            code = cs_backlog_loop.main(["run"], lambda repo: (FakePorts().as_ports(), _settings(FakeGit())))

        self.assertEqual(code, 2)
        self.assertIn("--project", err.getvalue())

    def test_main_without_ports_refuses_and_starts_no_process(self):
        repo = _project(self.tmp_path)
        _add(_store(repo), "a bug")

        with (
            mock.patch.object(subprocess, "run", autospec=True, side_effect=AssertionError("a process started")),
            mock.patch.object(subprocess, "Popen", autospec=True, side_effect=AssertionError("a process started")),
        ):
            code = cs_backlog_loop.main(["run", "--project", str(repo)])

        self.assertEqual(code, 1)
        self.assertIsNone(LoopState(repo).load_batch())

    def test_real_settings_pass_the_batch_block_files_through(self):
        repo = _project(self.tmp_path)
        (repo / "pipeline.local.json").write_text(
            json.dumps({"branch_release": "main", "backlog_loop": {"sender": "none", "replans": 1, "retry_sessions": 2, "resume_max": 3}}),
            encoding="utf-8",
        )
        batch = repo / WORK_DIR / "backlog-auto-20260101-000000"
        batch.mkdir(parents=True)
        (batch / BLOCKED_FILE).write_text("blocked\n", encoding="utf-8")
        (batch / GAPS_FILE).write_text("gap\n", encoding="utf-8")

        _ports, settings = cs_backlog_loop.real_ports(repo)

        self.assertEqual(settings.block_files(batch.name), (BLOCKED_FILE, GAPS_FILE))
        self.assertEqual(settings.block_files("backlog-auto-missing"), ())

    def test_real_settings_take_the_batch_cap_of_the_project(self):
        repo = _project(self.tmp_path)
        (repo / "pipeline.local.json").write_text(
            json.dumps({"branch_release": "main", "backlog_loop": {"sender": "none", "replans": 1, "retry_sessions": 2, "resume_max": 3, "batch_cap": 7}}),
            encoding="utf-8",
        )

        _ports, settings = cs_backlog_loop.real_ports(repo)

        self.assertEqual(settings.batch_cap, 7)

    def test_real_settings_use_the_default_batch_cap_when_the_project_object_lacks_it(self):
        repo = _project(self.tmp_path)
        (repo / "pipeline.local.json").write_text(
            json.dumps({"branch_release": "main", "backlog_loop": {"sender": "none", "replans": 1, "retry_sessions": 2, "resume_max": 3}}),
            encoding="utf-8",
        )

        _ports, settings = cs_backlog_loop.real_ports(repo)

        self.assertEqual(settings.batch_cap, cs_backlog_loop.BACKLOG_LOOP_CAP)
        self.assertEqual(settings.batch_cap, 30)

    def test_real_settings_refuse_a_batch_cap_below_one_and_name_the_setting(self):
        repo = _project(self.tmp_path)
        (repo / "pipeline.local.json").write_text(
            json.dumps({"branch_release": "main", "backlog_loop": {"sender": "none", "replans": 1, "retry_sessions": 2, "resume_max": 3, "batch_cap": 0}}),
            encoding="utf-8",
        )

        with self.assertRaisesRegex(BacklogError, "backlog_loop.batch_cap must be at least 1, got 0"):
            cs_backlog_loop.real_ports(repo)

    def test_real_settings_wire_the_stuck_reminder_of_the_project(self):
        repo = _project(self.tmp_path)
        alpha = repo / "alpha"
        beta = repo / "beta"
        (repo / "pipeline.local.json").write_text(
            json.dumps(
                {
                    "branch_release": "main",
                    "backlog_loop": {"sender": "none", "replans": 1, "retry_sessions": 2, "resume_max": 3, "watch": [str(alpha), str(beta)], "stuck_hours": 5},
                }
            ),
            encoding="utf-8",
        )

        _ports, settings = cs_backlog_loop.real_ports(repo)

        self.assertEqual(settings.watched, (alpha, beta))
        self.assertEqual(settings.stuck_hours, 5)
        self.assertIs(settings.driver_live, wave_held)

    def test_stuck_reminder_failure_in_one_project_does_not_stop_the_next_project(self):
        crashing = _project(self.tmp_path / "crashing")
        healthy = _project(self.tmp_path / "healthy")
        _add(_store(crashing), "a bug")
        _add(_store(healthy), "another bug")
        reminded = []

        def fake_remind(loop, _folders, _ports, _hours):
            reminded.append(loop.repo)
            if loop.repo == crashing.resolve():
                raise RuntimeError("reminder crashed")

        def build(repo: Path):
            return FakePorts(on_driver=lambda cwd: _land(repo)).as_ports(), _settings(FakeGit())

        with (
            mock.patch.object(cs_backlog_loop, "remind", side_effect=fake_remind),
            self.assertLogs(cs_backlog_loop.logger, level="ERROR") as logs,
        ):
            code = cs_backlog_loop.main(["run", "--project", str(crashing), "--project", str(healthy)], build)

        self.assertEqual(code, 0)
        self.assertEqual(reminded, [crashing.resolve(), healthy.resolve()])
        self.assertIn(f"stuck reminder of the loop at {crashing.resolve()} failed", [record.getMessage() for record in logs.records])
        self.assertEqual([row.result for row in LoopState(healthy).read_history()], ["synced"])

    def git_project(self, name):
        repo = self.tmp_path / name
        (repo / WORK_DIR).mkdir(parents=True)
        subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)  # the real lister needs a git checkout
        return repo

    def old_folder(self, repo):
        folder = repo / WORK_DIR / "backlog-auto-20261001-000000"
        folder.mkdir()
        (folder / "prompt.md").write_text("batch\n")
        old = time.time() - 40 * 86400  # older than the 30-day folder_days default
        for path in (folder / "prompt.md", folder):
            os.utime(path, (old, old))
        return folder

    def test_real_prune_port_deletes_the_old_folder_while_the_wake_holds_the_loop_lock(self):
        repo = self.git_project("wake")
        folder = self.old_folder(repo)
        state = LoopState(repo)
        self.assertTrue(state.take_lock())
        try:
            cs_backlog_loop._prune_folders(repo, 30, dry_run=False)
        finally:
            state.give_lock()

        self.assertFalse(folder.exists())

    def test_wake_prune_covers_the_watched_projects_with_their_own_limit(self):
        repo, watched, off, busy = (self.git_project(name) for name in ("own", "watched", "off", "busy"))
        folders = {project: self.old_folder(project) for project in (repo, watched, off, busy)}
        (off / "pipeline.local.json").write_text(json.dumps({"backlog_loop": {"folder_days": 0}}), encoding="utf-8")  # this project switched its prune off
        (repo / "pipeline.local.json").write_text(
            json.dumps(
                {
                    "branch_release": "main",
                    "backlog_loop": {"sender": "none", "replans": 1, "retry_sessions": 2, "resume_max": 3, "watch": [str(p) for p in folders]},
                }
            ),
            encoding="utf-8",
        )
        state = LoopState(busy)
        self.assertTrue(state.take_lock())
        try:
            _ports, settings = cs_backlog_loop.real_ports(repo)
            assert settings.prune is not None  # narrows the optional port for mypy
            settings.prune(repo, False)
        finally:
            state.give_lock()

        self.assertEqual({p.name: f.exists() for p, f in folders.items()}, {"own": False, "watched": False, "off": True, "busy": True})

    def test_a_broken_watched_project_does_not_stop_the_prune_of_the_next(self):
        repo, broken, healthy = (self.git_project(name) for name in ("own", "broken", "healthy"))
        folder = self.old_folder(healthy)
        (broken / "pipeline.json").write_text("{", encoding="utf-8")
        with self.assertLogs(cs_backlog_loop.logger, level="ERROR"):
            cs_backlog_loop._prune_folders(repo, 30, False, (broken, healthy))
        self.assertFalse(folder.exists())

    def test_prune_subcommand_lists_the_old_folder_and_deletes_nothing(self):
        repo = self.git_project("listed")
        folder = self.old_folder(repo)
        with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            code = cs_backlog_loop.main(["prune", "--project", str(repo)], cs_backlog_loop.real_ports)

        self.assertEqual(code, 0)
        self.assertIn(f"would delete {repo.resolve() / WORK_DIR / folder.name}", out.getvalue())
        self.assertTrue(folder.is_dir())

    def test_real_ports_are_built_only_in_the_main_block(self):
        tree = ast.parse(ENTRY.read_text(encoding="utf-8"))
        guarded = [node for node in tree.body if _main_guard_test(node)]
        real_refs = [node for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id == "real_ports"]
        inside_main = [node for guard in guarded for node in ast.walk(guard) if node in real_refs]

        self.assertTrue(real_refs)
        self.assertEqual(real_refs, inside_main)

    def test_backlog_module_imports_only_at_module_level(self):
        for path in BACKLOG_MODULES:
            with self.subTest(module=path.name):
                tree = ast.parse(path.read_text(encoding="utf-8"))
                inside_function = [
                    node
                    for scope in ast.walk(tree)
                    if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
                    for node in ast.walk(scope)
                    if isinstance(node, (ast.Import, ast.ImportFrom))
                ]

                self.assertEqual(inside_function, [])

    def test_paused_project_exits_0(self):
        repo = _project(self.tmp_path)
        _add(_store(repo), "a bug")
        LoopState(repo).pause()

        code = cs_backlog_loop.main(["run", "--project", str(repo)], lambda _repo: (FakePorts().as_ports(), _settings(FakeGit())))

        self.assertEqual(code, 0)

    def test_real_retro_command_writes_the_numbers_of_the_batch_with_the_shared_tool(self):
        repo = _project(self.tmp_path)
        (repo / "pipeline.local.json").write_text(
            json.dumps({"branch_release": "main", "backlog_loop": {"sender": "none", "replans": 1, "retry_sessions": 2, "resume_max": 3}}), encoding="utf-8"
        )

        _ports, settings = cs_backlog_loop.real_ports(repo)
        argv = list(settings.retro_command("backlog-auto-1"))

        batch = repo / WORK_DIR / "backlog-auto-1"
        script = Path(argv[2])
        self.assertEqual(argv[:2], ["python3", "-I"])
        self.assertEqual(script, TOOLS / "retro" / "retro_numbers.py")
        self.assertTrue(script.is_file())
        self.assertEqual(argv[3:], ["--verdict", "--orch", str(batch / ORCH_LOG), "--out", str(batch / BACKLOG_RETRO_DIR / BACKLOG_RETRO_NUMBERS_FILE)])

    def test_command_output_is_appended_to_the_log(self):
        log = self.tmp_path / "loop.log"
        outputs = iter(["first\n", "second\n"])

        def fake_run(args, **kwargs):
            kwargs["stdout"].write(next(outputs))
            return subprocess.CompletedProcess(args, 0)

        with mock.patch.object(subprocess, "run", autospec=True, side_effect=fake_run):
            cs_backlog_loop._command_exit(["one"], self.tmp_path, None, log)
            cs_backlog_loop._command_exit(["two"], self.tmp_path, None, log)

        self.assertEqual(log.read_text(encoding="utf-8"), "first\nsecond\n")


def _main_guard_test(node: ast.AST) -> bool:
    """True when NODE is `if __name__ == "__main__":`."""
    return isinstance(node, ast.If) and isinstance(node.test, ast.Compare) and isinstance(node.test.left, ast.Name) and node.test.left.id == "__name__"


if __name__ == "__main__":
    unittest.main()
