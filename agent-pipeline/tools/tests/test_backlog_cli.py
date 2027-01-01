"""cs-backlog command line: every subcommand runs through main(argv, environ, cwd) against a real git repo in a temp folder."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the tool lives one folder up
import cs_backlog
from pipeline.backlog_file import BacklogError, BacklogStore, pipeline_project
from pipeline.backlog_state import LoopState
from pipeline.configuration import BACKLOG_DETAIL_MAX, BACKLOG_DONE_MAX, BACKLOG_ENTRY_GUIDE, BACKLOG_PROBLEM_MAX, ENV_PIPELINE_PROJECT, PIPELINE_PROJECT_FILE
from pipeline.feature_entries import entries_text

NOTES = Path(".notes") / "backlog.md"
CLEAN_ENV: dict[str, str] = {}


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def _file(repo: Path) -> Path:
    return repo / NOTES


def _run(argv: list[str], cwd: Path, environ: dict[str, str] = CLEAN_ENV) -> tuple[int, str, str]:
    """Run the command line once. -> (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cs_backlog.main(argv, environ, cwd)
    return code, out.getvalue(), err.getvalue()


def _add(repo: Path, problem: str, environ: dict[str, str] = CLEAN_ENV, cwd: Path | None = None) -> tuple[int, str, str]:
    return _run(["add", "--kind", "nit", "--problem", problem, "--done", "done"], cwd or repo, environ)


class BacklogCliTest(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repo = self.scratch / "project"
        self.repo.mkdir()
        _git(self.repo, "init", "-q")
        _git(self.repo, "commit", "-q", "--allow-empty", "-m", "init")

    def test_add_prints_the_new_line_and_writes_it(self):
        code, out, _ = _add(self.repo, "First item")

        self.assertEqual(code, 0)
        self.assertIn("L1", out)
        self.assertIn("First item", out)
        self.assertIn(out.strip(), _file(self.repo).read_text(encoding="utf-8"))

    def test_add_help_names_the_guide_and_both_limits_at_any_width(self):
        for columns in ("40", "80", "200"):
            out = io.StringIO()
            with (
                self.subTest(columns=columns),
                mock.patch.dict(os.environ, {"COLUMNS": columns}),
                contextlib.redirect_stdout(out),
                self.assertRaises(SystemExit) as stop,
            ):
                cs_backlog.main(["add", "--help"], CLEAN_ENV, self.repo)
            text = " ".join(out.getvalue().split())

            self.assertEqual(stop.exception.code, 0)
            self.assertIn(BACKLOG_ENTRY_GUIDE, out.getvalue().splitlines())
            self.assertIn(f"at most {BACKLOG_PROBLEM_MAX} characters", text)
            self.assertIn(f"at most {BACKLOG_DONE_MAX} characters", text)
        self.assertTrue(Path(BACKLOG_ENTRY_GUIDE).is_file())

    def test_refused_add_prints_reason_exits_1_and_keeps_file(self):
        _add(self.repo, "Same item")
        before = _file(self.repo).read_bytes()

        code, out, err = _add(self.repo, "Same item")

        self.assertEqual(code, 1)
        self.assertIn("duplicate of backlog entry L1", err)
        self.assertEqual(out, "")
        self.assertEqual(_file(self.repo).read_bytes(), before)

    def test_list_shows_open_blocked_and_unparsed_lines(self):
        _add(self.repo, "Open item")
        _add(self.repo, "Held item")
        _run(["block", "L2", "--why", "waits for the lock"], self.repo)
        odd = "* an old line with no entry shape"
        _file(self.repo).write_text(_file(self.repo).read_text(encoding="utf-8") + odd + "\n", encoding="utf-8")

        code, out, _ = _run(["list"], self.repo)

        self.assertEqual(code, 0)
        open_part, rest = out.split("blocked:", 1)
        blocked_part, unparsed_part = rest.split("unparsed:", 1)
        self.assertIn("Open item", open_part)
        self.assertNotIn("Held item", open_part)
        self.assertIn("L2 blocked: waits for the lock | Held item", blocked_part)
        self.assertEqual(unparsed_part.splitlines()[1:], [odd])

    def test_close_removes_only_the_named_entry(self):
        _add(self.repo, "Keep me")
        _add(self.repo, "Close me")

        code, out, _ = _run(["close", "L2"], self.repo)

        self.assertEqual(code, 0)
        self.assertIn("closed L2", out)
        entries = BacklogStore(_file(self.repo), self.repo.name).entries()
        self.assertEqual([e.id for e in entries], ["L1"])
        self.assertEqual(entries[0].problem, "Keep me")

    def test_close_of_unknown_id_exits_1(self):
        _add(self.repo, "Only item")

        code, _, err = _run(["close", "L9"], self.repo)

        self.assertEqual(code, 1)
        self.assertIn("no backlog entry L9", err)

    def test_block_holds_the_entry_and_clear_releases_it(self):
        _add(self.repo, "Held later")
        self.assertEqual(_run(["block", "L1", "--why", "manual hold"], self.repo)[0], 0)
        store = BacklogStore(_file(self.repo), self.repo.name)
        self.assertEqual(store.entries(), [])
        self.assertEqual(store.entries(include_blocked=True)[0].blocked, "manual hold")
        self.assertEqual(_run(["block", "L1", "--clear"], self.repo)[0], 0)
        self.assertEqual([e.id for e in store.entries()], ["L1"])

    def test_pause_and_resume_change_only_the_pause_flag(self):
        _add(self.repo, "Stays put")
        before = _file(self.repo).read_bytes()

        self.assertEqual(_run(["pause"], self.repo)[0], 0)
        self.assertTrue(LoopState(self.repo).is_paused())
        self.assertEqual(_run(["resume"], self.repo)[0], 0)
        self.assertFalse(LoopState(self.repo).is_paused())
        self.assertEqual(_file(self.repo).read_bytes(), before)

    def test_add_from_a_worktree_writes_the_main_checkout_file(self):
        worktree = self.scratch / "wt"
        _git(self.repo, "worktree", "add", "-q", str(worktree))

        self.assertEqual(_add(self.repo, "Filed from worktree", cwd=worktree)[0], 0)
        self.assertIn("Filed from worktree", _file(self.repo).read_text(encoding="utf-8"))
        self.assertFalse((worktree / NOTES).exists())

    def test_seen_adds_cost_and_source_to_the_entry_and_keeps_it_one(self):
        _add(self.repo, "Gate flakes")
        for cost in ("1.25", "0.5"):
            code, out, _ = _run(["seen", "L1", "--cost", cost, "--minutes", "20", "--src", "fixes/a.md"], self.repo)
            self.assertEqual(code, 0)
        (entry,) = BacklogStore(_file(self.repo), "p").entries()
        self.assertEqual((entry.usd, entry.minutes, entry.src), (1.75, 40, ("fixes/a.md",)))
        self.assertIn("| cost: 1.75 USD, 40 min", out)

    def test_seen_refuses_an_unknown_id_and_a_bad_cost_and_writes_nothing(self):
        _add(self.repo, "Gate flakes")
        before = _file(self.repo).read_bytes()
        for args in (
            ["L9", "--cost", "1"],
            ["L1", "--cost", "-1"],
            ["L1", "--cost", "nan"],
            ["L1", "--minutes", "-5"],
            ["L1", "--cost", "100.01"],
            ["L1", "--minutes", "1441"],
        ):
            code, _, err = _run(["seen", *args], self.repo)
            self.assertEqual((code, bool(err)), (1, True), args)
        self.assertEqual(_file(self.repo).read_bytes(), before)

    def _pipeline_repo(self) -> Path:
        pipeline = self.scratch / "pipeline"
        pipeline.mkdir()
        _git(pipeline, "init", "-q")
        return pipeline

    def test_pipeline_files_in_the_pipeline_project_and_names_no_other_project(self):
        pipeline = self._pipeline_repo()
        env = {ENV_PIPELINE_PROJECT: str(pipeline), "CS_BACKLOG_BATCH": "b7"}
        code, _, _ = _run(["add", "--pipeline", "--kind", "bug", "--problem", "Gate hangs", "--done", "it ends"], self.repo, env)
        self.assertEqual(code, 0)
        self.assertEqual(_run(["seen", "L1", "--pipeline", "--cost", "2"], self.repo, env)[0], 0)
        (entry,) = BacklogStore(_file(pipeline), "p").entries()
        self.assertEqual((entry.origin, entry.usd), ("another-project@loop", 2.0))
        self.assertNotIn("b7", _file(pipeline).read_text(encoding="utf-8"))
        self.assertFalse(_file(self.repo).exists())

    def test_pipeline_refuses_a_source_and_a_text_that_names_the_filing_project(self):
        pipeline = self._pipeline_repo()
        env = {ENV_PIPELINE_PROJECT: str(pipeline)}
        add = ["add", "--pipeline", "--kind", "bug", "--done", "it ends", "--problem"]
        self.assertEqual(_run([*add, "Gate hangs"], self.repo, env)[0], 0)
        before = _file(pipeline).read_bytes()
        for argv in (
            [*add, "Merge stops", "--src", "fixes/a.md"],
            ["seen", "L1", "--pipeline", "--src", "fixes/a.md"],
            [*add, f"Merge stops in {self.repo.name.upper()}"],
            [*add, f"Merge stops at {Path.home()}/x"],
            [*add, "Merge stops", "--detail", f"seen in {self.repo.name}"],
            [*add, "Merge stops", "--detail", f"error: {Path.home()}/x is missing"],
        ):
            code, _, err = _run(argv, self.repo, env)
            self.assertEqual((code, "may be public" in err), (1, True), argv)
        self.assertEqual(_file(pipeline).read_bytes(), before)

    def test_pipeline_keeps_the_evidence_text_in_the_entry_the_planner_reads(self):
        pipeline = self._pipeline_repo()
        env = {ENV_PIPELINE_PROJECT: str(pipeline)}
        detail = "error: `merge_wave.py` exits 3 on an empty batch; steps: 1. skip every task, 2. merge"
        add = ["add", "--pipeline", "--kind", "bug", "--problem", "Merge stops", "--done", "it ends", "--detail"]
        code, out, _ = _run([*add, detail], self.repo, env)
        self.assertEqual(code, 0)
        self.assertEqual(_run(["seen", "L1", "--pipeline", "--cost", "2"], self.repo, env)[0], 0)
        (entry,) = BacklogStore(_file(pipeline), "p").entries()
        self.assertEqual((entry.detail, entry.usd), (detail, 2.0))
        self.assertIn(f"| detail: {detail} | from: another-project", out)
        self.assertIn(detail, entries_text([entry]))

    def test_a_detail_is_refused_when_too_long_empty_broken_or_without_pipeline(self):
        env = {ENV_PIPELINE_PROJECT: str(self._pipeline_repo())}
        add = ["add", "--kind", "bug", "--problem", "Merge stops", "--done", "it ends", "--detail"]
        for argv, why in (
            ([*add, "x" * (BACKLOG_DETAIL_MAX + 1), "--pipeline"], "detail is longer than"),
            ([*add, "one\ntwo", "--pipeline"], "line break"),
            ([*add, " ", "--pipeline"], "detail is empty"),
            ([*add, "words"], "name it with --src"),
        ):
            code, _, err = _run(argv, self.repo, env)
            self.assertEqual((code, why in err), (1, True), (why, err))
        self.assertFalse(_file(self.repo).exists())

    def test_pipeline_in_the_pipeline_project_itself_keeps_its_own_origin(self):
        pipeline = self._pipeline_repo()
        env = {ENV_PIPELINE_PROJECT: str(pipeline), "CS_BACKLOG_BATCH": "b7"}
        self.assertEqual(_run(["add", "--pipeline", "--kind", "bug", "--problem", "The pipeline hangs", "--done", "it ends"], pipeline, env)[0], 0)
        self.assertEqual(BacklogStore(_file(pipeline), "p").entries()[0].origin, "pipeline@b7")

    def test_the_pipeline_project_is_the_one_the_sync_named_and_an_unknown_one_is_refused(self):
        pipeline, home = self._pipeline_repo(), self.scratch / "home"
        home.mkdir()
        with self.assertRaisesRegex(BacklogError, "not known here"):
            pipeline_project({}, str(home))
        (home / PIPELINE_PROJECT_FILE).write_text(f"{pipeline}\n", encoding="utf-8")
        self.assertEqual(pipeline_project({}, str(home)), pipeline)
        with self.assertRaisesRegex(BacklogError, "is no git checkout"):
            pipeline_project({ENV_PIPELINE_PROJECT: str(self.scratch / "gone")}, str(home))

    def test_batch_env_gives_project_at_batch_origin(self):
        self.assertEqual(_add(self.repo, "Batched item", environ={"CS_BACKLOG_BATCH": "backlog-auto-3"})[0], 0)
        self.assertEqual(BacklogStore(_file(self.repo), self.repo.name).entries()[0].origin, f"{self.repo.name}@backlog-auto-3")

    def test_given_environ_is_used_not_the_real_environment(self):
        with mock.patch.dict(os.environ, {"CS_BACKLOG_BATCH": "ambient-batch"}):
            self.assertEqual(_add(self.repo, "Plain item", environ={})[0], 0)
        self.assertEqual(BacklogStore(_file(self.repo), self.repo.name).entries()[0].origin, self.repo.name)

    def test_list_of_an_empty_repo_prints_three_headings(self):
        code, out, _ = _run(["list"], self.repo)

        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines(), ["open:", "blocked:", "unparsed:"])


if __name__ == "__main__":
    unittest.main()
