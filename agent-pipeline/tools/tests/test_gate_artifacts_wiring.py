"""Gate artifact wiring: a red Test line keeps its artifacts and names the folder in its note; the fixer prompt names the stage's artifact folder when it holds files."""

import os
import shutil
import subprocess
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import testrun
from pipeline import fixer_hook, worktree_base
from pipeline import session as session_mod
from pipeline.briefs_text import BASH_NOTE, OWN_SCRIPT_NOTE
from pipeline.configuration.layout import (
    FIXER_ARTIFACT_PROMPT,
    FIXER_PROMPT,
    GATE_ARTIFACT_DIR,
    GATE_ARTIFACT_LINE,
    SCRATCH_DIR,
    SCRATCH_PROMPT,
    WORK_DIR,
)
from tests.support.tmpdirs import tracked_mkdtemp


def _box(test_lines):
    d = tracked_mkdtemp()
    os.makedirs(os.path.join(d, WORK_DIR, "s"))
    with open(os.path.join(d, WORK_DIR, "s", "t1.md"), "w", encoding="utf-8") as f:
        f.write("# t\n" + test_lines)
    with open(os.path.join(d, "pipeline.local.json"), "w", encoding="utf-8") as f:
        f.write('{"worktrees": false}')
    return d


def _writing_runner(relpath, rc):
    """-> a fake runner that writes RELPATH below its cwd and returns exit code RC."""

    def runner(argv, cwd, **_kw):
        path = os.path.join(cwd, relpath)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("shot")
        return subprocess.CompletedProcess(argv, rc, "", "")

    return runner


def _no_scan(cwd, d, stage):
    return []


class RedRunArtifactsTest(unittest.TestCase):
    def test_red_test_line_keeps_artifacts_and_names_the_folder_last(self):
        d = _box("Test: x\n")
        v, note = testrun.run("s", "t1", d, runner=_writing_runner(os.path.join("test-results", "shot.png"), 1), scan=_no_scan)
        self.assertEqual(v, "FAIL")
        folder = note.splitlines()[-1].removeprefix(GATE_ARTIFACT_LINE.format(""))
        self.assertTrue(folder.startswith(os.path.join(d, WORK_DIR, "s", GATE_ARTIFACT_DIR)))
        self.assertTrue(os.path.isfile(os.path.join(folder, "test-results", "shot.png")))

    def test_green_run_adds_no_artifact_line(self):
        d = _box("Test: x\n")
        v, note = testrun.run("s", "t1", d, runner=_writing_runner(os.path.join("test-results", "shot.png"), 0), scan=_no_scan)
        self.assertEqual(v, "DONE")
        self.assertNotIn("gate artifacts:", note)
        self.assertFalse(os.path.exists(os.path.join(d, WORK_DIR, "s", GATE_ARTIFACT_DIR)))

    def test_red_run_without_matching_file_adds_nothing(self):
        d = _box("Test: x\n")
        v, note = testrun.run("s", "t1", d, runner=_writing_runner(os.path.join("src", "app.py"), 1), scan=_no_scan)
        self.assertEqual(v, "FAIL")
        self.assertNotIn("gate artifacts:", note)

    def test_artifact_stays_readable_after_the_job_worktree_is_gone(self):
        job = tracked_mkdtemp()
        d = _box("Test: x\n")
        with mock.patch.object(worktree_base, "live_job", return_value={"root": job}):
            v, note = testrun.run("s", "t1", d, runner=_writing_runner(os.path.join("logs", "run.log"), 1), scan=_no_scan)
        self.assertEqual(v, "FAIL")
        shutil.rmtree(job)
        folder = note.splitlines()[-1].removeprefix(GATE_ARTIFACT_LINE.format(""))
        with open(os.path.join(folder, "logs", "run.log"), encoding="utf-8") as f:
            self.assertEqual(f.read(), "shot")


class FixerPromptArtifactsTest(unittest.TestCase):
    def setUp(self):
        self.cwd = tracked_mkdtemp()
        self.folder = os.path.join(self.cwd, WORK_DIR, "s", GATE_ARTIFACT_DIR)

    def _prompt(self):
        """-> the prompt string the fixer session received for one ask."""
        with mock.patch.object(session_mod, "session", autospec=True, return_value=None) as sess:
            fixer_hook.run_fixer_in(self.cwd)("s", ["a1"], ["r1.md"], "")
        args = sess.call_args[0][0]
        return next(a for a in args if isinstance(a, str) and a.startswith("Open asks"))

    def _plain(self):
        """-> the prompt of an ask of a stage without kept artifacts: the asks, the scratchpad and the Bash rules."""
        scratch = os.path.abspath(os.path.join(self.cwd, WORK_DIR, "s", SCRATCH_DIR))
        return f"{FIXER_PROMPT.format(asks='a1', reports='r1.md')} {SCRATCH_PROMPT.format(folder=scratch)}{BASH_NOTE}{OWN_SCRIPT_NOTE.format(folder=scratch)}"

    def test_prompt_names_no_artifacts_when_no_artifact_folder_exists(self):
        self.assertEqual(self._prompt(), self._plain())

    def test_prompt_names_no_artifacts_when_artifact_folder_is_empty(self):
        os.makedirs(self.folder)
        self.assertEqual(self._prompt(), self._plain())

    def test_prompt_names_the_stage_artifact_folder_when_it_holds_files(self):
        run_dir = os.path.join(self.folder, "task-1-abc")
        os.makedirs(run_dir)
        with open(os.path.join(run_dir, "shot.png"), "w", encoding="utf-8") as f:
            f.write("shot")
        expected = self._plain() + " " + FIXER_ARTIFACT_PROMPT.format(folder=os.path.abspath(self.folder))
        self.assertEqual(self._prompt(), expected)


if __name__ == "__main__":
    unittest.main()
