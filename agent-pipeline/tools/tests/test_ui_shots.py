"""The ui_shots step runs the `ui_shots_cmd` setting into the output folder and ends with a DONE or FAIL verdict. The command here is a fake Python one-liner, never a browser."""

import os
import shlex
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ui_shots
from pipeline.configuration import UI_SHOTS_CMD_KEY, UI_SHOTS_DIR_KEY

WRITE_SHOT = (
    "import pathlib, sys; pathlib.Path(sys.argv[1], 'shot.png').write_text('x')"  # the fake screenshot tool: writes one file into the folder it is given
)
OK_CMD = shlex.join([sys.executable, "-c", WRITE_SHOT, ui_shots.OUT_PLACEHOLDER])
FAIL_CMD = shlex.join([sys.executable, "-c", "import sys; sys.exit(3)"])
NO_SHOT_CMD = shlex.join([sys.executable, "-c", "pass"])  # exits 0 and writes no picture
WRITE_CWD = "import os, pathlib, sys; pathlib.Path(sys.argv[1], 'shot.png').write_text(os.getcwd())"  # the fake tool writes its working folder
NESTED_SHOT_CMD = shlex.join(
    [
        sys.executable,
        "-c",
        "import pathlib, sys; pathlib.Path(sys.argv[1], 'sub').mkdir(); pathlib.Path(sys.argv[1], 'sub', 'a.png').write_text('x')",
        ui_shots.OUT_PLACEHOLDER,
    ]
)


class RunShotsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = os.path.join(tmp.name, "shots with space")
        self.repo = os.path.join(tmp.name, "repo")
        os.mkdir(self.repo)

    def test_runs_command_into_out_folder(self):
        ok, _ = ui_shots.run_shots(OK_CMD, self.out, self.repo)
        self.assertTrue(ok)
        self.assertTrue(os.path.isfile(os.path.join(self.out, "shot.png")))

    def test_command_runs_in_the_repo_cwd(self):
        # the fake tool writes its working folder into the picture: the cwd is the audit repo, not the caller's folder
        cwd_cmd = shlex.join([sys.executable, "-c", WRITE_CWD, ui_shots.OUT_PLACEHOLDER])
        ok, _ = ui_shots.run_shots(cwd_cmd, self.out, self.repo)
        self.assertTrue(ok)
        with open(os.path.join(self.out, "shot.png")) as f:
            self.assertEqual(f.read(), os.path.realpath(self.repo))

    def test_failed_command_is_not_ok(self):
        ok, text = ui_shots.run_shots(FAIL_CMD, self.out, self.repo)
        self.assertFalse(ok)
        self.assertEqual(text, "")

    def test_missing_binary_is_not_ok_not_a_crash(self):
        ok, text = ui_shots.run_shots("no-such-binary-for-ui-shots", self.out, self.repo)
        self.assertFalse(ok)
        self.assertTrue(text)

    def test_bad_quoting_is_not_ok_not_a_crash(self):
        ok, _ = ui_shots.run_shots("'unclosed", self.out, self.repo)
        self.assertFalse(ok)


class MainTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def run_main(self, cfg, extra=()):
        with mock.patch.object(ui_shots, "project", return_value=cfg):
            return ui_shots.main(["--stage", "S1", "--dir", self.dir, *extra])

    def test_done_verdict_and_default_folder(self):
        with mock.patch("sys.stdout") as out:
            rc = self.run_main({UI_SHOTS_CMD_KEY: OK_CMD})
        self.assertEqual(rc, 0)
        self.assertTrue(out.write.call_args_list[0].args[0].startswith("VERDICT: DONE\n"))
        self.assertTrue(Path(self.dir, ".work", "S1", "ui-shots", "shot.png").is_file())

    def test_shoots_in_the_repo_given_by_repo(self):
        repo = Path(self.dir, "nested")
        repo.mkdir()
        cwd_cmd = shlex.join([sys.executable, "-c", WRITE_CWD, ui_shots.OUT_PLACEHOLDER])
        rc = self.run_main({UI_SHOTS_CMD_KEY: cwd_cmd}, ["--repo", str(repo)])
        self.assertEqual(rc, 0)
        self.assertEqual(Path(self.dir, ".work", "S1", "ui-shots", "shot.png").read_text(), os.path.realpath(repo))

    def test_ui_shots_dir_setting_names_the_folder(self):
        rc = self.run_main({UI_SHOTS_CMD_KEY: OK_CMD, UI_SHOTS_DIR_KEY: "docs/shots"})
        self.assertEqual(rc, 0)
        self.assertTrue(Path(self.dir, "docs", "shots", "shot.png").is_file())

    def test_failed_command_gives_fail_verdict(self):
        with mock.patch("sys.stdout") as out:
            rc = self.run_main({UI_SHOTS_CMD_KEY: FAIL_CMD})
        self.assertEqual(rc, 1)
        self.assertTrue(out.write.call_args_list[0].args[0].startswith("VERDICT: FAIL\n"))

    def test_exit_zero_without_png_gives_fail_verdict(self):
        with mock.patch("sys.stdout") as out:
            rc = self.run_main({UI_SHOTS_CMD_KEY: NO_SHOT_CMD})
        self.assertEqual(rc, 1)
        self.assertTrue(out.write.call_args_list[0].args[0].startswith("VERDICT: FAIL\n"))

    def test_stale_png_from_earlier_run_does_not_count(self):
        out = Path(self.dir, ".work", "S1", "ui-shots")
        out.mkdir(parents=True)
        stale = out / "old.png"
        stale.write_text("x")
        os.utime(stale, (1, 1))  # written long before this run
        with mock.patch("sys.stdout") as stdout:
            rc = self.run_main({UI_SHOTS_CMD_KEY: NO_SHOT_CMD})
        self.assertEqual(rc, 1)
        self.assertTrue(stdout.write.call_args_list[0].args[0].startswith("VERDICT: FAIL\n"))
        self.assertTrue(stale.is_file())  # not deleted: only ignored

    def test_png_in_a_subfolder_counts(self):
        rc = self.run_main({UI_SHOTS_CMD_KEY: NESTED_SHOT_CMD})
        self.assertEqual(rc, 0)

    def test_unset_command_gives_fail_verdict(self):
        with mock.patch("sys.stdout") as out:
            rc = self.run_main({})
        self.assertEqual(rc, 1)
        self.assertTrue(out.write.call_args_list[0].args[0].startswith("VERDICT: FAIL\n"))


if __name__ == "__main__":
    unittest.main()
