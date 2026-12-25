"""cs-later command line: every subcommand runs through main(argv, environ, cwd) against a real git repo in a temp folder."""

import os
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the tool lives one folder up
import later
import pytest
from pipeline.later_file import LaterStore
from pipeline.later_state import LoopState

NOTES = Path(".notes") / "later.md"
CLEAN_ENV: dict[str, str] = {}


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def scratch() -> Iterator[Path]:
    with tempfile.TemporaryDirectory() as tmp:
        yield Path(tmp).resolve()


@pytest.fixture
def repo(scratch: Path) -> Path:
    root = scratch / "project"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "commit", "-q", "--allow-empty", "-m", "init")
    return root


def _file(repo: Path) -> Path:
    return repo / NOTES


def _add(repo: Path, problem: str, environ: dict[str, str] = CLEAN_ENV, cwd: Path | None = None) -> int:
    return later.main(["add", "--kind", "nit", "--problem", problem, "--done", "done"], environ, cwd or repo)


def test_add_prints_the_new_line_and_writes_it(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _add(repo, "First item") == 0
    out = capsys.readouterr().out
    assert "L1" in out and "First item" in out
    assert out.strip() in _file(repo).read_text(encoding="utf-8")


def test_refused_add_prints_reason_exits_1_and_keeps_file(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _add(repo, "Same item")
    before = _file(repo).read_bytes()
    capsys.readouterr()
    assert _add(repo, "Same item") == 1
    captured = capsys.readouterr()
    assert "duplicate of later entry L1" in captured.err
    assert captured.out == ""
    assert _file(repo).read_bytes() == before


def test_list_shows_open_blocked_and_unparsed_lines(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _add(repo, "Open item")
    _add(repo, "Held item")
    later.main(["block", "L2", "--why", "waits for the lock"], CLEAN_ENV, repo)
    odd = "* an old line with no entry shape"
    _file(repo).write_text(_file(repo).read_text(encoding="utf-8") + odd + "\n", encoding="utf-8")
    capsys.readouterr()
    assert later.main(["list"], CLEAN_ENV, repo) == 0
    out = capsys.readouterr().out
    open_part, rest = out.split("blocked:", 1)
    blocked_part, unparsed_part = rest.split("unparsed:", 1)
    assert "Open item" in open_part and "Held item" not in open_part
    assert "L2 blocked: waits for the lock | Held item" in blocked_part
    assert unparsed_part.splitlines()[1:] == [odd]


def test_close_removes_only_the_named_entry(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _add(repo, "Keep me")
    _add(repo, "Close me")
    assert later.main(["close", "L2"], CLEAN_ENV, repo) == 0
    assert "closed L2" in capsys.readouterr().out
    entries = LaterStore(_file(repo), repo.name).entries()
    assert [e.id for e in entries] == ["L1"]
    assert entries[0].problem == "Keep me"


def test_close_of_unknown_id_exits_1(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _add(repo, "Only item")
    assert later.main(["close", "L9"], CLEAN_ENV, repo) == 1
    assert "no later entry L9" in capsys.readouterr().err


def test_block_holds_the_entry_and_clear_releases_it(repo: Path) -> None:
    _add(repo, "Held later")
    assert later.main(["block", "L1", "--why", "manual hold"], CLEAN_ENV, repo) == 0
    store = LaterStore(_file(repo), repo.name)
    assert store.entries() == []
    assert store.entries(include_blocked=True)[0].blocked == "manual hold"
    assert later.main(["block", "L1", "--clear"], CLEAN_ENV, repo) == 0
    assert [e.id for e in store.entries()] == ["L1"]


def test_pause_and_resume_change_only_the_pause_flag(repo: Path) -> None:
    _add(repo, "Stays put")
    before = _file(repo).read_bytes()
    assert later.main(["pause"], CLEAN_ENV, repo) == 0
    assert LoopState(repo).is_paused()
    assert later.main(["resume"], CLEAN_ENV, repo) == 0
    assert not LoopState(repo).is_paused()
    assert _file(repo).read_bytes() == before


def test_add_from_a_worktree_writes_the_main_checkout_file(repo: Path, scratch: Path) -> None:
    worktree = scratch / "wt"
    _git(repo, "worktree", "add", "-q", str(worktree))
    assert _add(repo, "Filed from worktree", cwd=worktree) == 0
    assert "Filed from worktree" in _file(repo).read_text(encoding="utf-8")
    assert not (worktree / NOTES).exists()


def test_batch_env_gives_project_at_batch_origin(repo: Path) -> None:
    assert _add(repo, "Batched item", environ={"CS_LATER_BATCH": "later-auto-3"}) == 0
    assert LaterStore(_file(repo), repo.name).entries()[0].origin == f"{repo.name}@later-auto-3"


def test_given_environ_is_used_not_the_real_environment(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CS_LATER_BATCH", "ambient-batch")
    assert _add(repo, "Plain item", environ={}) == 0
    assert LaterStore(_file(repo), repo.name).entries()[0].origin == repo.name


def test_list_of_an_empty_repo_prints_three_headings(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert later.main(["list"], CLEAN_ENV, repo) == 0
    assert capsys.readouterr().out.splitlines() == ["open:", "blocked:", "unparsed:"]


if __name__ == "__main__":
    sys.exit(pytest.main([__file__]))
