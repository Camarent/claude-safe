"""The entry point of the later.md loop, cs-later-loop: the --project arguments, the per-project failure rule, the refusal without ports, the real ports named only in the __main__ block, and the import rule of the later modules."""

import ast
import json
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path
from unittest import mock

import later_loop
import pytest
from pipeline.configuration import BLOCKED_FILE, GAPS_FILE, LATER_RETRO_DIR, LATER_RETRO_NUMBERS_FILE, ORCH_LOG, WORK_DIR
from pipeline.later_state import LoopState
from tests.test_later_wake import FakeGit, FakePorts, _add, _land, _project, _settings, _store

TOOLS = Path(__file__).resolve().parents[1]
LATER_MODULES = [*sorted((TOOLS / "pipeline").glob("later_*.py")), TOOLS / "later_loop.py", TOOLS / "later.py"]
ENTRY = TOOLS / "later_loop.py"


@pytest.fixture
def tmp_path() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp)


def test_failure_in_one_project_is_logged_and_the_next_project_still_runs(tmp_path, caplog):
    crashing = _project(tmp_path / "crashing")
    healthy = _project(tmp_path / "healthy")
    _add(_store(crashing), "a bug")
    _add(_store(healthy), "another bug")

    def crash(cwd):
        raise RuntimeError("driver crashed")

    def build(repo: Path):
        if repo.name == "crashing":
            return FakePorts(on_driver=crash).as_ports(), _settings(FakeGit())
        return FakePorts(on_driver=lambda cwd: _land(healthy)).as_ports(), _settings(FakeGit())

    code = later_loop.main(["run", "--project", str(crashing), "--project", str(healthy)], build)

    assert code == 1
    assert f"loop wake of {crashing.resolve()} failed" in caplog.messages
    assert LoopState(crashing).load_batch() is not None
    assert LoopState(crashing).take_lock()
    LoopState(crashing).give_lock()
    assert [row.result for row in LoopState(healthy).read_history()] == ["synced"]


def test_no_project_named_prints_how_to_name_one_and_exits_2(capsys):

    code = later_loop.main(["run"], lambda repo: (FakePorts().as_ports(), _settings(FakeGit())))

    assert code == 2
    assert "--project" in capsys.readouterr().err


def test_main_without_ports_refuses_and_starts_no_process(tmp_path):
    repo = _project(tmp_path)
    _add(_store(repo), "a bug")

    with (
        mock.patch.object(subprocess, "run", autospec=True, side_effect=AssertionError("a process started")),
        mock.patch.object(subprocess, "Popen", autospec=True, side_effect=AssertionError("a process started")),
    ):
        code = later_loop.main(["run", "--project", str(repo)])

    assert code == 1
    assert LoopState(repo).load_batch() is None


def test_real_settings_pass_the_batch_block_files_through(tmp_path):
    repo = _project(tmp_path)
    (repo / "pipeline.json").write_text(
        json.dumps({"branch_release": "main", "later_loop": {"sender": "none", "replans": 1, "retry_sessions": 2, "resume_max": 3}}),
        encoding="utf-8",
    )
    batch = repo / WORK_DIR / "later-auto-20260101-000000"
    batch.mkdir(parents=True)
    (batch / BLOCKED_FILE).write_text("blocked\n", encoding="utf-8")
    (batch / GAPS_FILE).write_text("gap\n", encoding="utf-8")

    _ports, settings = later_loop.real_ports(repo)

    assert settings.block_files(batch.name) == (BLOCKED_FILE, GAPS_FILE)
    assert settings.block_files("later-auto-missing") == ()


def _main_guard_test(node: ast.AST) -> bool:
    """True when NODE is `if __name__ == "__main__":`."""
    return isinstance(node, ast.If) and isinstance(node.test, ast.Compare) and isinstance(node.test.left, ast.Name) and node.test.left.id == "__name__"


def test_real_ports_are_built_only_in_the_main_block():
    tree = ast.parse(ENTRY.read_text(encoding="utf-8"))
    guarded = [node for node in tree.body if _main_guard_test(node)]
    real_refs = [node for node in ast.walk(tree) if isinstance(node, ast.Name) and node.id == "real_ports"]
    inside_main = [node for guard in guarded for node in ast.walk(guard) if node in real_refs]

    assert real_refs and real_refs == inside_main


@pytest.mark.parametrize("path", LATER_MODULES, ids=lambda p: p.name)
def test_later_module_imports_only_at_module_level(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    inside_function = [
        node
        for scope in ast.walk(tree)
        if isinstance(scope, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda))
        for node in ast.walk(scope)
        if isinstance(node, (ast.Import, ast.ImportFrom))
    ]

    assert inside_function == [], path.name


def test_paused_project_exits_0(tmp_path):
    repo = _project(tmp_path)
    _add(_store(repo), "a bug")
    LoopState(repo).pause()

    code = later_loop.main(["run", "--project", str(repo)], lambda _repo: (FakePorts().as_ports(), _settings(FakeGit())))

    assert code == 0


def test_real_retro_command_writes_the_numbers_of_the_batch_with_the_shared_tool(tmp_path):
    repo = _project(tmp_path)
    (repo / "pipeline.json").write_text(
        json.dumps({"branch_release": "main", "later_loop": {"sender": "none", "replans": 1, "retry_sessions": 2, "resume_max": 3}}), encoding="utf-8"
    )

    _ports, settings = later_loop.real_ports(repo)
    argv = list(settings.retro_command("later-auto-1"))

    batch = repo / WORK_DIR / "later-auto-1"
    script = Path(argv[2])
    assert argv[:2] == ["python3", "-I"] and script == TOOLS / "retro" / "retro_numbers.py" and script.is_file()
    assert argv[3:] == ["--verdict", "--orch", str(batch / ORCH_LOG), "--out", str(batch / LATER_RETRO_DIR / LATER_RETRO_NUMBERS_FILE)]


def test_command_output_is_appended_to_the_log(tmp_path):
    log = tmp_path / "loop.log"
    outputs = iter(["first\n", "second\n"])

    def fake_run(args, **kwargs):
        kwargs["stdout"].write(next(outputs))
        return subprocess.CompletedProcess(args, 0)

    with mock.patch.object(subprocess, "run", autospec=True, side_effect=fake_run):
        later_loop._command_exit(["one"], tmp_path, None, log)
        later_loop._command_exit(["two"], tmp_path, None, log)

    assert log.read_text(encoding="utf-8") == "first\nsecond\n"
