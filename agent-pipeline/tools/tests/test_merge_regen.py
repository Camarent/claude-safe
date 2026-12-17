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
from pipeline.configuration import BLOCKED, REGENERATE_KEY, regenerate_rows
from pipeline.configuration.errors import ConfigError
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

    def test_untracked_file_under_paths_blocks_before_command_runs(self):  # C1
        with open(f"{self.m}/{GEN}", "w") as fh:  # the owner's untracked work under the row's paths
            fh.write("owner")
        marker = f"{self.t}/ran"
        self._set_regen(py_cmd(f"open({marker!r}, 'w').write('x')"))
        head = git_out(self.m, "rev-parse", "HEAD")
        lines: list[str] = []
        result = merge_regen.run(self.t, self.cfg, self.m, lines)
        assert result is not None
        verdict, text = result
        self.assertEqual(verdict, BLOCKED)
        self.assertIn(GEN, text)
        self.assertFalse(os.path.exists(marker), "the command must not run")
        self.assertEqual(git_out(self.m, "rev-parse", "HEAD"), head)

    def test_modified_tracked_file_under_paths_blocks_before_command_runs(self):  # C1
        with open(f"{self.m}/f", "w") as fh:  # the owner's edit of a tracked file under the row's paths
            fh.write("owner")
        marker = f"{self.t}/ran"
        self._set_regen(py_cmd(f"open({marker!r}, 'w').write('x')"), paths=("f",))
        head = git_out(self.m, "rev-parse", "HEAD")
        result = merge_regen.run(self.t, self.cfg, self.m, [])
        assert result is not None
        verdict, text = result
        self.assertEqual(verdict, BLOCKED)
        self.assertIn("f", text)
        self.assertFalse(os.path.exists(marker), "the command must not run")
        self.assertEqual(git_out(self.m, "rev-parse", "HEAD"), head)

    def test_unsafe_row_paths_are_rejected(self):  # C2
        forms = {
            "lone dot": ".",
            "lone dot with slash": "./",
            "pathspec magic": ":(glob)*",
            "star glob": "gen/*.txt",
            "question mark glob": "gen/?.txt",
            "opening square bracket glob": "gen/[ab].txt",
            "absolute path": f"{self.t}/x",
            "parent segment": "../escape.txt",
            "parent segment inside": "a/../../escape.txt",
        }
        for form, path in forms.items():
            with self.subTest(form=form):
                self.cfg[REGENERATE_KEY] = [{"cmd": "true", "paths": [path]}]
                with self.assertRaises(ConfigError):
                    regenerate_rows(self.cfg)

    def test_folder_star_row_is_refused_and_untracked_file_is_not_committed(self):  # C2
        os.makedirs(f"{self.m}/gen")
        with open(f"{self.m}/gen/new.txt", "w") as fh:  # untracked file inside the folder the glob would match
            fh.write("owner")
        self._set_regen(py_cmd("pass"), paths=("gen/*",))
        head = git_out(self.m, "rev-parse", "HEAD")
        with self.assertRaises(ConfigError):
            merge_regen.run(self.t, self.cfg, self.m, [])
        self.assertEqual(git_out(self.m, "rev-parse", "HEAD"), head)
        self.assertEqual(git_out(self.m, "ls-files", "gen"), "")

    def test_nested_row_path_is_accepted(self):  # C2 decoy: an ordinary nested path is fine
        self.cfg[REGENERATE_KEY] = [{"cmd": "true", "paths": ["docs/gen/out.txt"]}]
        self.assertEqual(regenerate_rows(self.cfg), [{"cmd": "true", "paths": ["docs/gen/out.txt"]}])

    def test_command_rewriting_tracked_file_outside_paths_is_blocked(self):  # C3
        self._set_regen(py_cmd("open('f', 'w').write('changed')"))
        head = git_out(self.m, "rev-parse", "HEAD")
        result = merge_regen.run(self.t, self.cfg, self.m, [])
        assert result is not None
        verdict, text = result
        self.assertEqual(verdict, BLOCKED)
        self.assertIn("outside its paths", text)
        self.assertIn("f", text)
        self.assertEqual(git_out(self.m, "rev-parse", "HEAD"), head)

    def test_command_rewriting_already_dirty_file_outside_paths_is_blocked(self):  # C3: dirt pre-exists, the command rewrites it again
        with open(f"{self.m}/f", "w") as fh:  # the owner's unstaged edit, outside the regen paths
            fh.write("owner")
        self._set_regen(py_cmd("open('f', 'w').write('changed')"))
        head = git_out(self.m, "rev-parse", "HEAD")
        result = merge_regen.run(self.t, self.cfg, self.m, [])
        assert result is not None
        verdict, text = result
        self.assertEqual(verdict, BLOCKED)
        self.assertIn("outside its paths", text)
        self.assertIn("f", text)
        self.assertEqual(git_out(self.m, "rev-parse", "HEAD"), head)

    def test_command_creating_file_outside_paths_is_blocked(self):  # C3
        self._set_regen(gen_cmd("generated\n", extra="other\n"))
        head = git_out(self.m, "rev-parse", "HEAD")
        result = merge_regen.run(self.t, self.cfg, self.m, [])
        assert result is not None
        verdict, text = result
        self.assertEqual(verdict, BLOCKED)
        self.assertIn(OTHER, text)
        self.assertEqual(git_out(self.m, "rev-parse", "HEAD"), head)

    def test_leftover_of_failing_command_is_named(self):  # C3: non-zero exit still names files outside its paths
        code = f"open({OTHER!r}, 'w').write('o'); raise SystemExit(3)"
        self._set_regen(py_cmd(code), paths=(GEN,))
        result = merge_regen.run(self.t, self.cfg, self.m, [])
        assert result is not None
        verdict, text = result
        self.assertEqual(verdict, BLOCKED)
        self.assertIn("exit 3", text)
        self.assertIn(OTHER, text)

    def test_change_outside_paths_is_not_committed(self):  # C4: the dirt pre-exists, the command leaves it alone
        self._set_regen(gen_cmd("generated\n"))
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
