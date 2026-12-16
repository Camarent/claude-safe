import json
import os
import shlex
import subprocess
import sys
import unittest
import unittest.mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import merge_wave
import wt
from pipeline import merge_regen
from pipeline.configuration import BLOCKED, REGENERATE_KEY
from tests.support.tmpdirs import tracked_mkdtemp

GEN = "gen.txt"
OTHER = "other.txt"


def py_cmd(code):
    """A regenerate command line (run without a shell) that runs the python snippet CODE with `python3 -I -c`."""
    return shlex.join([sys.executable, "-I", "-c", code])


def gen_cmd(text, extra=None):
    """A regenerate command that writes TEXT to GEN, and EXTRA to OTHER when given."""
    code = f"open({GEN!r}, 'w').write({text!r})" + (f"; open({OTHER!r}, 'w').write({extra!r})" if extra else "")
    return py_cmd(code)


def git_out(repo, *args):
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True).stdout.strip()


def sh(*cmd):
    subprocess.run(["git", *cmd], check=True, capture_output=True)


class MergeRegenTest(unittest.TestCase):
    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        p = unittest.mock.patch.dict(os.environ, ident)
        p.start()
        self.addCleanup(p.stop)
        self.t = tracked_mkdtemp()
        self.m = f"{self.t}/main"
        os.makedirs(self.m)
        os.makedirs(f"{self.t}/.work/s")
        self.cfg = {"repo": "main", "branch_work": "dev", "worktrees": True, "gates": [{"name": "t", "cmd": "true"}]}
        self._cfg()
        sh("-C", self.m, "init", "-q", "-b", "dev")
        with open(f"{self.m}/f", "w") as fh:
            fh.write("x")
        sh("-C", self.m, "add", "f")
        sh("-C", self.m, "commit", "-qm", "i")
        with open(f"{self.t}/.work/s/task-1.md", "w") as fh:
            fh.write("Predicted paths: a")

    def _cfg(self):
        with open(f"{self.t}/pipeline.json", "w") as fh:
            json.dump(self.cfg, fh)

    def _set_regen(self, cmd, paths=(GEN,)):
        self.cfg[REGENERATE_KEY] = [{"cmd": cmd, "paths": list(paths)}]
        self._cfg()

    def _job(self):
        r = wt.create(self.t, "s", "task-1")
        with open(f"{r['root']}/a", "w") as fh:
            fh.write("task-1")
        wt.commit(self.t, "s", "task-1", "feat(x): add a")

    def test_regen_commits_changed_generated_file_once_before_gate(self):  # C1
        self._set_regen(gen_cmd("generated\n"))
        self._job()
        v, text = merge_wave.run(self.t, "s", ["task-1"])
        self.assertEqual(v, "DONE", text)
        self.assertIn("regenerate", text)
        self.assertEqual(git_out(self.m, "log", "-1", "--format=%s"), merge_regen.REGEN_SUBJECT)
        self.assertEqual(git_out(self.m, "show", f"HEAD:{GEN}"), "generated")
        self.assertEqual(git_out(self.m, "rev-list", "--count", "HEAD"), "3")  # init, the squashed task, one regeneration commit

    def test_no_diff_gives_no_commit_and_second_run_is_noop(self):  # C2
        self._set_regen(gen_cmd("generated\n"))
        self._job()
        self.assertEqual(merge_wave.run(self.t, "s", ["task-1"])[0], "DONE")
        head = git_out(self.m, "rev-parse", "HEAD")
        lines: list[str] = []
        self.assertIsNone(merge_regen.run(self.t, self.cfg, self.m, lines))
        self.assertEqual(git_out(self.m, "rev-parse", "HEAD"), head)
        self.assertIn("no change", "\n".join(lines))

    def test_failing_command_is_blocked_with_output_and_commits_nothing(self):  # C3
        code = f"open({OTHER!r}, 'w').write('o'); print('boom-marker'); raise SystemExit(3)"
        self._set_regen(py_cmd(code), paths=(GEN, OTHER))
        head = git_out(self.m, "rev-parse", "HEAD")
        lines: list[str] = []
        result = merge_regen.run(self.t, self.cfg, self.m, lines)
        assert result is not None
        verdict, text = result
        self.assertEqual(verdict, BLOCKED)
        self.assertIn("boom-marker", text)
        self.assertIn("exit 3", text)
        self.assertEqual(git_out(self.m, "rev-parse", "HEAD"), head)

    def test_missing_executable_is_blocked_and_commits_nothing(self):  # C3: the command cannot start
        self._set_regen(shlex.join([f"{self.t}/nosuchtool", "x"]))
        head = git_out(self.m, "rev-parse", "HEAD")
        lines: list[str] = []
        result = merge_regen.run(self.t, self.cfg, self.m, lines)
        assert result is not None
        verdict, text = result
        self.assertEqual(verdict, BLOCKED)
        self.assertIn("cannot start", text)
        self.assertIn("nosuchtool", text)
        self.assertEqual(git_out(self.m, "rev-parse", "HEAD"), head)

    def test_change_outside_paths_is_not_committed(self):  # C3 (success path): only the listed path is committed
        self._set_regen(gen_cmd("generated\n", extra="other\n"))
        with open(f"{self.m}/{OTHER}", "w") as fh:  # the owner's staged work, outside the regen paths
            fh.write("owner")
        sh("-C", self.m, "add", OTHER)
        head = git_out(self.m, "rev-parse", "HEAD")
        lines: list[str] = []
        self.assertIsNone(merge_regen.run(self.t, self.cfg, self.m, lines))
        self.assertNotEqual(git_out(self.m, "rev-parse", "HEAD"), head)
        self.assertEqual(git_out(self.m, "ls-tree", "--name-only", "HEAD", "--", OTHER), "")
        self.assertEqual(git_out(self.m, "ls-tree", "--name-only", "HEAD", "--", GEN), GEN)
        self.assertEqual(git_out(self.m, "diff", "--cached", "--name-only"), OTHER)  # still staged, not committed

    def test_unset_setting_runs_nothing(self):  # C4: no row, so no command runs and nothing is committed
        self.cfg.pop(REGENERATE_KEY, None)
        self._cfg()
        head = git_out(self.m, "rev-parse", "HEAD")
        lines: list[str] = []
        self.assertIsNone(merge_regen.run(self.t, self.cfg, self.m, lines))
        self.assertEqual(lines, [])
        self.assertEqual(git_out(self.m, "rev-parse", "HEAD"), head)


if __name__ == "__main__":
    unittest.main()
