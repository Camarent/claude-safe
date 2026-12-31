"""cs-backlog queue-feature: a feature is filed with its brief as its one src path; the lead only, never in a batch; brief_path reads the brief back."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # the tool lives one folder up
import cmd_guard
import cs_backlog
from cmd_guard_rules import backlog_why
from pipeline.backlog_file import BacklogError, BacklogStore, brief_path, parse_line
from pipeline.configuration import BACKLOG_AGENT_SUBCOMMANDS, BACKLOG_FEATURE_KIND, BACKLOG_WRAPPER, ENV_BACKLOG_BATCH

NOTES = Path(".notes") / "backlog.md"
CLEAN_ENV: dict[str, str] = {}
BRIEF = "briefs/feature.md"
PROBLEM = "Queue the loop feature"
DONE = "the feature runs from its brief"


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
        cwd=repo,
        check=True,
        capture_output=True,
    )


def _run(argv: list[str], cwd: Path, environ: dict[str, str] = CLEAN_ENV) -> tuple[int, str, str]:
    """Run the command line once. -> (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cs_backlog.main(argv, environ, cwd)
    return code, out.getvalue(), err.getvalue()


def _queue(repo: Path, prompt: str, problem: str = PROBLEM, environ: dict[str, str] = CLEAN_ENV) -> tuple[int, str, str]:
    return _run(["queue-feature", "--problem", problem, "--done", DONE, "--prompt-file", prompt], repo, environ)


class QueueFeatureTest(unittest.TestCase):
    def setUp(self):
        self.scratch = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repo = self.scratch / "project"
        self.repo.mkdir()
        _git(self.repo, "init", "-q")
        _git(self.repo, "commit", "-q", "--allow-empty", "-m", "init")
        (self.repo / "briefs").mkdir()
        (self.repo / BRIEF).write_text("# Feature\nbuild it\n", encoding="utf-8")
        self.store = BacklogStore(self.repo / NOTES, "project")

    def _file_text(self) -> str:
        path = self.repo / NOTES
        return path.read_text(encoding="utf-8") if path.exists() else ""

    def test_c1_prints_feature_line_with_brief_src_that_parses_back(self):
        code, out, _ = _queue(self.repo, BRIEF)

        self.assertEqual(code, 0)
        line = out.rstrip("\n")
        entry = parse_line(line)
        assert entry is not None, line  # the printed line must parse back
        self.assertEqual(entry.kind, BACKLOG_FEATURE_KIND)
        self.assertEqual(entry.src, (BRIEF,))
        self.assertEqual(entry.problem, PROBLEM)
        self.assertIn(line, self._file_text())

    def test_c2_missing_brief_refused_naming_path_file_unchanged(self):
        _queue(self.repo, BRIEF)
        before = self._file_text()
        code, _, err = _queue(self.repo, "briefs/none.md", problem="Other feature")

        self.assertEqual(code, 1)
        self.assertIn("briefs/none.md", err)
        self.assertIn("missing", err)
        self.assertEqual(self._file_text(), before)

    def test_c2_empty_brief_refused_naming_path_file_unchanged(self):
        (self.repo / "briefs" / "empty.md").write_text("  \n", encoding="utf-8")
        before = self._file_text()
        code, _, err = _queue(self.repo, "briefs/empty.md")

        self.assertEqual(code, 1)
        self.assertIn("briefs/empty.md", err)
        self.assertIn("empty", err)
        self.assertEqual(self._file_text(), before)

    def test_c3_non_utf8_brief_refused_naming_path_file_unchanged(self):
        (self.repo / "briefs" / "bad.md").write_bytes(b"\xff\xfe x")
        before = self._file_text()
        code, _, err = _queue(self.repo, "briefs/bad.md")

        self.assertEqual(code, 1)
        self.assertIn("briefs/bad.md", err)
        self.assertIn("UTF-8", err)
        self.assertEqual(self._file_text(), before)

    def test_c2_folder_refused_naming_path_file_unchanged(self):
        before = self._file_text()
        code, _, err = _queue(self.repo, "briefs")

        self.assertEqual(code, 1)
        self.assertIn("briefs", err)
        self.assertIn("folder", err)
        self.assertEqual(self._file_text(), before)

    def test_c2_brief_outside_repo_refused_naming_path_file_unchanged(self):
        outside = self.scratch / "outside.md"
        outside.write_text("# Outside\n", encoding="utf-8")
        before = self._file_text()
        code, _, err = _queue(self.repo, str(outside))

        self.assertEqual(code, 1)
        self.assertIn(str(outside), err)
        self.assertIn("outside the repo", err)
        self.assertEqual(self._file_text(), before)

    def test_c2_absolute_brief_inside_repo_stored_repo_relative(self):
        code, out, _ = _queue(self.repo, str(self.repo / BRIEF))

        self.assertEqual(code, 0)
        entry = parse_line(out.rstrip("\n"))
        assert entry is not None, out
        self.assertEqual(entry.src, (BRIEF,))

    def test_c3_duplicate_problem_refused_as_in_add(self):
        _queue(self.repo, BRIEF)
        before = self._file_text()
        code, _, err = _queue(self.repo, BRIEF, problem="queue the LOOP  feature")

        self.assertEqual(code, 1)
        self.assertIn("duplicate of backlog entry L1", err)
        self.assertEqual(self._file_text(), before)

    def test_c3_finished_work_refused_as_in_add(self):
        before = self._file_text()
        code, _, err = _queue(self.repo, BRIEF, problem="C1: DONE")

        self.assertEqual(code, 1)
        self.assertIn("finished work", err)
        self.assertEqual(self._file_text(), before)

    def test_c4_batch_environ_refuses_queue_feature_and_writes_nothing(self):
        code, _, err = _queue(self.repo, BRIEF, environ={ENV_BACKLOG_BATCH: "nightly"})

        self.assertEqual(code, 1)
        self.assertIn(ENV_BACKLOG_BATCH, err)
        self.assertFalse((self.repo / NOTES).exists())

    def test_c5_add_command_refuses_feature_kind(self):
        with self.assertRaises(SystemExit):
            _run(["add", "--kind", BACKLOG_FEATURE_KIND, "--problem", PROBLEM, "--done", DONE], self.repo)

    def test_c5_check_new_and_add_or_extend_refuse_feature_kind(self):
        for call in (self.store.check_new, self.store.add_or_extend):
            with self.subTest(call=call.__name__), self.assertRaises(BacklogError):
                call(BACKLOG_FEATURE_KIND, PROBLEM, DONE, [BRIEF])

    def test_c6_agent_denied_queue_feature_and_agent_subcommands_stay_add_and_list(self):
        cmd = f"{BACKLOG_WRAPPER} queue-feature --problem x --done y --prompt-file {BRIEF}"

        self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "backlog")
        self.assertNotEqual(backlog_why([cmd]), "")
        self.assertEqual(BACKLOG_AGENT_SUBCOMMANDS, ("add", "list", "seen"))

    def test_c7_brief_path_returns_the_brief_of_a_feature(self):
        _queue(self.repo, BRIEF)
        entry = self.store.entries()[0]

        self.assertEqual(brief_path(self.repo, entry), (self.repo / BRIEF).resolve())

    def test_c7_brief_path_refuses_entry_that_is_not_a_feature(self):
        entry = self.store.add("nit", "Plain nit", "tidy it", [BRIEF])

        with self.assertRaisesRegex(BacklogError, "not a feature"):
            brief_path(self.repo, entry)

    def test_c7_brief_path_refuses_feature_without_exactly_one_src(self):
        _queue(self.repo, BRIEF)
        entry = self.store.entries()[0]
        for src in ((), (BRIEF, "briefs/other.md")):
            with self.subTest(src=src), self.assertRaisesRegex(BacklogError, "exactly one src"):
                brief_path(self.repo, replace(entry, src=src))

    def test_c8_tool_docstring_lists_queue_feature(self):
        self.assertIn("cs-backlog queue-feature", cs_backlog.__doc__ or "")
