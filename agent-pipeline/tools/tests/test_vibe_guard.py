import contextlib
import io
import json
import os
import shlex
import sys
import tomllib
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

from pipeline import vibe_cd, vibe_confine_rules, vibe_deny, vibe_git
from pipeline import vibe_confine as vc
from pipeline import vibe_guard as vg
from pipeline.configuration import ENV_SCRATCH_DIR, PRACTICES_DIR, TOOLS_DIR, WORK_DIR, report_input_path
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

AGENTS = os.path.normpath(os.path.join(TOOLS, "..", "agents"))


def _job():
    """-> (worktree, scratch) temp dirs for one test; both are removed when the test ends."""
    return tracked_mkdtemp(prefix="wt-"), tracked_mkdtemp(prefix="scratch-")


def _work_folder() -> str:
    """-> a temp `<WORK_DIR>` folder: a protected output (plan, driver state, verdict) counts only inside one."""
    path = os.path.join(tracked_mkdtemp(prefix="outputs-"), WORK_DIR)
    os.makedirs(path)
    return path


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
        self.assertIn('default_approval_policy = "auto-approve"', text)
        self.assertIn("enable_auto_approve = true", text)
        self.assertIn('[tools.bash]\npermission = "always"', text)
        self.assertNotIn("[[hooks]]", text, "Vibe does not read hooks from config.toml: they are in hooks.toml")

    def _hooks(self, **kw):
        wt, scratch = _job()
        path = vg.confine(wt, tracked_mkdtemp(prefix="home-"), scratch, **kw)
        with open(os.path.join(os.path.dirname(path), vg.VIBE_HOOKS_NAME), "rb") as f:
            return tomllib.load(f)["hooks"], os.path.dirname(path)

    def test_hooks_file_has_the_fields_vibe_requires(self):
        """A live run showed the guard was never loaded: hooks were written to config.toml with `event`; Vibe reads <VIBE_HOME>/hooks.toml with name, type, command."""
        hooks, _ = self._hooks(max_denials=3)
        types = {
            "pre_agent",
            "pre_llm",
            "post_llm",
            "post_agent",
            "pre_tool",
            "post_tool",
            "notification",
            "session_start",
            "session_end",
        }  # Vibe's reference, hooks
        self.assertEqual(len({h["name"] for h in hooks}), len(hooks), "hook names are unique")
        for h in hooks:
            self.assertTrue(h["name"] and h["command"], h)
            self.assertIn(h["type"], types, h)
            self.assertNotIn("event", h)
        by_type = {h["type"]: h for h in hooks}
        self.assertTrue(by_type["pre_tool"].get("strict"), "a failing guard blocks the call")
        self.assertEqual(by_type["notification"]["match"], "approval_requested")
        self.assertIn("pre_llm", by_type)

    def test_pre_tool_hook_carries_the_work_dir_read_root(self):
        """The project work dir reaches the pre_tool hook as the named argument read=<dir>, so a recursive read may reach it."""
        work = tracked_mkdtemp(prefix="work-")
        wt, scratch = _job()
        path = vg.confine(wt, tracked_mkdtemp(prefix="home-"), scratch, read=work)
        with open(os.path.join(os.path.dirname(path), vg.VIBE_HOOKS_NAME), "rb") as f:
            hooks = tomllib.load(f)["hooks"]
        guard = next(h for h in hooks if h["type"] == "pre_tool")["command"]
        self.assertIn(f"read={work}", shlex.split(guard), guard)
        plain = vg.confine(wt, tracked_mkdtemp(prefix="home-"), scratch)
        with open(os.path.join(os.path.dirname(plain), vg.VIBE_HOOKS_NAME), "rb") as f:
            no_read = next(h for h in tomllib.load(f)["hooks"] if h["type"] == "pre_tool")["command"]
        self.assertFalse(any(t.startswith("read=") for t in shlex.split(no_read)), no_read)

    def test_each_session_gets_its_own_home(self):
        """The job scratch dir is shared by parallel sessions: one config path per stage let them overwrite each other's worktree path."""
        wt, scratch = _job()
        home = tracked_mkdtemp(prefix="home-")
        a, b = vg.confine(wt, home, scratch), vg.confine(wt, home, scratch)
        self.assertNotEqual(os.path.dirname(a), os.path.dirname(b))

    def test_stop_hook_carries_the_limit_and_the_mark(self):
        hooks, _ = self._hooks(max_denials=4, mark="vibe blocked")
        stop = next(h for h in hooks if h["type"] == "pre_llm")["command"]
        self.assertTrue(stop.endswith(" 4 'vibe blocked'"), stop)

    def test_pre_tool_hook_carries_the_report_path(self):
        """The report path reaches the pre_tool hook as the named argument report=<path>, so the hook can allow that one write."""
        reports = tracked_mkdtemp(prefix="reports-")
        report = os.path.join(reports, "report-a177.md")
        wt, scratch = _job()
        path = vg.confine(wt, tracked_mkdtemp(prefix="home-"), scratch, own=vg.OwnReport(report))
        with open(os.path.join(os.path.dirname(path), vg.VIBE_HOOKS_NAME), "rb") as f:
            hooks = tomllib.load(f)["hooks"]
        guard = next(h for h in hooks if h["type"] == "pre_tool")["command"]
        self.assertIn(f"report={report}", shlex.split(guard), guard)
        plain = vg.confine(wt, tracked_mkdtemp(prefix="home-"), scratch)
        with open(os.path.join(os.path.dirname(plain), vg.VIBE_HOOKS_NAME), "rb") as f:
            no_report = next(h for h in tomllib.load(f)["hooks"] if h["type"] == "pre_tool")["command"]
        self.assertFalse(any(t.startswith("report=") for t in shlex.split(no_report)), no_report)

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
        self.assertEqual(vg.enabled_tools(tools), ["read_file", "edit", "write_file", "bash", "grep"])

    def test_docs_writer_and_reviewer_tools(self):
        self.assertEqual(vg.enabled_tools(vg.frontmatter_tools(os.path.join(AGENTS, "docs-writer.md"))), ["read_file", "write_file", "edit", "bash", "grep"])
        self.assertEqual(vg.enabled_tools(vg.frontmatter_tools(os.path.join(AGENTS, "reviewer.md"))), ["read_file", "grep", "bash", "edit", "write_file"])

    def test_unclosed_fence_still_reads_tools(self):
        """An unclosed frontmatter fence keeps the old rule: the `tools:` scan runs to the end of the file."""
        role = os.path.join(tracked_mkdtemp(prefix="role-"), "unclosed.md")
        with open(role, "w", encoding="utf-8") as f:
            f.write("---\nname: x\ntools: Read, Edit\nbody line\n")
        self.assertEqual(vg.frontmatter_tools(role), ["Read", "Edit"])

    def test_closing_fence_with_trailing_space_reads_tools(self):
        """A closing `--- ` (trailing space) closes the fence: the tools line before it is read, as before."""
        role = os.path.join(tracked_mkdtemp(prefix="role-"), "spaced.md")
        with open(role, "w", encoding="utf-8") as f:
            f.write("---\nname: x\ntools: Read, Edit\n--- \nbody\n")
        self.assertEqual(vg.frontmatter_tools(role), ["Read", "Edit"])

    def test_the_tool_names_are_the_ones_vibe_has(self):
        """`--enabled-tools read` matched no tool: Vibe named the real read_file tool "not enabled" and denied every read ("approval policy", approvalSource never). The names come from Vibe's reference."""
        self.assertEqual(
            set(vg.enabled_tools(["Read", "Edit", "Write", "Grep", "Bash"])),
            {"read_file", "edit", "write_file", "bash", "grep"},
            "Vibe 3.1 has a built-in grep tool (recursive, always allowed); Glob has none, search by name goes through find",
        )

    def test_unmapped_tools_dropped(self):
        self.assertEqual(vg.enabled_tools(["Task", "Read", "Glob"]), ["read_file"])

    def test_add_dirs_is_practices_and_tools(self):
        home = tracked_mkdtemp(prefix="home-")
        self.assertEqual(vg.add_dirs(home), [PRACTICES_DIR, TOOLS_DIR])
        for folder in vg.add_dirs():
            self.assertTrue(os.path.isdir(folder), "the --add-dir folder must exist: a live run failed on a folder that was not there")


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.wt, self.scratch = _job()

    def _ok(self, data):
        self.assertEqual(vg.check(data, self.wt, self.scratch), "", data)

    def _denied(self, data):
        self.assertNotEqual(vg.check(data, self.wt, self.scratch), "", data)

    def test_write_inside_worktree_allowed_outside_denied(self):
        self._ok({"tool_name": "file_system.write_file", "tool_input": {"path": os.path.join(self.wt, "a.py")}})
        self._denied({"tool_name": "file_system.write_file", "tool_input": {"path": "/etc/passwd-like"}})

    def test_edit_outside_denied(self):
        self._ok({"tool_name": "file_system.edit", "tool_input": {"path": "a.py"}})
        self._denied({"tool_name": "file_system.edit", "tool_input": {"path": os.path.join(os.path.dirname(self.wt), "x.py")}})

    def test_report_path_write_allowed_siblings_denied(self):
        reports = tracked_mkdtemp(prefix="reports-")
        report = os.path.join(reports, "report-a94.md")
        write = {"tool_name": "file_system.write_file", "tool_input": {"path": report}}
        self.assertEqual(vg.check(write, self.wt, self.scratch, report), "")
        sibling = {"tool_name": "file_system.write_file", "tool_input": {"path": os.path.join(reports, "report-a95.md")}}
        self.assertNotEqual(vg.check(sibling, self.wt, self.scratch, report), "")
        self.assertNotEqual(vg.check(write, self.wt, self.scratch), "")  # no report path given: denied

    def test_listed_output_write_allowed_unlisted_refused(self):
        """A work-folder file the task's Outputs line names may be written outside the worktree; another file in the same dir, and the same file with no outputs given, are denied."""
        outdir = tracked_mkdtemp(prefix="outputs-")
        listed = os.path.join(outdir, "notes.md")
        write = {"tool_name": "file_system.write_file", "tool_input": {"path": listed}}
        self.assertEqual(vg.check(write, self.wt, self.scratch, "", "", (listed,)), "")
        sibling = {"tool_name": "file_system.write_file", "tool_input": {"path": os.path.join(outdir, "other.md")}}
        self.assertNotEqual(vg.check(sibling, self.wt, self.scratch, "", "", (listed,)), "")
        self.assertNotEqual(vg.check(write, self.wt, self.scratch), "")  # no outputs given: denied

    def test_listed_output_escape_and_symlink_refused(self):
        """A '..' spelling or a symlink on the way to a listed output resolves elsewhere: the write is denied even though the output is listed."""
        outdir = tracked_mkdtemp(prefix="outputs-")
        elsewhere = tracked_mkdtemp(prefix="elsewhere-")
        listed = os.path.join(outdir, "notes.md")
        dotdot = {"tool_name": "file_system.write_file", "tool_input": {"path": os.path.join(outdir, "sub", "..", "notes.md")}}
        self.assertNotEqual(vg.check(dotdot, self.wt, self.scratch, "", "", (listed,)), "")
        link = os.path.join(outdir, "link")
        os.symlink(elsewhere, link)
        via_link = os.path.join(link, "notes.md")
        self.assertNotEqual(vg.check({"tool_name": "file_system.write_file", "tool_input": {"path": via_link}}, self.wt, self.scratch, "", "", (via_link,)), "")
        self.assertNotEqual(
            vg.check(
                {"tool_name": "file_system.write_file", "tool_input": {"path": os.path.join(elsewhere, "notes.md")}}, self.wt, self.scratch, "", "", (listed,)
            ),
            "",
        )
        plan = os.path.join(_work_folder(), "Plan.md")
        alias = os.path.join(self.wt, "x.md")
        os.symlink(plan, alias)
        self.assertNotEqual(vg.check({"tool_name": "file_system.write_file", "tool_input": {"path": alias}}, self.wt, self.scratch, "", "", (plan,)), "")

    def test_protected_output_refused_even_when_listed(self):
        """Plan, task, driver-state and verdict files stay refused when a task's Outputs line lists them."""
        outdir = _work_folder()
        for name in ("Plan.md", "TASKS.md", "task-13.md", "orch.jsonl", "report-a1.md"):
            path = os.path.join(outdir, name)
            write = {"tool_name": "file_system.write_file", "tool_input": {"path": path}}
            self.assertNotEqual(vg.check(write, self.wt, self.scratch, "", "", (path,)), "", name)

    def test_driver_state_and_other_verdict_files_refused_even_when_listed(self):
        """Driver state (wave.pgid, base.txt), a plan review, an audit, a scope and a task gate report are protected by name or pattern: listed, still refused."""
        outdir = _work_folder()
        for name in (
            "wave.pgid",
            "base.txt",
            "plan-review.md",
            "acceptance.md",
            "audit-sec.md",
            "scope-task-1.md",
            "taskgates-all-task-1-r1.md",
            "taskgates-task-1.sha",
            "feature.lock",
            "chain.md",
            "ESCALATE.md",
            "plan-notes.md",
        ):
            with self.subTest(name=name):
                path = os.path.join(outdir, name)
                write = {"tool_name": "file_system.write_file", "tool_input": {"path": path}}
                self.assertNotEqual(vg.check(write, self.wt, self.scratch, "", "", (path,)), "")

    def test_relative_spelling_of_a_listed_output_refused_with_its_absolute_path(self):
        """A listed output spelled relative to the worktree (`.work/<stage>/notes.md`) would land in the worktree: refused, the absolute path named. Other worktree paths stay allowed."""
        outdir = tracked_mkdtemp(prefix="outputs-")
        listed = os.path.join(outdir, WORK_DIR, "s", "notes.md")
        spelled = {"tool_name": "file_system.write_file", "tool_input": {"path": os.path.join(WORK_DIR, "s", "notes.md")}}
        why = vg.check(spelled, self.wt, self.scratch, "", "", (listed,))
        self.assertIn(listed, why)
        other = {"tool_name": "file_system.write_file", "tool_input": {"path": os.path.join("docs", "a.md")}}
        self.assertEqual(vg.check(other, self.wt, self.scratch, "", "", (listed,)), "")

    def test_hook_main_output_arg_allows_listed_file(self):
        """Argv with output=<path>: the listed file's write is allowed through the pre-tool hook, and a file not listed is denied."""
        import io

        outdir = tracked_mkdtemp(prefix="outputs-")
        listed = os.path.join(outdir, "notes.md")
        argv = ["pre-tool", self.wt, self.scratch, self.scratch, f"output={listed}"]
        write = {"tool_name": "file_system.write_file", "tool_input": {"path": listed}}
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(json.dumps(write))), mock.patch("sys.stdout", out):
            self.assertEqual(vg.hook_main(argv), 0)
        self.assertEqual(out.getvalue(), "")
        other = {"tool_name": "file_system.write_file", "tool_input": {"path": os.path.join(outdir, "other.md")}}
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(json.dumps(other))), mock.patch("sys.stdout", out):
            self.assertEqual(vg.hook_main(argv), 0)
        self.assertIn("deny", out.getvalue())

    def test_shell_redirect_outside_denied(self):
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "echo hi > out.txt 2>&1"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "echo hi > " + os.path.join(os.path.dirname(self.wt), "x.txt")}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "echo x > ~/.bashrc"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "echo x > $HOME/x"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "echo x > $VIBE_GUARD_NO_SUCH_VAR/x"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "echo x > ~no_such_user_vg/x"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "echo x >| " + os.path.join(os.path.dirname(self.wt), "x")}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "echo x >& " + os.path.join(os.path.dirname(self.wt), "x")}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "echo x &> " + os.path.join(os.path.dirname(self.wt), "x")}})
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "echo x >| out.txt"}})
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "echo x >& out.txt"}})
        outside = os.path.join(os.path.dirname(self.wt), "x.txt")
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": 'echo x > "' + outside + '"'}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "echo x > '" + outside + "'"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": 'echo x >"' + outside + '"'}})
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": 'echo x > "out.txt"'}})
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "echo x > 'out dir/x.txt'"}})

    def test_fd_dup_before_find_delete_denied(self):
        """`2>&1` is a redirect: its `&` is no background cut, so `find` is the command word and its `-delete` is checked."""
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "2>&1 find . -delete"}})

    def test_out_dup_before_find_delete_denied(self):
        """`>&2` is a redirect: its `&` is no background cut, so `find` is the command word and its `-delete` is checked."""
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": ">&2 find . -delete"}})

    def test_both_redirect_before_find_delete_denied(self):
        """`&>o` is a redirect: its `&` is no background cut, so `find` is the command word and its `-delete` is checked."""
        self.assertEqual(vibe_git.segments_of("&>o find . -delete"), ["&>o find . -delete"])
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "&>o find . -delete"}})

    def test_stderr_null_redirect_before_find_delete_denied(self):
        """`2>/dev/null` before `find` keeps `find` the command word: its `-delete` is checked and denied."""
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "2>/dev/null find . -delete"}})

    def test_bare_out_redirect_before_find_delete_denied(self):
        """`>o` before `find` keeps `find` the command word: its `-delete` is checked and denied."""
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": ">o find . -delete"}})

    def test_redirect_then_fd_dup_before_find_delete_denied(self):
        """`>x 2>&1` are redirect words: `find` after them is the command word and its `-delete` is checked."""
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": ">x 2>&1 find . -delete"}})

    def test_background_amp_still_splits_before_find_delete(self):
        """A `&` between two commands is a background cut: the first `find .` and the second `find . -delete` are two segments, the second is denied."""
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "find . & find . -delete"}})

    def test_git_push_denied(self):
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "git status"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git push origin HEAD"}})

    def test_git_alias_config_denied_in_any_position(self):
        # an alias.* config key hides a push or commit behind another word: denied wherever the -c sits
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git -c alias.p=push p origin HEAD"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git -C . -c alias.p=push status"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git -calias.p=push status"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git --config-env alias.p=GIT_P status"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git --config-env=alias.p=GIT_P status"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "env git -c alias.p=push p"}})

    def test_git_alias_and_env_denied_through_eval(self):
        # eval runs its words as a command line: an alias or env config inside it is still refused
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "eval 'git -c alias.p=push p origin HEAD'"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "eval git -c alias.p=push p origin HEAD"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "eval 'GIT_CONFIG_COUNT=1 git status'"}})
        # decoy: eval of a non-git command stays allowed
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "eval echo hi"}})

    def test_git_non_alias_config_keeps_its_verdict(self):
        # decoy: a plain -c key is judged by the subcommand alone, as before
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "git -c user.name=x status"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git -c user.name=x commit -m y"}})

    def test_git_commit_only_through_wt(self):
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "python3 -I agent-pipeline/tools/wt.py commit --stage s --task t --subject 'x'"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git commit -m x"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": 'git commit -m "wt.py commit"'}})

    def test_git_global_options_do_not_hide_push_or_commit(self):
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "git -C . status"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git -C . push origin HEAD"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git -c k=v commit -m y"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "GIT_DIR=.git git --git-dir=.git push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "/usr/bin/git push origin HEAD"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "./git commit -m x"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "FOO=/tmp/x git push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git status & git push origin HEAD"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git status\ngit push origin HEAD"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "env git push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "env -i A=1 git push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "command git push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "exec git commit -m x"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "nohup git push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": 'bash -c "git push"'}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "echo $(git push)"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "echo `git push`"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "(git push)"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "true && bash -lc 'env git commit -m x'"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "timeout 60 git push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "timeout -k 5 60 git push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "nice git commit -m x"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "nice -n 5 git push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "ionice -c 3 git push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "stdbuf -oL git push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "xargs git push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "sudo git push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "sudo -u root git commit -m x"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "env -S 'git push'"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "env --split-string='git push'"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "env -i A=1 timeout 5 git push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "/usr/bin/pytest tests"}})
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "timeout 60 git status"}})
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "env -S 'git status'"}})

    def test_git_env_config_assign_before_git_denied(self):
        # GIT_CONFIG_COUNT / GIT_CONFIG_KEY_<n> set an alias through the env: denied before a git call
        self._denied(
            {
                "tool_name": "file_system.bash",
                "tool_input": {"command": "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p GIT_CONFIG_VALUE_0=push git p origin HEAD"},
            }
        )
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "GIT_CONFIG_KEY_0=alias.p git status"}})

    def test_env_config_assign_before_non_git_allowed(self):
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p python3 -I -c pass"}})

    def test_env_config_export_then_aliased_git_push_denied(self):
        # an export in an earlier segment sets the alias for the git call in the next one
        self._denied(
            {
                "tool_name": "file_system.bash",
                "tool_input": {"command": "export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p GIT_CONFIG_VALUE_0=push; git p origin HEAD"},
            }
        )

    def test_env_config_export_then_shell_wrapped_git_push_denied(self):
        # the git call sits in a `sh -c` body: the export in the outer segment still reaches it
        self._denied(
            {
                "tool_name": "file_system.bash",
                "tool_input": {"command": "export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p GIT_CONFIG_VALUE_0=push; sh -c 'git p origin HEAD'"},
            }
        )

    def test_env_config_parameters_prefix_before_aliased_git_push_denied(self):
        self._denied(
            {
                "tool_name": "file_system.bash",
                "tool_input": {"command": "GIT_CONFIG_PARAMETERS=\"'alias.p=push'\" git p origin HEAD"},
            }
        )

    def test_env_config_export_without_git_allowed(self):
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p; python3 -I -c pass"}})

    def test_env_config_decoy_names_allowed(self):
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "GIT_CONFIG_GLOBAL=x GIT_CONFIG_KEY_X=1 git status"}})

    def test_git_config_alias_write_denied_and_reads_allowed(self):
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git config alias.p push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git config --local alias.p push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git config --global alias.p push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git config --unset alias.p"}})
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "git config --get alias.p"}})
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "git config alias.p"}})
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "git config --list"}})
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "git config user.name x"}})

    def test_git_config_subcommand_alias_write_denied_and_get_allowed(self):
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git config set alias.p push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git config add alias.p push"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git config unset alias.p"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "git config set --local alias.p push"}})
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "git config get alias.p"}})
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "git config list"}})
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "git config set user.name x"}})

    def test_write_tool_without_path_denied(self):
        self._denied({"tool_name": "file_system.write_file", "tool_input": {"content": "x"}})
        self._denied({"tool_name": "file_system.edit", "tool_input": {"path": ""}})

    def test_bash_without_string_command_denied(self):
        self._denied({"tool_name": "file_system.bash", "tool_input": {}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": ["git", "push"]}})

    def test_test_runner_must_be_qrun(self):
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "cs-qrun -- python3 -I agent-pipeline/tools/ptest.py test_vibe_guard.py"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "python3 -m pytest tests"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "/usr/bin/pytest tests"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "echo ok & pytest tests"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "env pytest tests"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": 'bash -c "pytest tests"'}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "echo $(pytest tests)"}})
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": 'bash -c "cs-qrun -- pytest tests"'}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "timeout 60 pytest tests"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "nice -n 5 pytest tests"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "xargs pytest tests"}})
        self._denied({"tool_name": "file_system.bash", "tool_input": {"command": "sudo -u root pytest tests"}})
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "timeout 60 cs-qrun -- pytest tests"}})

    def test_lp_nav_allowed(self):
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "lp nav def agent-pipeline/tools/pipeline/vibe_guard.py check"}})

    def test_cs_plan_check_allowed(self):
        # Regression guard: replayed Vibe call 'cs-plan check --stage S' must never be refused by the guard.
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "cs-plan check --stage mistral-hardening"}})
        self._ok({"tool_name": "file_system.bash", "tool_input": {"command": "cs-plan check --feature F"}})

    def test_hook_main_denies_with_json(self):
        import io

        data = '{"tool_name": "file_system.bash", "tool_input": {"command": "git push"}}'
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

    def test_hook_main_report_arg_allows_report_and_denies_sibling(self):
        """Five args (pre-tool, worktree, scratch, state, report=<path>): the report write is allowed, its sibling in the same dir is denied."""
        import io

        reports = tracked_mkdtemp(prefix="reports-")
        report = os.path.join(reports, "report-a177.md")
        argv = ["pre-tool", self.wt, self.scratch, self.scratch, f"report={report}"]
        sibling = {"tool_name": "file_system.write_file", "tool_input": {"path": os.path.join(reports, "report-a178.md")}}
        for path in (report, report_input_path(report)):
            write = {"tool_name": "file_system.write_file", "tool_input": {"path": path}}
            out = io.StringIO()
            with mock.patch("sys.stdin", io.StringIO(json.dumps(write))), mock.patch("sys.stdout", out):
                self.assertEqual(vg.hook_main(argv), 0)
            self.assertEqual(out.getvalue(), "", path)
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(json.dumps(sibling))), mock.patch("sys.stdout", out):
            self.assertEqual(vg.hook_main(argv), 0)
        self.assertIn('"decision": "deny"', out.getvalue())


class RecursiveSearchTest(unittest.TestCase):
    """Vibe refuses a recursive reader (grep -r, ls -R) with no hint: a live session spent 60 calls on variants of it. The guard answers first, with the way out."""

    def setUp(self):
        self.wt, self.scratch = _job()

    def _reason(self, command):
        return vg.check({"tool_name": "file_system.bash", "tool_input": {"command": command}}, self.wt, self.scratch)

    def test_recursive_grep_inside_the_worktree_is_allowed(self):
        for cmd in (
            "grep -rn needle .",
            "grep --recursive needle docs",
            "grep -nr needle docs | head -3",
            "grep -rn needle docs/a.md docs",
            f"grep -rn needle {self.wt}/docs",
        ):
            self.assertEqual(self._reason(cmd), "", cmd)

    def test_recursive_grep_over_the_main_checkout_names_the_worktree_command(self):
        """A grep -r aimed at the main checkout is the common block: the refusal names the allowed command inside the worktree, and still denies the read."""
        main = tracked_mkdtemp(prefix="main-")
        reason = self._reason(f"grep -rn needle {main}/docs")
        self.assertTrue(reason, "the read outside the worktree stays denied")
        self.assertIn(f"`grep -n needle {self.wt}/README.md`", reason)

    def test_recursive_grep_outside_the_worktree_is_denied_with_the_way_out(self):
        for cmd in (
            "grep -rn needle /etc",
            "grep -rn needle ../secret",
            "grep -rn needle docs ../secret",
            f"grep -rn needle {self.wt}/../secret",
            "grep -rn needle ~/notes",
            "grep -rn needle $HOME",
            "grep -rn needle -",
            "grep -rn needle",
            "grep -rn x */..",  # a glob expands to a link's target: `link/..` is `/`
            "grep -rn x docs/*",
            "grep -rn x {.,/etc}",  # a brace list expands to `/etc` after the guard looks
        ):
            why = self._reason(cmd)
            self.assertIn("recursive option", why, cmd)
            self.assertIn("name the files", why, cmd)
            self.assertIn("grep tool", why, cmd)

    def test_recursive_grep_after_a_cd_or_through_a_link_is_denied(self):
        for cmd in ("cd docs && egrep -r x .", "grep -R needle docs", "grep --dereference-recursive needle docs"):
            self.assertIn("recursive option", self._reason(cmd), cmd)

    def test_recursive_ls_outside_the_worktree_is_denied(self):
        self.assertIn("recursive option", self._reason("ls -R /etc"))
        self.assertEqual(self._reason("ls -R docs"), "", "ls -R inside the worktree is allowed")

    def test_plain_search_and_listing_stay_allowed(self):
        for cmd in (
            "grep needle docs/a.md",
            "grep -n needle docs/*.md",
            "grep -c x file | head -2",
            "ls docs",
            "ls -la docs | head",
            "cat a.md | grep -i x",
            "git grep -n needle",
        ):
            self.assertEqual(self._reason(cmd), "", cmd)

    def test_a_pattern_that_looks_like_an_option_after_double_dash_is_not_recursive(self):
        self.assertEqual(self._reason("grep -- -r docs/a.md"), "")

    def test_a_quoted_pipe_in_a_recursive_grep_is_one_segment(self):
        """Project-x review-fixes: `grep -rn "a\\|b"` over absolute worktree paths was split at the `|` inside the quotes and refused."""
        wt = self.wt
        for cmd in (
            f'grep -rn "worker\\|tests" {wt}/project-x',
            f"grep -rn 'worker\\|tests' {wt}/project-x",
            f"grep -rn 'worker|tests' {wt}/project-x",
            f'grep -rn "worker|tests" {wt}/project-x',
        ):
            self.assertEqual(vibe_git.segments_of(cmd), [cmd], cmd)
            self.assertEqual(self._reason(cmd), "", cmd)

    def test_a_pipe_outside_quotes_still_splits(self):
        self.assertEqual(vibe_git.segments_of('grep -rn "a|b" x | head -3'), ['grep -rn "a|b" x', "head -3"])
        self.assertEqual(vibe_git.segments_of("cat a.md | grep -i x"), ["cat a.md", "grep -i x"])

    def test_a_double_pipe_outside_quotes_splits_and_inside_quotes_does_not(self):
        self.assertEqual(vibe_git.segments_of("git status || git push x"), ["git status", "git push x"])
        self.assertNotEqual(self._reason("git status || git push x"), "")
        for cmd in ('grep -rn "a||b" x', "grep -rn 'a||b' x"):
            self.assertEqual(vibe_git.segments_of(cmd), [cmd], cmd)
            self.assertEqual(self._reason(cmd), "", cmd)

    def test_a_pipe_after_an_escaped_quote_still_splits(self):
        """An escaped quote is a literal, not a quote: the pipe after it is outside quotes and splits the command."""
        self.assertEqual(vibe_git.segments_of(r"echo \" | git push x \""), [r"echo \"", r"git push x \""])
        self.assertEqual(vibe_git.segments_of(r"echo a | git push x \'"), ["echo a", r"git push x \'"])
        for cmd in (r"echo \" | git push x \"", r"echo a | git push x \'"):
            self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_a_pipe_after_an_ansi_c_escaped_quote_still_splits(self):
        """`$'\\''` is one ANSI-C run holding a quote: the pipe after it is outside quotes, so `git push` is its own segment and is refused."""
        cmd = r"echo $'\'' | git push x $'\''"
        self.assertEqual(vibe_git.segments_of(cmd), [r"echo $'\''", r"git push x $'\''"])
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_a_pipe_inside_an_ansi_c_run_is_not_a_split(self):
        self.assertEqual(vibe_git.segments_of(r"grep -rn $'a|\'b' x"), [r"grep -rn $'a|\'b' x"])

    def test_a_pipe_inside_a_command_substitution_in_double_quotes_splits(self):
        """`$(...)` and backticks in double quotes run a command: the pipe in them is a pipe, so `git push` is its own segment and is refused."""
        for cmd in ('echo "$(echo x | git push origin main)"', 'echo "`echo x | git push origin main`"'):
            segments = vibe_git.segments_of(cmd)
            self.assertIn("git push origin main", segments, cmd)
            self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_a_pipe_inside_double_quotes_without_a_substitution_is_not_a_split(self):
        self.assertEqual(vibe_git.segments_of('grep -rn "a|b $HOME" x'), ['grep -rn "a|b $HOME" x'])

    def test_a_pipe_in_a_substitution_nested_in_quotes_splits_and_the_quote_resumes(self):
        cmd = 'echo "$(echo "a" | git push origin main)" | head -1'
        segments = vibe_git.segments_of(cmd)
        self.assertIn("git push origin main", segments, cmd)
        self.assertIn("head -1", segments, cmd)
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_a_comment_with_an_apostrophe_does_not_hide_a_later_pipe(self):
        """An unquoted `#` opens a comment to the newline: its apostrophe is not a quote, so the pipe on the next line still splits and `git push` is refused."""
        cmd = "echo # it's\necho a | git push x"
        self.assertIn("git push x", vibe_git.segments_of(cmd))
        self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_a_hash_inside_a_word_or_quotes_is_not_a_comment(self):
        self.assertEqual(vibe_git.segments_of("echo a#b | git push x"), ["echo a#b", "git push x"])
        self.assertEqual(vibe_git.segments_of("echo '#' | git push x"), ["echo '#'", "git push x"])

    def test_a_cd_into_a_worktree_dir_then_a_recursive_grep_of_its_dirs_is_allowed(self):
        """Project-x review-fixes: `cd <worktree>/project-x && grep -rn PATTERN worker/ tests/` was refused for any cd; the operands resolve against the cd target."""
        os.makedirs(os.path.join(self.wt, "project-x", "worker"))
        os.makedirs(os.path.join(self.wt, "project-x", "tests"))
        for cmd in (
            f"cd {self.wt}/project-x && grep -rn needle worker/ tests/",
            "cd project-x && grep -rn needle worker tests",
            "cd project-x && grep -rn needle ..",
            "cd project-x && grep -rn needle worker",
        ):
            self.assertEqual(self._reason(cmd), "", cmd)

    def test_a_cd_then_a_recursive_grep_with_quoted_metacharacters_or_an_fd_dup_is_allowed(self):
        """A metacharacter inside quotes is a literal, and `2>&1` is an fd dup, not a background job: neither stops the cd from reaching the grep."""
        os.makedirs(os.path.join(self.wt, "project-x", "worker"))
        for cmd in (
            "cd project-x && grep -rn needle worker 2>&1",
            'cd project-x && grep -rn "a\\|b" worker',
            'cd project-x && grep -rn "foo(" worker',
            "cd project-x && grep -rn needle worker 2>/dev/null",
        ):
            self.assertEqual(self._reason(cmd), "", cmd)
        self.assertEqual(self._reason("cd project-x && grep -rn needle worker 2>&1 | head -3"), "", "the grep before the pipe keeps the cd directory")

    def test_a_cd_then_a_recursive_grep_that_leaves_the_worktree_or_the_cd_is_denied(self):
        os.makedirs(os.path.join(self.wt, "project-x", "worker"))
        for cmd in (  # a cd out is refused by the cd rule (CdTest), so this pins only that the call is denied
            "cd project-x && grep -rn needle ../../secret",
            "cd project-x && grep -rn needle /etc",
            "cd /etc && grep -rn needle .",
            "cd nope && grep -rn needle .",
            "cd project-x || grep -rn needle worker",
            "cd project-x && grep -R needle worker",
            "(cd project-x; grep -rn needle ..)",
            "cd project-x && grep -rn needle $HOME",
        ):
            self.assertNotEqual(self._reason(cmd), "", cmd)

    def test_a_recursive_grep_before_a_cd_is_not_moved_by_it(self):
        os.makedirs(os.path.join(self.wt, "docs"))
        self.assertEqual(self._reason("grep -rn needle docs ; ls"), "")
        self.assertIn("worktree", self._reason("grep -rn needle docs ; cd /etc"))


class CdTest(unittest.TestCase):
    """A cd moves the shell: it may go to a directory inside the job worktree, never out of it (`..`, an absolute path, a link out)."""

    def setUp(self):
        self.wt, self.scratch = _job()
        self.outside = tracked_mkdtemp(prefix="outside-")
        os.makedirs(os.path.join(self.wt, "project-x", "worker"))

    def _reason(self, command):
        return vg.check({"tool_name": "file_system.bash", "tool_input": {"command": command}}, self.wt, self.scratch)

    def test_cd_inside_the_worktree_is_allowed(self):
        for cmd in (
            f"cd {self.wt}",
            f"cd {self.wt}/project-x && ls",
            "cd project-x && ls worker",
            "cd project-x/worker && ls",
            "cd project-x/.. && ls",
            "cd project-x; cat ../project-x/worker/a.md",
            "cd project-x 2>/dev/null && ls",
        ):
            self.assertEqual(self._reason(cmd), "", cmd)

    def test_cd_to_the_main_checkout_names_the_worktree_command(self):
        """A cd out to the main checkout is refused with one concrete command inside the worktree."""
        main = tracked_mkdtemp(prefix="main-")
        self.assertIn(f"`ls {self.wt}`", self._reason(f"cd {main} && ls"))

    def test_cd_outside_the_worktree_is_denied(self):
        for cmd in (
            "cd /etc && ls",
            "cd /etc",
            "cd .. && ls",
            "cd project-x/../.. && ls",
            f"cd {self.outside} && ls",
            "cd ~ && ls",
            "cd $HOME && ls",
            "cd && ls",
            "cd - && ls",
            "cd */.. && ls",
            "cd project-x && cd .. && cd .. && ls",
            "(cd /etc; ls)",
        ):
            why = self._reason(cmd)
            self.assertIn("worktree", why, cmd)

    def test_refused_cd_to_a_folder_outside_names_the_worktree_to_work_in(self):
        for command in (f"cd {self.outside} && ls", f"cd {self.scratch} && cd {self.outside}"):
            why = self._reason(command)
            self.assertIn("leaves the job worktree", why, command)
            self.assertIn("Work inside the worktree", why, command)

    def test_cd_through_a_link_out_is_denied(self):
        os.symlink(self.outside, os.path.join(self.wt, "link"))
        self.assertIn("leaves the job worktree", self._reason("cd link && ls"), "cd link && ls")
        self.assertIn("leaves the job worktree", self._reason("cd link/../link && ls"), "cd link/../link && ls")

    def test_cd_after_a_pipe_or_needs_an_absolute_path_under_the_worktree(self):
        for cmd in ("cd project-x || ls", "cd project-x | cat", "cd nope || ls"):
            self.assertIn("worktree", self._reason(cmd), cmd)
        self.assertEqual(self._reason(f"cd {self.wt}/project-x || ls"), "", "absolute target inside the worktree stays allowed")
        self.assertIn("worktree", self._reason(f"cd {self.outside} || ls"))

    def test_pushd_and_popd_are_denied(self):
        self.assertIn("worktree", self._reason("pushd project-x && ls"))
        self.assertIn("worktree", self._reason("popd"))

    def test_a_cd_word_inside_a_pattern_is_not_a_cd(self):
        self.assertEqual(self._reason('grep -n "cd /etc" docs.md'), "")
        self.assertEqual(self._reason("echo cd /etc"), "")

    def test_cd_and_recursive_grep_inside_the_worktree_still_allowed(self):
        self.assertEqual(self._reason("cd project-x && grep -rn needle worker/"), "")


class PipelineHomeReadTest(unittest.TestCase):
    """A read-only session reads the pipeline home (practices and tools, the --add-dir folders) with a recursive grep; writes there stay denied."""

    def setUp(self):
        self.wt, self.scratch = _job()

    def _reason(self, command):
        return vg.check({"tool_name": "file_system.bash", "tool_input": {"command": command}}, self.wt, self.scratch)

    def test_recursive_grep_of_the_practices_and_tools_folders_is_allowed(self):
        for cmd in (
            f"grep -rn needle {PRACTICES_DIR}",
            f"grep -rn needle {PRACTICES_DIR}/guidelines",
            f"grep -rn needle {TOOLS_DIR}/pipeline",
            f"grep -rn needle {TOOLS_DIR}/pipeline {PRACTICES_DIR} | head -3",
        ):
            self.assertEqual(self._reason(cmd), "", cmd)

    def test_recursive_grep_of_the_pipeline_home_that_leaves_it_is_denied(self):
        outside = tracked_mkdtemp(prefix="outside-")
        with open(os.path.join(outside, "notes.md"), "w", encoding="utf-8") as f:
            f.write("needle\n")
        for cmd in (
            f"grep -R needle {PRACTICES_DIR}",
            f"grep -rn needle {PRACTICES_DIR}/../../secret",
            f"grep -rn needle {TOOLS_DIR} /etc",
            f"grep -rn needle {TOOLS_DIR} ~/notes",
            f"grep -rn needle {TOOLS_DIR}/pipeline/*.py {outside}/*.md",
        ):
            self.assertIn("recursive option", self._reason(cmd), cmd)

    def test_recursive_grep_with_a_brace_list_is_denied(self):
        # the segment split cuts a brace list at its commas: the escaping piece must still be refused
        for cmd in (
            f"grep -rh needle {TOOLS_DIR}/pipeline/{{vibe_confine,nope}}.py",
            "grep -rh needle docs/{..,x}/../../../../etc",
            "ls -R docs/{..,x}/../../../../etc",
        ):
            self.assertIn("recursive option", self._reason(cmd), cmd)

    def test_glob_under_a_root_whose_path_holds_glob_characters_is_inside(self):
        # the root's own `[1]` is a literal name, not a character class: the glob must still match its files
        root = tracked_mkdtemp(prefix="glob[1]-")
        with open(os.path.join(root, "a.md"), "w", encoding="utf-8") as f:
            f.write("needle\n")
        self.assertTrue(vc._operand_inside("*.md", (root,), root))

    def test_recursive_grep_with_no_operand_still_reads_the_cwd_only(self):
        self.assertIn("recursive option", self._reason("grep -rn needle"))

    def test_writes_into_the_pipeline_home_stay_denied(self):
        for cmd in (
            f"echo x > {PRACTICES_DIR}/new.md",
            f"echo x >> {TOOLS_DIR}/pipeline/x.py",
        ):
            self.assertNotEqual(self._reason(cmd), "", cmd)
        for tool, path in (
            ("file_system.write_file", os.path.join(PRACTICES_DIR, "new.md")),
            ("file_system.edit", os.path.join(TOOLS_DIR, "pipeline", "vibe_guard.py")),
        ):
            data = {"tool_name": tool, "tool_input": {"path": path}}
            self.assertNotEqual(vg.check(data, self.wt, self.scratch), "", tool)

    def test_recursive_grep_of_a_glob_inside_the_read_roots_is_allowed(self):
        with open(os.path.join(self.wt, "task-1.md"), "w", encoding="utf-8") as f:
            f.write("needle\n")
        self.assertEqual(self._reason("grep -rh needle task-*.md"), "")
        self.assertEqual(self._reason(f"grep -rn needle {TOOLS_DIR}/pipeline/*.py | head"), "")
        self.assertEqual(self._reason(f"grep -rn needle {PRACTICES_DIR}/*"), "")

    def test_recursive_grep_of_a_glob_that_leaves_the_read_roots_is_denied(self):
        outside = tracked_mkdtemp(prefix="outside-")
        with open(os.path.join(outside, "task-2.md"), "w", encoding="utf-8") as f:
            f.write("needle\n")
        for cmd in (
            f"grep -rh needle {outside}/task-*.md",
            f"grep -rh needle {self.wt}/*.md {outside}/*.md",
            f"grep -rh needle {self.wt}/no-such-*.md",
            f"grep -Rh needle {self.wt}/*.md",
            f"ls -R {self.wt}/*",
        ):
            self.assertIn("recursive option", self._reason(cmd), cmd)

    def test_a_glob_matching_a_link_out_of_the_read_roots_is_denied(self):
        outside = tracked_mkdtemp(prefix="outside-")
        with open(os.path.join(outside, "secret.md"), "w", encoding="utf-8") as f:
            f.write("needle\n")
        os.symlink(outside, os.path.join(self.wt, "link-out"))
        self.assertIn("recursive option", self._reason(f"grep -rh needle {self.wt}/link-*/*.md"))

    def test_a_glob_with_one_match_inside_and_one_link_out_is_denied(self):
        outside = tracked_mkdtemp(prefix="outside-")
        with open(os.path.join(outside, "secret.md"), "w", encoding="utf-8") as f:
            f.write("needle\n")
        os.makedirs(os.path.join(self.wt, "x-in"))
        with open(os.path.join(self.wt, "x-in", "a.md"), "w", encoding="utf-8") as f:
            f.write("needle\n")
        os.symlink(outside, os.path.join(self.wt, "x-out"))
        self.assertFalse(vc._operand_inside("x-*/*.md", (self.wt,), self.wt))
        self.assertIn("recursive option", self._reason(f"grep -rh needle {self.wt}/x-*/*.md"))

    def _pre_tool(self, command, state):
        """-> the stdout of hook_main in pre-tool mode for one bash COMMAND, as Vibe sends it on stdin."""
        payload = {
            "hook_event_name": "pre_tool",
            "tool_name": "file_system.bash",
            "tool_call_id": "c1",
            "tool_input": {"command": command},
        }
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), contextlib.redirect_stdout(out):
            self.assertEqual(vg.hook_main(["pre-tool", self.wt, self.scratch, state]), 0)
        return out.getvalue()

    def test_pre_tool_hook_allows_the_glob_form_and_denies_the_leaving_one(self):
        state = tracked_mkdtemp(prefix="state-")
        outside = tracked_mkdtemp(prefix="outside-")
        with open(os.path.join(outside, "task-2.md"), "w", encoding="utf-8") as f:
            f.write("needle\n")
        self.assertIn('"decision": "deny"', self._pre_tool(f"grep -rh needle {outside}/task-*.md", state))

    def test_pre_tool_hook_allows_ls_then_grep_of_the_tools_glob_into_head(self):
        state = tracked_mkdtemp(prefix="state-")
        cmd = f"ls {TOOLS_DIR} {TOOLS_DIR}/pipeline 2>/dev/null; grep -rn needle {TOOLS_DIR}/pipeline/*.py | head"
        self.assertNotIn('"decision": "deny"', self._pre_tool(cmd, state))

    def test_pre_tool_hook_denies_a_sibling_stage_glob_outside_the_read_roots(self):
        state = tracked_mkdtemp(prefix="state-")
        root = tracked_mkdtemp(prefix="work-")
        stage = os.path.join(root, "vibe-plan-reads")
        os.makedirs(stage)
        with open(os.path.join(stage, "task-1.md"), "w", encoding="utf-8") as f:
            f.write("needle\n")
        out = self._pre_tool(f"grep -rh needle {stage}/task-*.md", state)
        self.assertIn('"decision": "deny"', out)
        self.assertIn("recursive option", out)

    def test_pre_tool_hook_denies_a_brace_list_recursive_grep(self):
        state = tracked_mkdtemp(prefix="state-")
        out = self._pre_tool(f"grep -rh needle {TOOLS_DIR}/pipeline/{{vibe_confine,nope}}.py", state)
        self.assertIn('"decision": "deny"', out)
        self.assertIn("recursive option", out)


class HookModesTest(unittest.TestCase):
    """The hook entry as Vibe runs it: JSON on stdin (the payloads of Vibe's reference), decision JSON on stdout."""

    def setUp(self):
        self.wt, self.scratch = _job()
        self.state = tracked_mkdtemp(prefix="state-")

    def _run(self, mode, payload=None, *extra):
        import contextlib
        import io
        import json

        out = io.StringIO()
        stdin = io.StringIO(json.dumps(payload) if payload is not None else "")
        with mock.patch("sys.stdin", stdin), contextlib.redirect_stdout(out):
            rc = vg.hook_main([mode, self.wt, self.scratch, self.state, *extra])
        self.assertEqual(rc, 0)
        return out.getvalue().strip()

    def _pre_tool(self, command):
        return self._run("pre-tool", {"hook_event_name": "pre_tool", "tool_name": "file_system.bash", "tool_call_id": "c1", "tool_input": {"command": command}})

    def test_refused_call_is_logged_with_its_whole_command(self):
        from pipeline import vibe_log

        command = "git push origin " + "b" * 400
        self.assertIn('"decision": "deny"', self._pre_tool(command))
        with open(os.path.join(self.state, vibe_log.BLOCKED_LOG), encoding="utf-8") as f:
            row = json.loads(f.readline())
        self.assertEqual(row["command"], command)

    def test_pre_tool_allows_an_ordinary_command_and_denies_a_push(self):
        self.assertEqual(self._pre_tool("ls"), "")
        self.assertIn('"decision": "deny"', self._pre_tool("git push origin HEAD"))

    def test_every_refused_call_counts_toward_the_stop(self):
        mark = "vibe blocked"
        for command in ("git push origin b0", "git commit -m x"):  # two rules: a repeat of one rule stops earlier (VIBE_SAME_REFUSAL_STOP)
            self.assertIn('"decision": "deny"', self._pre_tool(command))
            self.assertEqual(self._run("pre-llm", None, "3", mark), "", "below the limit")
        self.assertIn('"decision": "deny"', self._pre_tool("grep -rn x /etc"))
        stop = self._run("pre-llm", None, "3", mark)
        self.assertIn(mark, stop)
        self.assertIn("git push origin b0", stop)

    def test_a_repeated_refusal_says_the_allowed_form_once_in_one_line(self):
        first = json.loads(self._pre_tool("grep -rn x /etc"))["reason"]
        second = json.loads(self._pre_tool("grep -rn x /etc"))["reason"]
        self.assertIn("Example:", first, "the first refusal keeps the full text")
        self.assertNotIn("\n", second)
        self.assertNotIn("Example:", second, "the repeat does not repeat the example")
        self.assertIn("recursive option", second)
        self.assertEqual(second.count("Allowed:"), 1)
        self.assertNotIn("Allowed:", first.split("Allowed:", 1)[1], "the full text states the allowed form once")
        other = json.loads(self._pre_tool("git push origin HEAD"))["reason"]
        self.assertNotIn("recursive option", other, "a different refusal keeps its own text")

    def _assert_short_repeat(self, payload):
        first = json.loads(self._run("pre-tool", payload))["reason"]
        second = json.loads(self._run("pre-tool", payload))["reason"]
        self.assertIn(vibe_deny.RETRY_MARK, first, "the first refusal keeps the example")
        self.assertEqual(second, first.partition(vibe_deny.RETRY_MARK)[0].rstrip(), "the repeat is the text before the retry mark")
        self.assertLess(len(second), len(first))
        self.assertNotIn("Example:", second)

    def test_unwrapped_test_run_repeat_is_short(self):
        self._assert_short_repeat(
            {"hook_event_name": "pre_tool", "tool_name": "file_system.bash", "tool_call_id": "c3", "tool_input": {"command": "pytest tests"}}
        )

    def test_write_without_path_key_repeat_is_short(self):
        self._assert_short_repeat({"hook_event_name": "pre_tool", "tool_name": "file_system.write_file", "tool_call_id": "c4", "tool_input": {"content": "x"}})

    def test_bash_without_command_string_repeat_is_short(self):
        self._assert_short_repeat({"hook_event_name": "pre_tool", "tool_name": "file_system.bash", "tool_call_id": "c5", "tool_input": {"command": 3}})

    def test_every_repeatable_deny_text_has_a_one_line_short_form_with_the_allowed_form(self):
        wt, scratch = "/work/wt", "/work/scratch"
        cases = (
            (vibe_deny.recursive_deny("grep"), vibe_deny.RECURSIVE_ALLOWED_FORM),
            (vibe_deny.recursive_deny("ls"), vibe_deny.RECURSIVE_ALLOWED_FORM),
            (vc._brace_read_reason("grep -rh x docs/{../..,x}"), vibe_deny.RECURSIVE_ALLOWED_FORM),
            (vibe_cd.cd_reason(["cd", "/etc"], None, wt), "Work inside the worktree"),
            (vc._redirect_reason("echo x > /etc/x", wt, scratch), "Redirect inside the worktree."),
            (vc._write_reason("/etc/x.md", wt, scratch), "Write inside the worktree."),
        )
        for full, allowed in cases:
            self.assertTrue(full, "the case must produce a deny text")
            short = vc._again_reason(full)
            self.assertNotIn("\n", short)
            self.assertLess(len(short), len(full))
            self.assertIn(allowed, short)
            self.assertNotIn("Example:", short)

    def test_a_dot_space_in_the_refused_path_does_not_change_the_repeat(self):
        write = {"hook_event_name": "pre_tool", "tool_name": "file_system.write_file", "tool_call_id": "c2", "tool_input": {"path": "/etc/a. b.md"}}
        first = json.loads(self._run("pre-tool", write))["reason"]
        second = json.loads(self._run("pre-tool", write))["reason"]
        self.assertIn("/etc/a. b.md", first)
        self.assertIn("/etc/a. b.md", second, "the short form keeps the whole refused path")
        self.assertEqual(second, vc._again_reason(first), "the repeat is the text before the retry mark")
        self.assertNotIn("Example:", second)
        self.assertEqual(vc._again_reason("refused `/x/a. b.md`. Use the worktree."), "refused `/x/a. b.md`. Use the worktree.")

    def test_pre_tool_fails_closed_on_bad_input(self):
        out = self._run("pre-tool", None)
        self.assertIn('"decision": "deny"', out)

    def test_approval_requests_are_logged_with_the_last_command_and_stop_the_run_at_the_limit(self):
        mark = "vibe blocked"
        notice = {"hook_event_name": "notification", "notification_type": "approval_requested", "tool_name": "file_system.bash"}
        for n in range(3):
            self._pre_tool(
                f"find dir{n} -name x"
            )  # a command the guard allows: Vibe itself then asks for an approval; the pre_tool hook runs first and logs the call
            self._run("notify", notice)
            stop = self._run("pre-llm", None, "3", mark)
            if n < 2:
                self.assertEqual(stop, "", f"{n + 1} blocked call(s): below the limit the model is called again")
        self.assertIn('"decision": "deny"', stop)
        self.assertIn(mark, stop)
        self.assertIn("find dir0 -name x", stop, "the answer names the refused commands")

    def test_no_limit_never_stops_the_run(self):
        notice = {"hook_event_name": "notification", "notification_type": "approval_requested", "tool_name": "file_system.bash"}
        for _ in range(5):
            self._run("notify", notice)
        self.assertEqual(self._run("pre-llm", None, "0", "vibe blocked"), "")

    def test_other_notifications_are_not_blocked_calls(self):
        for kind in ("turn_completed", "question_asked", "turn_failed"):
            self._run("notify", {"hook_event_name": "notification", "notification_type": kind})
        self.assertEqual(self._run("pre-llm", None, "1", "vibe blocked"), "")

    def test_notify_and_stop_fail_open(self):
        self.assertEqual(self._run("notify", None), "")
        self.assertEqual(self._run("pre-llm", None, "not-a-number", "m"), "")


class RewriteRecursiveGrepTest(unittest.TestCase):
    """`grep -rn PATTERN FILE` reads the same as `grep -n PATTERN FILE`, but Vibe asks an approval for the recursive flag and a headless run refuses it: the hook drops the flag instead
    of refusing. A directory is not rewritten: a recursion over it is checked by RecursiveSearchTest instead."""

    def setUp(self):
        from pipeline import vibe_confine_rules

        self.vc = vibe_confine_rules
        self.wt, _ = _job()
        os.makedirs(os.path.join(self.wt, "docs"))
        for name in ("a.md", "b.md"):
            with open(os.path.join(self.wt, "docs", name), "w", encoding="utf-8") as f:
                f.write("needle\n")

    def _rw(self, cmd):
        return self.vc.rewrite_command(cmd, self.wt)

    def test_a_recursive_flag_on_plain_files_is_dropped(self):
        self.assertEqual(self._rw("grep -rn needle docs/a.md"), "grep -n needle docs/a.md")
        self.assertEqual(self._rw("grep --recursive needle docs/a.md"), "grep needle docs/a.md")
        self.assertEqual(self._rw("grep -R needle docs/a.md docs/b.md"), "grep needle docs/a.md docs/b.md")
        self.assertEqual(self._rw("grep -nr -e needle docs/a.md"), "grep -n -e needle docs/a.md")

    def test_a_flag_with_a_value_keeps_its_value(self):
        self.assertEqual(self._rw("grep -rA3 needle docs/a.md"), "grep -A3 needle docs/a.md")
        self.assertEqual(self._rw("grep -r -m 1 needle docs/a.md"), "grep -m 1 needle docs/a.md")

    def test_a_glob_that_expands_to_files_counts_and_pipes_and_redirects_stay(self):
        self.assertEqual(self._rw("grep -rn needle docs/*.md | head -3"), "grep -n needle docs/*.md | head -3")
        self.assertEqual(self._rw("grep -rn needle docs/a.md 2>/dev/null; ls docs"), "grep -n needle docs/a.md 2>/dev/null; ls docs")

    def test_a_real_recursion_is_not_rewritten(self):
        for cmd in (
            "grep -rn needle docs",
            "grep -rn needle",
            "grep -rn needle .",
            "grep -rn needle docs/missing.md",
            "grep -rn needle docs/a.md docs",
            "grep -rn needle docs/*/x.md",
            "grep -rn needle -",
        ):
            self.assertIsNone(self._rw(cmd), cmd)

    def test_other_commands_are_left_alone(self):
        for cmd in ("grep -n needle docs/a.md", "cat docs/a.md", "ls -R docs", "echo grep -rn needle docs/a.md"):
            self.assertIsNone(self._rw(cmd), cmd)

    def test_only_the_grep_segment_changes(self):
        self.assertEqual(self._rw("ls docs && grep -rn needle docs/a.md && cat docs/b.md"), "ls docs && grep -n needle docs/a.md && cat docs/b.md")

    def test_a_leading_cd_to_the_worktree_is_dropped(self):
        self.assertEqual(self._rw(f"cd {self.wt} && grep -rn needle docs/a.md"), "grep -n needle docs/a.md")
        self.assertEqual(self._rw("cd . ; grep -rn needle docs/a.md"), "grep -n needle docs/a.md")
        self.assertEqual(self._rw(f"cd {self.wt} 2>/dev/null; grep -rn needle docs/a.md"), "grep -n needle docs/a.md")

    def test_a_leading_cd_to_the_worktree_alone_is_not_a_rewrite(self):
        self.assertIsNone(self._rw(f"cd {self.wt} && git push"))
        self.assertIsNone(self._rw(f"cd {self.wt} ; ls docs"))
        self.assertIsNone(self._rw(f"cd {self.wt} 2>/dev/null; echo needle"))

    def test_a_cd_that_is_not_a_leading_cd_to_the_worktree_stays(self):
        other = os.path.dirname(self.wt)
        self.assertEqual(self._rw(f"cd {other} && grep -rn needle docs/a.md"), f"cd {other} && grep -n needle docs/a.md")
        self.assertEqual(self._rw(f"cd {self.wt} || grep -rn needle docs/a.md"), f"cd {self.wt} || grep -n needle docs/a.md")
        self.assertEqual(self._rw("cd docs && grep -rn needle docs/a.md"), "cd docs && grep -n needle docs/a.md")
        self.assertEqual(self._rw("cd && grep -rn needle docs/a.md"), "cd && grep -n needle docs/a.md")

    def test_an_absolute_operand_under_the_worktree_becomes_relative(self):
        a = os.path.join(self.wt, "docs", "a.md")
        self.assertEqual(self._rw(f"grep -n needle {a}"), "grep -n needle docs/a.md")
        self.assertEqual(self._rw(f"grep -rn needle {a}"), "grep -n needle docs/a.md")
        self.assertEqual(self._rw(f"grep -R needle {a} {self.wt}/docs/b.md"), "grep needle docs/a.md docs/b.md")
        self.assertEqual(self._rw(f"grep -n needle {self.wt}/docs/*.md | head -3"), "grep -n needle docs/*.md | head -3")

    def test_a_backslash_in_an_absolute_operand_stays_literal(self):
        path = os.path.join(self.wt, "docs", "a\\b.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write("needle\n")
        # The unbalanced quote makes argv_of fall back to a whitespace split, the only parse that keeps the backslash in the words.
        self.assertEqual(self._rw(f"grep -n needle {path} 'x"), "grep -n needle docs/a\\b.md 'x")

    def test_an_absolute_directory_under_the_worktree_is_still_a_refused_recursion(self):
        self.assertIsNone(self._rw(f"grep -rn needle {self.wt}/docs"))
        self.assertIsNone(self._rw(f"grep -rn needle {self.wt}"))

    def test_outside_absolute_paths_are_never_rewritten(self):
        outside = tracked_mkdtemp(prefix="outside-")
        target = os.path.join(outside, "secret.md")
        with open(target, "w", encoding="utf-8") as f:
            f.write("needle\n")
        os.symlink(target, os.path.join(self.wt, "docs", "link.md"))
        for cmd in (
            "grep -n needle /etc/passwd",
            "grep -rn needle /etc/passwd",
            f"grep -n needle {target}",
            f"grep -rn needle {target}",
            f"grep -n needle {self.wt}/../secret.md",
            f"grep -rn needle {self.wt}/../secret.md",
            f"grep -n needle {self.wt}/docs/link.md",
            f"grep -rn needle {self.wt}/docs/link.md",
            "grep -rn needle ../secret.md",
        ):
            self.assertIsNone(self._rw(cmd), cmd)

    def _hook(self, command):
        import contextlib
        import io
        import json

        state = tracked_mkdtemp(prefix="state-")
        scratch = tracked_mkdtemp(prefix="scratch-")
        payload = {"hook_event_name": "pre_tool", "tool_name": "file_system.bash", "cwd": self.wt, "tool_input": {"command": command, "timeout": 30}}
        out = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), contextlib.redirect_stdout(out):
            self.assertEqual(vg.hook_main(["pre-tool", self.wt, scratch, state]), 0)
        return (json.loads(out.getvalue()) if out.getvalue().strip() else {}), state

    def test_the_hook_allows_with_the_rewritten_command_and_keeps_the_other_input_fields(self):
        answer, state = self._hook("grep -rn needle docs/a.md")
        self.assertEqual(answer["decision"], "allow")
        self.assertEqual(answer["hook_specific_output"]["tool_input"], {"command": "grep -n needle docs/a.md", "timeout": 30})
        self.assertFalse(os.path.exists(os.path.join(state, "vibe-blocked.jsonl")), "a rewritten call is not a refused call")

    def test_the_hook_still_refuses_a_recursion_outside_the_worktree_and_counts_it(self):
        answer, state = self._hook("grep -rn needle /etc")
        self.assertEqual(answer["decision"], "deny")
        self.assertIn("recursive option", answer["reason"])
        self.assertTrue(os.path.exists(os.path.join(state, "vibe-blocked.jsonl")))

    def test_the_rewritten_command_still_goes_through_the_other_rules(self):
        answer, _ = self._hook("grep -rn needle docs/a.md > /etc/out.txt")
        self.assertEqual(answer["decision"], "deny")
        self.assertIn("outside the job worktree", answer["reason"])


class ProjectWorkReadTest(unittest.TestCase):
    """A plan-fix session reads the project work dir (the sibling stages' task files) with a recursive grep; the project source and writes there stay denied."""

    def setUp(self):
        self.wt, self.scratch = _job()
        self.proj = tracked_mkdtemp(prefix="proj-")
        self.work = os.path.join(self.proj, ".work")
        os.makedirs(os.path.join(self.work, "stage-b"))
        os.makedirs(os.path.join(self.proj, "src"))
        with open(os.path.join(self.work, "stage-b", "task-1.md"), "w", encoding="utf-8") as f:
            f.write("needle\n")
        with open(os.path.join(self.proj, "src", "app.py"), "w", encoding="utf-8") as f:
            f.write("needle = 1\n")

    def _reason(self, command, read=None):
        read = self.work if read is None else read
        return vg.check({"tool_name": "file_system.bash", "tool_input": {"command": command}}, self.wt, self.scratch, read=read)

    def test_recursive_grep_of_a_sibling_stage_task_glob_is_allowed_with_the_work_dir_as_read_root(self):
        cmd = f"grep -rh needle {self.work}/stage-b/task-*.md"
        self.assertEqual(self._reason(cmd), "", cmd)
        self.assertNotEqual(self._reason(cmd, read=""), "", "no read root named: the work dir is outside the worktree")

    def test_project_source_and_a_dotdot_escape_out_of_the_work_dir_are_denied(self):
        for cmd in (
            f"grep -rn needle {self.proj}/src",
            f"grep -rn needle {self.work}/../src",
            f"grep -rn needle {self.work}/../src/app.py {self.work}",
        ):
            self.assertIn("recursive option", self._reason(cmd), cmd)

    def test_each_refused_recursive_read_names_the_allowed_form_in_one_line(self):
        for cmd in (
            f"ls {self.proj}/src ; grep -rh needle {self.proj}/src/*.py",
            f"grep -rh needle {self.proj}/other/stage-b/task-*.md",
            f"grep -R needle {self.proj}/src",
            f"ls -R {self.proj}/src",
        ):
            reason = self._reason(cmd)
            self.assertIn("recursive option", reason, cmd)
            self.assertIn("Allowed: name the files with Vibe's grep tool or bash, or a glob", reason, cmd)
            self.assertIn("the pipeline read dirs or the project work dir; no -r elsewhere", reason, cmd)
            self.assertNotIn("\n", reason, cmd)

    def test_a_write_under_the_work_dir_stays_denied(self):
        target = os.path.join(self.work, "stage-b", "task-1.md")
        for data in (
            {"tool_name": "file_system.write_file", "tool_input": {"path": target}},
            {"tool_name": "file_system.edit", "tool_input": {"path": target}},
        ):
            self.assertNotEqual(vg.check(data, self.wt, self.scratch, read=self.work), "", data)
        self.assertNotEqual(self._reason(f"echo x > {target}"), "", "a shell redirect into the work dir")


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

    def test_both_pipeline_dirs_are_claude_paths(self):
        # a new-layout repo holds agent-pipeline/ and may still hold a .claude/ dir: both stay protected
        d = _repo()
        for folder in ("agent-pipeline", ".claude"):
            os.makedirs(os.path.join(d, folder))
            with open(os.path.join(d, folder, "x.md"), "w", encoding="utf-8") as f:
                f.write("x\n")
        paths = ["agent-pipeline/x.md", ".claude/x.md"]
        bad = vg.diff_check(d, "HEAD", paths)
        self.assertTrue(any(b.startswith("claude: agent-pipeline/x.md is under agent-pipeline/") for b in bad), bad)
        self.assertTrue(any(b.startswith("claude: .claude/x.md is under .claude/") for b in bad), bad)
        self.assertEqual(vg.diff_check(d, "HEAD", paths, allow_claude=True), [])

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
        with mock.patch.object(vg, "changed_paths", return_value=["../escape.py"]):
            bad = vg.diff_check(d, "HEAD", ["../escape.py"])
        self.assertTrue(any(b.startswith("dotdot: ../escape.py") for b in bad), bad)


class VibeConfineHelperResultTest(unittest.TestCase):
    def test_grep_word_split_is_unchanged(self):
        self.assertEqual(vibe_confine_rules.grep_parts(["grep", "-rn", "foo", "src"]), (["src"], ["-rn"]))

    def test_absolute_operand_under_the_worktree_becomes_relative_unchanged(self):
        self.assertEqual(vibe_confine_rules._relative_operand("/w/wt/docs/a.md", "/w/wt"), "docs/a.md")

    def test_recursive_grep_over_a_file_is_rewritten_unchanged(self):
        wt = tracked_mkdtemp(prefix="wt-")
        target = os.path.join(wt, "a.md")
        with open(target, "w", encoding="utf-8") as fh:
            fh.write("foo\n")
        self.assertEqual(vc.rewrite_command(f"grep -rn foo {target}", wt), "grep -n foo a.md")


if __name__ == "__main__":
    unittest.main()
