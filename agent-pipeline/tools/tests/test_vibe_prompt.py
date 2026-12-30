"""vibe_prompt.render: role rules, lp lines first, guideline digest, stop rule; no Claude-only tool, no repo context file; a fake vibe runs the lp line."""

import os
import re
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pipeline import provider_vibe, report_preflight, vibe_confine, vibe_deny, vibe_prompt
from pipeline.configuration import MUTATION_LINE, TOOL_ENV_PREFIX, VIBE_CLAUDE_ONLY_TOOLS, VIBE_PATH_RULE
from pipeline.util import split_fence
from repo_layout import pipeline_src

AGENTS_DIR = os.path.join(str(pipeline_src()), "agents")
CLAUDE_WORD = re.compile(r"\b(" + "|".join(VIBE_CLAUDE_ONLY_TOOLS) + r")\b")

FIXTURE_AGENT = """---
name: fixture
tools: Read, Edit, Bash, Task, TodoWrite
---

Code navigation: `lp nav outline FILE` before grep or whole-file reads.
Role rule: never edit docs.
Model set on every Agent call.
Keep this rule. Model set on every Agent call. Keep that rule.
Plain rule line.
"""

# one concrete role rule per real agent file that must reach the prompt (the Claude-only sentence of dev's Bash rules line is dropped)
REAL_RULES = {
    "dev": [
        "Tests: run every test/build/check command as `cs-qrun -- <command>`.",
        "Hard denials: `cs-qrun -- <cmd>` alone in one call (no pipe, no `;`); `git -C <dir>` never `cd`; never a full gate in your own Bash.",
        "A Bash call that hits the agent tool timeout is never a reason to report BLOCKED",
    ],
    "docs-writer": [
        "Root rule: use exactly the given root",
        "Never overwrite an existing doc with Write",
    ],
}

# a dojo-kit style context file: its marker must never reach the prompt or the session args
DOJO_MARKER = "DOJO-KIT-CONTEXT-MARKER"


def _tmpdir(case):
    t = tempfile.TemporaryDirectory()
    case.addCleanup(t.cleanup)
    return t.name


def _real_agent(name):
    with open(os.path.join(AGENTS_DIR, name + ".md"), encoding="utf-8") as fh:
        return fh.read()


class ReadablePathsTest(unittest.TestCase):
    def test_installed_folders_are_named_by_the_folder_the_guard_lets_the_run_read(self):
        text = "See `/root/.claude/practices/code-nav.md` and ~/.claude/tools/lp. List `/root/.claude/EXTRA-TOOLS.md`."
        practices, tools = vibe_confine.PIPELINE_READ_DIRS
        self.assertEqual(vibe_prompt.readable_paths(text), f"See `{practices}/code-nav.md` and {tools}/lp. List `EXTRA-TOOLS.md (not readable in this run)`.")

    def test_no_agent_prompt_names_the_installed_home(self):
        for agent in ("plan-reviewer", "reviewer", "dev", "architect"):
            prompt, _ = vibe_prompt.render(_real_agent(agent), "Fix the bug.", str(pipeline_src()), [])
            if os.path.dirname(vibe_confine.PIPELINE_READ_DIRS[0]) != "/root/.claude":
                self.assertNotIn("/root/.claude", prompt)


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.repo = _tmpdir(self)
        with open(os.path.join(self.repo, "AGENTS.md"), "w", encoding="utf-8") as fh:
            fh.write(f"# dojo kit\n{DOJO_MARKER}\n")
        self.gdir = _tmpdir(self)
        for name, text in (("base.md", "BASE LINE"), ("python.md", "PY LINE"), ("js.md", "JS LINE")):
            with open(os.path.join(self.gdir, name), "w", encoding="utf-8") as fh:
                fh.write(text + "\n")

    def render(self, agent=FIXTURE_AGENT, paths=("pipeline/a.py",)):
        return vibe_prompt.render(agent, "Fix the bug.", self.repo, list(paths), self.gdir)

    def test_prompt_states_what_the_headless_shell_refuses(self):
        """A live final-docs session spent its turns on recursive greps Vibe refuses in a headless run: the prompt says so first."""
        prompt, _ = self.render()
        self.assertIn(vibe_prompt.tool_notes(), prompt)
        for refused in ("grep -r", "ls -R", "sh -c", "git push"):
            self.assertIn(refused, vibe_prompt.tool_notes())
        self.assertNotIn("cd DIR && ...", vibe_prompt.tool_notes(), "a leading cd is dropped, not refused")
        self.assertNotIn(
            "`cd DIR && cmd` runs as `cmd`",
            vibe_prompt.tool_notes(),
            "the cd is dropped only when the command is rewritten: the old unconditional claim must not return",
        )
        self.assertIn(
            "dropped only when the command is rewritten; do not `cd` elsewhere, since a `cd` to another directory is kept",
            vibe_prompt.tool_notes(),
        )
        self.assertNotIn(
            "in a command with a `cd`",
            vibe_prompt.tool_notes(),
            "the guard refuses grep -r after a cd only when it cannot follow the cd, not for every command with a cd",
        )
        self.assertIn("reads. Do not retry", vibe_prompt.tool_notes())
        self.assertIn("absolute paths inside the worktree work", vibe_prompt.tool_notes())
        self.assertIn(
            "Allowed forms: name the files",
            vibe_prompt.tool_notes(),
            "the prompt names the allowed forms: named files, or a path inside the worktree",
        )
        self.assertIn("give a path inside the worktree (`grep -rn needle docs`)", vibe_prompt.tool_notes())
        self.assertIn("The shell starts in the job worktree: run each command there with no `cd`.", vibe_prompt.tool_notes())
        self.assertIn(
            "A `cd` out of the worktree is refused, except into a read folder when the rest of the command only reads",
            vibe_prompt.tool_notes(),
        )
        self.assertIn("the job scratch folder above the worktree is not a read folder", vibe_prompt.tool_notes())
        self.assertLess(prompt.index(vibe_prompt.tool_notes()), prompt.index("Assignment:"))
        self.assertIn(
            "Your final answer is your report",
            vibe_prompt.tool_notes(),
            "a live dev wrote its report with `cat >` to .work/, which a job session may not write: the answer is the report",
        )
        self.assertIn(
            "You may write there, with the write_file or edit tool, only the files the assignment's Outputs line names",
            vibe_prompt.tool_notes(),
            "the prompt names the allowed .work/ files (the task's Outputs), not a flat ban",
        )

    def test_prompt_names_the_refused_dollar_command_word(self):
        """The guard refuses a command name holding a `$`; the prompt names that refusal and the way out (a literal name, write_file for a script body)."""
        self.assertIn("A command name holding a `$` (`$cmd f`", vibe_prompt.tool_notes())
        self.assertIn("is refused in bash: write the command name literally", vibe_prompt.tool_notes())
        self.assertIn("put a script body in a file with the write_file tool", vibe_prompt.tool_notes())

    def test_xargs_wording_agrees_with_the_guard(self):
        """The prompt says xargs is refused only for a refused read it runs; the guard allows `echo a | xargs grep -n x`."""
        self.assertIn(
            "`xargs` is refused only when the words it runs are refused: a recursive read outside the worktree and the read roots, "
            "or a `find` with a hidden action word",
            vibe_prompt.tool_notes(),
        )
        self.assertNotIn("`xargs`, brace expansion", vibe_prompt.tool_notes(), "xargs is not a bare refusal any more")
        data = {"tool_name": "file_system.bash", "tool_input": {"command": "echo a | xargs grep -n x"}}
        self.assertEqual(vibe_confine.check(data, self.repo, self.gdir), "")

    def test_role_rules_and_stop_rule_present(self):
        prompt, _ = self.render()
        self.assertIn("Role rule: never edit docs.", prompt)
        self.assertIn("Plain rule line.", prompt)
        self.assertIn("Keep this rule. Keep that rule.", prompt)
        self.assertIn("Stop rule:", prompt)
        self.assertIn("Fix the bug.", prompt)

    def test_stop_rule_says_fix_test_once_commit_report_then_stop(self):
        prompt, _ = self.render()
        self.assertIn("run the Test line once", prompt)
        self.assertIn("wt.py commit", prompt)
        self.assertIn("give the report as your final answer, and stop", prompt)

    def test_path_rule_says_absolute_paths_no_shell_variables_retry_once_with_example(self):
        prompt, _ = self.render()
        self.assertIn(VIBE_PATH_RULE, prompt)
        self.assertIn("absolute paths", prompt)
        self.assertIn("never a shell variable", prompt)
        self.assertIn("retry once with the example path the refusal message gives", prompt)
        self.assertLess(prompt.index(VIBE_PATH_RULE), prompt.index("Stop rule:"))

    def test_lp_lines_come_before_any_grep(self):
        prompt, _ = self.render()
        self.assertIn("lp nav outline FILE", prompt)
        self.assertLess(prompt.index("lp nav outline"), prompt.index("grep"))

    def test_guideline_paths_for_changed_type_only(self):
        prompt, _ = self.render()
        self.assertIn(os.path.join(self.gdir, "base.md"), prompt)
        self.assertIn(os.path.join(self.gdir, "python.md"), prompt)
        self.assertNotIn(os.path.join(self.gdir, "js.md"), prompt)

    def test_real_dev_and_docs_writer_keep_rules_and_lp_lines(self):
        for name, rules in REAL_RULES.items():
            with self.subTest(agent=name):
                prompt, _ = vibe_prompt.render(_real_agent(name), "Fix the bug.", self.repo, ["pipeline/a.py"], self.gdir)
                for rule in rules:
                    self.assertIn(rule, prompt)
                self.assertIn("lp nav", prompt)
                self.assertIn("lp find", prompt)
                self.assertLess(prompt.index("lp nav"), prompt.index("grep"))
                self.assertIn("Stop rule:", prompt)
                self.assertIn(os.path.join(self.gdir, "python.md"), prompt)

    def test_the_refusal_cap_in_the_prompt_is_the_configured_one(self):
        """The prompt states the cap the run really stops at (VIBE_MAX_DENIALS, here overridden by env) and no other refusal count."""
        with mock.patch.dict(os.environ, {TOOL_ENV_PREFIX + "VIBE_MAX_DENIALS": "7"}):
            prompt, _ = self.render()
        self.assertIn("cap of 7 refused calls", prompt)
        self.assertNotIn("Two refused calls", prompt)
        self.assertIn("stops with a BLOCKED answer", prompt)

    def test_the_prompt_asks_for_the_mutation_line_only_when_the_done_line_asks_it(self):
        """A Done line that asks a mutation gets the configured mutation line in the final answer; one that does not, no such line."""
        asked = "Assignment text.\nDone: the fix is in; name the mutation.\n"
        prompt, _ = vibe_prompt.render(FIXTURE_AGENT, asked, self.repo, ["pipeline/a.py"], self.gdir)
        self.assertIn(MUTATION_LINE, prompt)
        self.assertIn("in your final answer", prompt)
        plain = "Assignment text.\nDone: the fix is in.\n"
        prompt, _ = vibe_prompt.render(FIXTURE_AGENT, plain, self.repo, ["pipeline/a.py"], self.gdir)
        self.assertNotIn(MUTATION_LINE, prompt)

    def test_the_mutation_line_is_the_one_the_report_gate_accepts(self):
        """The prompt line and the report preflight read one format: the line filled in passes the gate."""
        filled = MUTATION_LINE.replace("<what was changed, or none>", "changed x")
        self.assertIsNotNone(report_preflight.MUTATION_NAMED.search(filled))

    def test_no_claude_only_tool_named(self):
        prompt, _ = self.render()
        self.assertIsNone(CLAUDE_WORD.search(prompt))
        self.assertNotIn("Model set on every", prompt)
        for name in ("dev", "docs-writer"):
            with self.subTest(agent=name):
                prompt, _ = vibe_prompt.render(_real_agent(name), "Fix the bug.", self.repo, ["pipeline/a.py"], self.gdir)
                self.assertIsNone(CLAUDE_WORD.search(prompt))

    def test_repo_context_file_not_copied_or_referenced(self):
        prompt, args = self.render()
        self.assertNotIn(DOJO_MARKER, prompt)
        self.assertNotIn("AGENTS.md", prompt)
        self.assertEqual(args, ["-p", prompt])
        for arg in args:
            self.assertNotIn("AGENTS.md", arg)
            self.assertNotIn("context", arg)

    def test_fake_vibe_runs_lp_nav_outline_from_prompt(self):
        fakebin = _tmpdir(self)
        lp = os.path.join(fakebin, "lp")
        with open(lp, "w", encoding="utf-8") as fh:
            fh.write(f"#!{sys.executable}\nimport sys\nsys.exit(0 if sys.argv[1:3] == ['nav', 'outline'] else 2)\n")
        os.chmod(lp, os.stat(lp).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        vibe = os.path.join(fakebin, "fake_vibe.py")
        with open(vibe, "w", encoding="utf-8") as fh:
            fh.write(
                "import re, subprocess, sys\n"
                "prompt = sys.argv[sys.argv.index('-p') + 1]\n"
                "cmd = re.search(r'lp nav outline \\S+', prompt).group(0)\n"
                "sys.exit(subprocess.run(cmd.split()).returncode)\n"
            )
        _, args = self.render()
        env = {**os.environ, "PATH": fakebin + os.pathsep + os.environ.get("PATH", "")}
        done = subprocess.run([sys.executable, "-I", vibe, *args], env=env, capture_output=True, text=True, check=False)
        self.assertEqual(done.returncode, 0, done.stderr)


class SessionInputsTest(unittest.TestCase):
    """session_inputs: what the vibe run of a claude session gets (the first live dev session had the raw task text only, no tool list and no .work read access)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        with open(os.path.join(self.tmp.name, "fixture.md"), "w", encoding="utf-8") as f:
            f.write(FIXTURE_AGENT)
        env = mock.patch.dict(os.environ, {"ORCH_AGENTS_DIR": self.tmp.name})
        env.start()
        self.addCleanup(env.stop)

    def test_the_agent_file_rules_the_stop_rule_and_the_task_reach_the_prompt(self):
        args = ["-p", "--agent", "fixture", "--", "TASK TEXT"]
        prompt, _, _ = vibe_prompt.session_inputs(args, self.tmp.name)
        self.assertIn("Role rule: never edit docs.", prompt)
        self.assertIn(vibe_prompt.stop_rule(), prompt)
        self.assertTrue(prompt.rstrip().endswith("TASK TEXT"))

    def test_the_prompt_names_the_worktree_and_the_scratch_folder(self):
        scratch = os.path.join(self.tmp.name, "tmp")
        prompt, _, _ = vibe_prompt.session_inputs(["-p", "--agent", "fixture", "--", "T"], self.tmp.name, scratch=scratch)
        self.assertIn(f"`{self.tmp.name}` (the job worktree)", prompt)
        self.assertIn(f"`{scratch}` (the scratch folder", prompt)
        self.assertIn("`grep -r`) outside the worktree is refused", prompt)
        prompt, _, _ = vibe_prompt.session_inputs(["-p", "--agent", "fixture", "--", "T"], self.tmp.name)
        self.assertNotIn("scratch folder, for temp files", prompt)  # a session with no scratch folder names none

    def test_the_tools_are_the_agent_frontmatter_tools(self):
        _, tools, _ = vibe_prompt.session_inputs(["-p", "--agent", "fixture", "--", "t"], self.tmp.name)
        self.assertEqual(tools, ["Read", "Edit", "Bash", "Task", "TodoWrite"])

    def test_only_the_work_dir_is_a_read_dir(self):
        work = os.path.join(self.tmp.name, ".work")
        args = ["-p", "--agent", "fixture", "--add-dir", self.tmp.name, "--add-dir", work, "--", "t"]
        _, _, read_dirs = vibe_prompt.session_inputs(args, self.tmp.name)
        self.assertEqual(read_dirs, [work])

    def test_the_work_root_of_a_session_is_its_work_dir_from_add_dir(self):
        work = os.path.join(self.tmp.name, ".work")
        args = ["-p", "--agent", "fixture", "--add-dir", self.tmp.name, "--add-dir", work, "--", "t"]
        _, _, read_dirs = vibe_prompt.session_inputs(args, self.tmp.name)
        self.assertEqual(provider_vibe._work_root(read_dirs), work)

    def test_the_work_root_is_empty_when_no_add_dir_is_a_work_dir(self):
        args = ["-p", "--agent", "fixture", "--add-dir", self.tmp.name, "--", "t"]
        _, _, read_dirs = vibe_prompt.session_inputs(args, self.tmp.name)
        self.assertEqual(provider_vibe._work_root(read_dirs), "")

    def test_the_notes_dir_next_to_work_is_a_read_dir_when_it_exists(self):
        work = os.path.join(self.tmp.name, ".work")
        notes = os.path.join(self.tmp.name, ".notes")
        os.mkdir(notes)
        self.addCleanup(os.rmdir, notes)
        args = ["-p", "--agent", "fixture", "--add-dir", work, "--", "t"]
        _, _, read_dirs = vibe_prompt.session_inputs(args, self.tmp.name)
        self.assertEqual(read_dirs, [work, notes])

    def test_an_agent_without_a_file_runs_on_the_task_alone(self):
        prompt, tools, read_dirs = vibe_prompt.session_inputs(["-p", "--agent", "no-such-agent", "--", "TASK ONLY"], self.tmp.name)
        self.assertEqual((prompt, tools, read_dirs), ("TASK ONLY", (), []))


class SplitFenceTest(unittest.TestCase):
    def test_the_fence_lines_and_the_body_after_the_closing_fence(self):
        self.assertEqual(split_fence("---\nname: x\ntools: a, b\n---\nbody\n"), (["name: x", "tools: a, b"], "body\n"))

    def test_no_closed_fence_means_no_frontmatter(self):
        self.assertEqual(split_fence("---\nname: x\n"), ([], "---\nname: x\n"))
        self.assertEqual(split_fence("no fence\n"), ([], "no fence\n"))

    def test_the_body_keeps_its_trailing_newline_and_a_crlf_file_has_no_fence(self):
        self.assertEqual(split_fence("---\nname: x\n---\nbody\n"), (["name: x"], "body\n"))
        self.assertEqual(split_fence("---\r\nname: x\r\n---\r\nbody\r\n"), ([], "---\r\nname: x\r\n---\r\nbody\r\n"))

    def test_the_lenient_rule_takes_an_empty_fence_and_a_closing_fence_at_the_end(self):
        self.assertEqual(split_fence("---\n---\nbody\n"), ([], "body\n"))
        self.assertEqual(split_fence("---\nname: x\n---"), (["name: x"], ""))

    def test_strict_rule_needs_a_fence_line_and_a_newline_after_the_closing_fence(self):
        self.assertEqual(split_fence("---\n---\nbody\n", strict=True), ([], "---\n---\nbody\n"))
        self.assertEqual(split_fence("---\nname: x\n---", strict=True), ([], "---\nname: x\n---"))
        self.assertEqual(split_fence("---\n\n---\nbody\n", strict=True), ([""], "body\n"))
        self.assertEqual(split_fence("---\n---\nx\n---\ny\n", strict=True), (["---", "x"], "y\n"))


class ShellVariableRootRefusalTest(unittest.TestCase):
    """A recursive grep whose root is a shell variable is refused, and the deny text names an absolute-path example."""

    WORKTREE = "/work/job-wt"
    SCRATCH = "/work/job-scratch"

    def test_grep_with_shell_variable_root_is_refused_with_absolute_example(self):
        reason = vibe_confine.check({"tool_name": "file_system.bash", "tool_input": {"command": "grep -rn needle $WT/docs"}}, self.WORKTREE, self.SCRATCH)
        self.assertTrue(reason, "a recursive grep over a shell-variable root must be refused")
        self.assertIn("is refused", reason)
        self.assertIn(f"Example: `grep -n needle {self.WORKTREE}/README.md`", reason)
        self.assertIn(vibe_deny.RETRY_MARK, reason)

    def test_grep_with_literal_worktree_root_is_allowed(self):
        reason = vibe_confine.check(
            {"tool_name": "file_system.bash", "tool_input": {"command": f"grep -rn needle {self.WORKTREE}/docs"}}, self.WORKTREE, self.SCRATCH
        )
        self.assertEqual(reason, "")


if __name__ == "__main__":
    unittest.main()
