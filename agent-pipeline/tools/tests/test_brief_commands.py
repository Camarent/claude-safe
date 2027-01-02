"""The commands and paths a brief gives: each one passes the guard of the role that gets it, and each named file exists. Read from the text the builders
give, not from their source."""

import fnmatch
import os
import re
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cmd_guard
import review_guard
from pipeline import acceptance, audit_fix_plan, briefs, claude, fixer_hook, phases, plan_review, review_rounds
from pipeline import session as session_mod
from pipeline.configuration import (
    BACKLOG_WRAPPER,
    DEV,
    FIXER,
    HOME,
    INSTALLED_NOTE,
    PLAN_FILE,
    QRUN_WRAPPER,
    REVIEWER,
    SYSTEM_FLAG,
    TASKS_FILE,
    scratch_allow,
)

AGENTS = Path(__file__).resolve().parents[2] / "agents"
CODE = re.compile(r"`([^`]+)`")
OWN_SCRIPT = re.compile(r"`python3 -I (\S+)/x\.py`")


class _Stage(unittest.TestCase):
    """A stage `s` with one task whose job worktree is the folder `job`."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.job = os.path.join(self.root, "job")
        self.stage = os.path.join(self.root, ".work", "s")
        self.scratch = os.path.join(self.stage, "tmp")
        for path in (self.job, self.stage):
            os.makedirs(path)
        self.put("pipeline.local.json", '{"testrun": false, "qualityrun": false}')
        self.put(".work/s/TASKS.md", "# s\nGraph: depends\n\n## Tasks\n- task-1 alpha - review: task\n\n## Graph\n")
        self.task("Test: cs-qrun -- runner alpha")
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"})
        env.start()
        self.addCleanup(env.stop)
        info = {"branch": "job/s-task-1", "base": "stage/s", "root": self.job, "repos": {".": self.job}}
        for name, value in (("job_info", info), ("job_diff", "")):
            patch = mock.patch.object(briefs, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)
        self.a = types.SimpleNamespace(dir=self.root, stage="s", orch_events=[])

    def put(self, name, text):
        Path(self.root, name).write_text(text, encoding="utf-8")

    def task(self, test):
        self.put(".work/s/task-1.md", f"# task-1: alpha\nPredicted paths: src/alpha.py\n{test}\nDone: it works\n")

    def brief(self, role):
        return briefs.prompt_for(self.a, {"id": "task-1"}, role, None, "a1")

    def assert_takes(self, command, role=REVIEWER):
        """The guards of ROLE let COMMAND through, run from the project folder."""
        self.assertEqual(cmd_guard.verdict(command, agent=True), "", command)
        if role == REVIEWER:
            self.assertEqual(review_guard.bash_verdict(command, self.root, self.job), "", command)


class ReviewBrief(_Stage):
    def test_it_gives_the_diff_command_that_returns_the_patch(self):
        diff = next(text for text in CODE.findall(self.brief(REVIEWER)) if text.startswith("git diff"))
        self.assertEqual(diff, "git diff -p stage/s...job/s-task-1")
        self.assert_takes(diff)
        with mock.patch.object(briefs, "job_info", return_value=None):
            self.assertIn("`git diff -p <base>`", self.brief(REVIEWER))

    def test_it_gives_the_test_run_its_guard_takes(self):
        run = f"cd {self.job} && {QRUN_WRAPPER} -- runner alpha"
        self.assertIn(f"`{run}`", self.brief(REVIEWER))
        self.assert_takes(run)
        self.assertNotEqual(review_guard.bash_verdict(f"{QRUN_WRAPPER} -- runner alpha", self.root, self.job), "")  # the form without the folder

    def test_a_task_without_one_plain_test_line_gets_no_form(self):
        for test in ("Goal: none", "Test: runner a && runner b"):
            with self.subTest(test):
                self.task(test)
                self.assertNotIn(f"&& {QRUN_WRAPPER} --", self.brief(REVIEWER))

    def test_a_later_round_names_the_patch_form(self):
        change = review_rounds.RepoChange(rel="", root=self.job, old="aaa", new="bbb", diff="+x")
        text = review_rounds.change_note(mock.Mock(changes=[change]))
        command = next(text for text in CODE.findall(text) if text.startswith("git "))
        self.assertEqual(command, f"git -C {self.job} diff -p aaa bbb")
        self.assert_takes(command)


class OwnScript(_Stage):
    def test_the_brief_gives_the_form_the_permission_takes(self):
        fix = audit_fix_plan.fix_step(self.a, "fix-plan-1", [], "Fix this.", "why", [], "")["prompt"]
        docs = phases._docs_step(self.a, {})["prompt"]
        plan = briefs.plan_fix_prompt(self.a, {"id": "task-1"}, "a1", "wrong name.", "r.md")
        for name, text in {"dev": self.brief(DEV), "reviewer": self.brief(REVIEWER), "fix plan": fix, "docs": docs, "plan": plan}.items():
            with self.subTest(name):
                self.assertEqual(OWN_SCRIPT.findall(text), [self.scratch])
                command = f"python3 -I {self.scratch}/x.py"
                self.assertTrue(any(fnmatch.fnmatch(command, allowed) for allowed in scratch_allow(self.scratch)))
                self.assert_takes(command, name)


class DevBrief(_Stage):
    def test_the_read_tool_is_named_beside_the_files(self):
        text = self.brief(DEV)
        self.assertLess(text.index("with the Read tool, several Read calls in one turn"), text.index("Predicted paths: src/alpha.py"))

    def test_the_shared_rules_name_what_is_refused_and_what_is_not(self):
        for role in (DEV, REVIEWER):
            text = briefs.shared_text(self.a, {"id": "task-1"}, role)
            for words in ("add `-p` for the patch", "never `sed -i`", "no `env -C`", f"`{BACKLOG_WRAPPER} --help`", "No shell loop"):
                with self.subTest(role=role, words=words):
                    self.assertIn(words, text)
        self.assertNotEqual(cmd_guard.verdict(f"{BACKLOG_WRAPPER} --help", agent=True), "")


class OtherBriefs(_Stage):
    def session(self, run):
        """-> the prompt that RUN gives its one session."""
        seen = []
        with mock.patch.object(session_mod, "session", side_effect=lambda args, *_a, **_k: seen.append(args[-1])):
            run()
        self.assertEqual(len(seen), 1)
        return seen[0]

    def test_the_acceptance_reviewer_gets_the_patch_form_and_the_rules(self):
        brief = acceptance.manual_review_brief(["the page shows it"], "stage/s", "master")
        command = next(text for text in CODE.findall(brief) if text.startswith("git diff"))
        self.assertEqual(command, "git diff -p master...stage/s")
        self.assert_takes(command)
        prompt = self.session(lambda: acceptance.claude_reviewer(self.root, "s")(brief))
        self.assertIn("One Bash command per call.", prompt)

    def test_the_fixer_gets_its_scratchpad_and_the_rules(self):
        prompt = self.session(lambda: fixer_hook.run_fixer_in(self.root)("s", ["a1"], ["r.md"], ""))
        self.assertIn(f"Scratchpad for temp files and logs: {self.scratch}/", prompt)
        self.assertIn("One Bash command per call.", prompt)

    def test_the_plan_reviewer_gets_the_files_that_exist(self):
        text = plan_review.build_prompt(plan_review.KIND_SINGLE, "s", "r.md", root=self.root)
        self.assertIn(f"Read .work/s/{TASKS_FILE}.\n", text)
        self.assertNotIn(PLAN_FILE, text)
        self.put(f".work/s/{PLAN_FILE}", "# plan\n")
        self.assertIn(f".work/s/{PLAN_FILE}, .work/s/{TASKS_FILE}", plan_review.build_prompt(plan_review.KIND_PHASE, "s", "r.md", root=self.root))


class FixerFile(unittest.TestCase):
    def test_the_test_command_of_its_file_passes_and_keeps_the_other_rules(self):
        text = (AGENTS / f"{FIXER}.md").read_text(encoding="utf-8")
        self.assertIn(f"`{QRUN_WRAPPER} --cwd <worktree> -- <command>`", text)
        self.assertEqual(cmd_guard.verdict(f"{QRUN_WRAPPER} --cwd /w/job -- runner alpha", agent=True), "")
        for command in ("cs-backlog-loop run", "cs-servectl kill"):
            with self.subTest(command):
                self.assertNotEqual(cmd_guard.verdict(f"{QRUN_WRAPPER} --cwd /w/job -- {command}", agent=True), "")


class InstalledPaths(unittest.TestCase):
    """An agent file names installed files without the machine's path; every agent session is told where they are."""

    def sent(self, args):
        """-> the arguments the `claude` process is started with for the session ARGS."""
        with mock.patch.object(claude.subprocess, "Popen", side_effect=OSError("not started")) as popen:
            claude.run_claude(args, ".", 1)
        return popen.call_args.args[0]

    def test_an_agent_session_gets_the_note_once_after_its_own_system_text(self):
        args = claude.claude_args(REVIEWER, None, None, "do it")
        for given, want in ((args, INSTALLED_NOTE), (claude.with_system(args, "RULES"), f"RULES\n\n{INSTALLED_NOTE}")):
            with self.subTest(want[:10]):
                sent = self.sent(given)
                self.assertEqual(sent.count(SYSTEM_FLAG), 1)
                self.assertEqual(sent[sent.index(SYSTEM_FLAG) + 1], want)
                self.assertEqual(sent[-1], "do it")

    def test_a_session_without_an_agent_gets_none(self):
        self.assertNotIn(SYSTEM_FLAG, self.sent(claude.claude_args(None, None, None, f"--agent and {SYSTEM_FLAG} are words of the prompt")))

    def test_each_file_an_agent_file_names_is_where_the_note_says(self):
        self.assertIn(f"`~/.claude/` in your rules is `{HOME}/`", INSTALLED_NOTE)
        named = re.compile(r"(?<![\w./-])((?:~/\.claude/)?(?:agents/)?(?:[\w-]+/rare-rules|practices/[\w/-]+)\.md)")
        count = 0
        for path in sorted(AGENTS.rglob("*.md")):
            for name in named.findall(path.read_text(encoding="utf-8")):
                short = name.removeprefix("~/.claude/")
                folder = AGENTS if "rare-rules" in short and not short.startswith("agents/") else AGENTS.parent
                count += 1
                with self.subTest(file=path.name, name=name):
                    self.assertTrue((folder / short).is_file())
        self.assertGreater(count, 20)


if __name__ == "__main__":
    unittest.main()
