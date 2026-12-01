import os
import sys
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

from pipeline import vibe_guard as vg  # noqa: E402 (the sys.path line above must run first)
from pipeline.configuration import ENV_SCRATCH_DIR, PRACTICES_DIR  # noqa: E402 (the sys.path line above must run first)
from tests.support.gitrepo import git  # noqa: E402 (the sys.path line above must run first)
from tests.support.tmpdirs import tracked_mkdtemp  # noqa: E402 (the sys.path line above must run first)

AGENTS = os.path.normpath(os.path.join(TOOLS, "..", "agents"))


def _job():
    """-> (worktree, scratch) temp dirs for one test; both are removed when the test ends."""
    return tracked_mkdtemp(prefix="wt-"), tracked_mkdtemp(prefix="scratch-")


def _repo():
    """-> a throwaway git repo with one committed .gitignore (ignores ign.log) and a.py."""
    d = tracked_mkdtemp(prefix="repo-")
    git(d, "init", "-q")
    with open(os.path.join(d, ".gitignore"), "w", encoding="utf-8") as f:
        f.write("ign.log\n")
    with open(os.path.join(d, "a.py"), "w", encoding="utf-8") as f:
        f.write("x = 1\n")
    git(d, "add", ".")
    git(d, "commit", "-q", "-m", "base")
    return d


class ConfineTest(unittest.TestCase):
    def test_scratch_argument_needs_no_process_environment(self):
        """The driver passes the job scratch dir per job in env_extra, never in the process environment: a live run failed with 'ENV_SCRATCH_DIR is not set' and fell back to claude."""
        wt, scratch = _job()
        home = tracked_mkdtemp(prefix="home-")
        env = {k: v for k, v in os.environ.items() if k != ENV_SCRATCH_DIR}
        with mock.patch.dict(os.environ, env, clear=True):
            path = vg.confine(wt, home, scratch)
        self.assertTrue(os.path.realpath(path).startswith(os.path.realpath(scratch) + os.sep))

    def test_key_file_is_linked_not_read(self):
        """A live run failed with 'Missing MISTRAL_API_KEY': VIBE_HOME is the job dir, so the user's ~/.vibe/.env must be linked into it."""
        wt, scratch = _job()
        home = tracked_mkdtemp(prefix="home-")
        os.makedirs(os.path.join(home, ".vibe"))
        key = os.path.join(home, ".vibe", ".env")
        with open(key, "w", encoding="utf-8") as f:
            f.write("MISTRAL_API_KEY=not-a-real-key\n")
        path = vg.confine(wt, home, scratch)
        link = os.path.join(os.path.dirname(path), ".env")
        self.assertTrue(os.path.islink(link))
        self.assertEqual(os.path.realpath(link), os.path.realpath(key))
        vg.confine(wt, home, scratch)  # a second run replaces the link without an error
        self.assertTrue(os.path.islink(link))

    def test_no_key_file_means_no_link(self):
        wt, scratch = _job()
        home = tracked_mkdtemp(prefix="home-")
        path = vg.confine(wt, home, scratch)
        self.assertFalse(os.path.lexists(os.path.join(os.path.dirname(path), ".env")))

    def test_config_written_under_scratch(self):
        wt, scratch = _job()
        home = tracked_mkdtemp(prefix="home-")
        with mock.patch.dict(os.environ, {ENV_SCRATCH_DIR: scratch}):
            path = vg.confine(wt, home)
        self.assertTrue(os.path.realpath(path).startswith(os.path.realpath(scratch) + os.sep))
        self.assertFalse(os.path.realpath(path).startswith(os.path.realpath(os.path.join(home, ".vibe")) + os.sep))
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn('outside_workdir = "deny"', text)
        self.assertIn("include_project_context = false", text)
        self.assertIn('[tools.bash]\npermission = "always"', text)
        self.assertIn('event = "process_start"', text)
        self.assertIn('event = "pre_tool"', text)

    def test_refuses_scratch_under_vibe_home(self):
        wt, _ = _job()
        home = tracked_mkdtemp(prefix="home-")
        scratch = os.path.join(home, ".vibe", "job")
        with mock.patch.dict(os.environ, {ENV_SCRATCH_DIR: scratch}), self.assertRaises(ValueError):
            vg.confine(wt, home)

    def test_needs_scratch_env(self):
        wt, _ = _job()
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop(ENV_SCRATCH_DIR, None)
            with self.assertRaises(ValueError):
                vg.confine(wt, tracked_mkdtemp(prefix="home-"))


class ToolsTest(unittest.TestCase):
    def test_dev_tools(self):
        tools = vg.frontmatter_tools(os.path.join(AGENTS, "dev.md"))
        self.assertEqual(vg.enabled_tools(tools), ["read", "edit", "write", "bash", "grep"])

    def test_docs_writer_and_reviewer_tools(self):
        self.assertEqual(vg.enabled_tools(vg.frontmatter_tools(os.path.join(AGENTS, "docs-writer.md"))), ["read", "write", "edit", "bash", "grep"])
        self.assertEqual(vg.enabled_tools(vg.frontmatter_tools(os.path.join(AGENTS, "reviewer.md"))), ["read", "grep", "bash", "edit", "write"])

    def test_unmapped_tools_dropped(self):
        self.assertEqual(vg.enabled_tools(["Task", "Read", "Glob"]), ["read"])

    def test_add_dirs_is_practices(self):
        home = tracked_mkdtemp(prefix="home-")
        self.assertEqual(vg.add_dirs(home), [PRACTICES_DIR])
        self.assertTrue(os.path.isdir(vg.add_dirs()[0]), "the --add-dir folder must exist: a live run failed with /home/cam/practices")


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.wt, self.scratch = _job()

    def _ok(self, data):
        self.assertEqual(vg.check(data, self.wt, self.scratch), "", data)

    def _denied(self, data):
        self.assertNotEqual(vg.check(data, self.wt, self.scratch), "", data)

    def test_write_inside_worktree_allowed_outside_denied(self):
        self._ok({"tool_name": "file_system.write_file", "args": {"path": os.path.join(self.wt, "a.py")}})
        self._denied({"tool_name": "file_system.write_file", "args": {"path": "/etc/passwd-like"}})

    def test_edit_outside_denied(self):
        self._ok({"tool_name": "file_system.edit", "args": {"path": "a.py"}})
        self._denied({"tool_name": "file_system.edit", "args": {"path": os.path.join(os.path.dirname(self.wt), "x.py")}})

    def test_shell_redirect_outside_denied(self):
        self._ok({"tool_name": "bash", "args": {"command": "echo hi > out.txt 2>&1"}})
        self._denied({"tool_name": "bash", "args": {"command": "echo hi > " + os.path.join(os.path.dirname(self.wt), "x.txt")}})
        self._denied({"tool_name": "bash", "args": {"command": "echo x > ~/.bashrc"}})
        self._denied({"tool_name": "bash", "args": {"command": "echo x > $HOME/x"}})
        self._denied({"tool_name": "bash", "args": {"command": "echo x > $VIBE_GUARD_NO_SUCH_VAR/x"}})
        self._denied({"tool_name": "bash", "args": {"command": "echo x > ~no_such_user_vg/x"}})
        self._denied({"tool_name": "bash", "args": {"command": "echo x >| " + os.path.join(os.path.dirname(self.wt), "x")}})
        self._denied({"tool_name": "bash", "args": {"command": "echo x >& " + os.path.join(os.path.dirname(self.wt), "x")}})
        self._denied({"tool_name": "bash", "args": {"command": "echo x &> " + os.path.join(os.path.dirname(self.wt), "x")}})
        self._ok({"tool_name": "bash", "args": {"command": "echo x >| out.txt"}})
        self._ok({"tool_name": "bash", "args": {"command": "echo x >& out.txt"}})
        outside = os.path.join(os.path.dirname(self.wt), "x.txt")
        self._denied({"tool_name": "bash", "args": {"command": 'echo x > "' + outside + '"'}})
        self._denied({"tool_name": "bash", "args": {"command": "echo x > '" + outside + "'"}})
        self._denied({"tool_name": "bash", "args": {"command": 'echo x >"' + outside + '"'}})
        self._ok({"tool_name": "bash", "args": {"command": 'echo x > "out.txt"'}})
        self._ok({"tool_name": "bash", "args": {"command": "echo x > 'out dir/x.txt'"}})

    def test_git_push_denied(self):
        self._ok({"tool_name": "bash", "args": {"command": "git status"}})
        self._denied({"tool_name": "bash", "args": {"command": "git push origin HEAD"}})

    def test_git_commit_only_through_wt(self):
        self._ok({"tool_name": "bash", "args": {"command": "python3 -I .claude/tools/wt.py commit --stage s --task t --subject 'x'"}})
        self._denied({"tool_name": "bash", "args": {"command": "git commit -m x"}})
        self._denied({"tool_name": "bash", "args": {"command": 'git commit -m "wt.py commit"'}})

    def test_git_global_options_do_not_hide_push_or_commit(self):
        self._ok({"tool_name": "bash", "args": {"command": "git -C . status"}})
        self._denied({"tool_name": "bash", "args": {"command": "git -C . push origin HEAD"}})
        self._denied({"tool_name": "bash", "args": {"command": "git -c k=v commit -m y"}})
        self._denied({"tool_name": "bash", "args": {"command": "GIT_DIR=.git git --git-dir=.git push"}})
        self._denied({"tool_name": "bash", "args": {"command": "/usr/bin/git push origin HEAD"}})
        self._denied({"tool_name": "bash", "args": {"command": "./git commit -m x"}})
        self._denied({"tool_name": "bash", "args": {"command": "FOO=/tmp/x git push"}})
        self._denied({"tool_name": "bash", "args": {"command": "git status & git push origin HEAD"}})
        self._denied({"tool_name": "bash", "args": {"command": "git status\ngit push origin HEAD"}})
        self._denied({"tool_name": "bash", "args": {"command": "env git push"}})
        self._denied({"tool_name": "bash", "args": {"command": "env -i A=1 git push"}})
        self._denied({"tool_name": "bash", "args": {"command": "command git push"}})
        self._denied({"tool_name": "bash", "args": {"command": "exec git commit -m x"}})
        self._denied({"tool_name": "bash", "args": {"command": "nohup git push"}})
        self._denied({"tool_name": "bash", "args": {"command": 'bash -c "git push"'}})
        self._denied({"tool_name": "bash", "args": {"command": "echo $(git push)"}})
        self._denied({"tool_name": "bash", "args": {"command": "echo `git push`"}})
        self._denied({"tool_name": "bash", "args": {"command": "(git push)"}})
        self._denied({"tool_name": "bash", "args": {"command": "true && bash -lc 'env git commit -m x'"}})
        self._denied({"tool_name": "bash", "args": {"command": "timeout 60 git push"}})
        self._denied({"tool_name": "bash", "args": {"command": "timeout -k 5 60 git push"}})
        self._denied({"tool_name": "bash", "args": {"command": "nice git commit -m x"}})
        self._denied({"tool_name": "bash", "args": {"command": "nice -n 5 git push"}})
        self._denied({"tool_name": "bash", "args": {"command": "ionice -c 3 git push"}})
        self._denied({"tool_name": "bash", "args": {"command": "stdbuf -oL git push"}})
        self._denied({"tool_name": "bash", "args": {"command": "xargs git push"}})
        self._denied({"tool_name": "bash", "args": {"command": "sudo git push"}})
        self._denied({"tool_name": "bash", "args": {"command": "sudo -u root git commit -m x"}})
        self._denied({"tool_name": "bash", "args": {"command": "env -S 'git push'"}})
        self._denied({"tool_name": "bash", "args": {"command": "env --split-string='git push'"}})
        self._denied({"tool_name": "bash", "args": {"command": "env -i A=1 timeout 5 git push"}})
        self._denied({"tool_name": "bash", "args": {"command": "/usr/bin/pytest tests"}})
        self._ok({"tool_name": "bash", "args": {"command": "timeout 60 git status"}})
        self._ok({"tool_name": "bash", "args": {"command": "env -S 'git status'"}})

    def test_write_tool_without_path_denied(self):
        self._denied({"tool_name": "file_system.write_file", "args": {"content": "x"}})
        self._denied({"tool_name": "file_system.edit", "args": {"path": ""}})

    def test_bash_without_string_command_denied(self):
        self._denied({"tool_name": "bash", "args": {}})
        self._denied({"tool_name": "bash", "args": {"command": ["git", "push"]}})

    def test_test_runner_must_be_qrun(self):
        self._ok({"tool_name": "bash", "args": {"command": "cs-qrun -- python3 -I .claude/tools/ptest.py test_vibe_guard.py"}})
        self._denied({"tool_name": "bash", "args": {"command": "python3 -m pytest tests"}})
        self._denied({"tool_name": "bash", "args": {"command": "/usr/bin/pytest tests"}})
        self._denied({"tool_name": "bash", "args": {"command": "echo ok & pytest tests"}})
        self._denied({"tool_name": "bash", "args": {"command": "env pytest tests"}})
        self._denied({"tool_name": "bash", "args": {"command": 'bash -c "pytest tests"'}})
        self._denied({"tool_name": "bash", "args": {"command": "echo $(pytest tests)"}})
        self._ok({"tool_name": "bash", "args": {"command": 'bash -c "cs-qrun -- pytest tests"'}})
        self._denied({"tool_name": "bash", "args": {"command": "timeout 60 pytest tests"}})
        self._denied({"tool_name": "bash", "args": {"command": "nice -n 5 pytest tests"}})
        self._denied({"tool_name": "bash", "args": {"command": "xargs pytest tests"}})
        self._denied({"tool_name": "bash", "args": {"command": "sudo -u root pytest tests"}})
        self._ok({"tool_name": "bash", "args": {"command": "timeout 60 cs-qrun -- pytest tests"}})

    def test_lp_nav_allowed(self):
        self._ok({"tool_name": "bash", "args": {"command": "lp nav def .claude/tools/pipeline/vibe_guard.py check"}})

    def test_hook_main_denies_with_json(self):
        import io

        data = '{"tool_name": "bash", "args": {"command": "git push"}}'
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(data)), mock.patch("sys.stdout", out):
            self.assertEqual(vg.hook_main(["pre-tool", self.wt, self.scratch]), 0)
        self.assertIn('"decision": "deny"', out.getvalue())

    def test_hook_main_fails_closed_on_bad_input(self):
        import io

        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO("not json")), mock.patch("sys.stdout", out):
            vg.hook_main(["pre-tool", self.wt, self.scratch])
        self.assertIn('"decision": "deny"', out.getvalue())

    def test_hook_main_short_argv_denies_and_returns_zero(self):
        import io

        out = io.StringIO()
        with mock.patch("sys.stdout", out):
            self.assertEqual(vg.hook_main(["pre-tool"]), 0)
        self.assertIn('"decision": "deny"', out.getvalue())


class DiffCheckTest(unittest.TestCase):
    def test_clean_diff(self):
        d = _repo()
        with open(os.path.join(d, "a.py"), "a", encoding="utf-8") as f:
            f.write("y = 2\n")
        self.assertEqual(vg.diff_check(d, "HEAD", ["a.py"]), [])

    def test_outside_allowed_set(self):
        d = _repo()
        with open(os.path.join(d, "other.txt"), "w", encoding="utf-8") as f:
            f.write("x\n")
        bad = vg.diff_check(d, "HEAD", ["a.py"])
        self.assertTrue(any(b.startswith("outside: other.txt") for b in bad), bad)

    def test_claude_path(self):
        d = _repo()
        os.makedirs(os.path.join(d, ".claude"))
        with open(os.path.join(d, ".claude", "x.md"), "w", encoding="utf-8") as f:
            f.write("x\n")
        bad = vg.diff_check(d, "HEAD", [".claude/x.md"])
        self.assertTrue(any(b.startswith("claude: .claude/x.md") for b in bad), bad)
        self.assertEqual(vg.diff_check(d, "HEAD", [".claude/x.md"], allow_claude=True), [])

    def test_ignored_path(self):
        d = _repo()
        with open(os.path.join(d, "ign.log"), "w", encoding="utf-8") as f:
            f.write("x\n")
        bad = vg.diff_check(d, "HEAD", ["ign.log"])
        self.assertEqual(bad, ["ignored: ign.log is git-ignored"])

    def test_report_without_verdict(self):
        d = _repo()
        with open(os.path.join(d, "report-a1.md"), "w", encoding="utf-8") as f:
            f.write("no verdict here\n")
        bad = vg.diff_check(d, "HEAD", ["report-a1.md"])
        self.assertTrue(any(b.startswith("report: report-a1.md") for b in bad), bad)
        with open(os.path.join(d, "report-a1.md"), "w", encoding="utf-8") as f:
            f.write("VERDICT: DONE\n")
        self.assertEqual(vg.diff_check(d, "HEAD", ["report-a1.md"]), [])

    def test_report_verdict_ok(self):
        d = tracked_mkdtemp(prefix="rep-")
        p = os.path.join(d, "r.md")
        with open(p, "w", encoding="utf-8") as f:
            f.write("VERDICT: BLOCKED\n")
        self.assertTrue(vg.report_verdict_ok(p))
        self.assertFalse(vg.report_verdict_ok(os.path.join(d, "missing.md")))

    def test_symlink_out_of_worktree(self):
        d = _repo()
        outside = tracked_mkdtemp(prefix="out-")
        os.symlink(os.path.join(outside, "secret"), os.path.join(d, "link"))
        bad = vg.diff_check(d, "HEAD", ["link"])
        self.assertTrue(any(b.startswith("symlink: link") for b in bad), bad)

    def test_bad_base_reported(self):
        d = _repo()
        bad = vg.diff_check(d, "no-such-rev-xyz", ["a.py"])
        self.assertTrue(any(b.startswith("base: no-such-rev-xyz") for b in bad), bad)

    def test_dotdot_path(self):
        d = _repo()
        with mock.patch.object(vg, "_changed", return_value=["../escape.py"]):
            bad = vg.diff_check(d, "HEAD", ["../escape.py"])
        self.assertTrue(any(b.startswith("dotdot: ../escape.py") for b in bad), bad)


if __name__ == "__main__":
    unittest.main()
