"""Ways to hide a command or the result of a run from the command guards: brackets, quotes, a redirected shell, folder options, nesting and size."""

import io
import json
import os
import runpy
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
import cmd_guard
import cmd_guard_rules
import review_guard
from pipeline import command_wrap, guard_deadline, qrun_chain, vibe_behaviour, vibe_confine
from pipeline.configuration import BACKLOG_LOOP_SCRIPT, ENV_REVIEW_DIR, SERVE_SCRIPT, SNIP_PATH
from pipeline.configuration.wrappers import GUARD_MAX_CHARS, GUARD_MAX_LAYERS, GUARD_MAX_PARTS

RUN = "cs-qrun -- pytest"
LOOP = f"tools/{BACKLOG_LOOP_SCRIPT}"
SERVE = f"tools/{SERVE_SCRIPT}"
BRACKETS = (
    "{{ ({}); }}",
    "( {{ {}; }} )",
    "{{ ( {{ ({}); }} ); }}",
    "{{({});}}",
    "test 1 && {{ ({}) }}",
    "if ls; then({}); fi",
    "!({})",
    "ls; {{ ! ({}); }}",
)


class Reviewer(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = os.path.realpath(folder.name)
        self.root, self.main = os.path.join(self.base, "wt"), os.path.join(self.base, "main")
        os.makedirs(self.root)
        os.makedirs(self.main)

    def why(self, command, cwd=""):
        return review_guard.bash_verdict(command, cwd or self.root, self.root)

    def test_nested_brackets_hide_no_command(self):
        out = f"{self.main}/a"
        for command in (
            "git checkout master",
            "git reset --hard x",
            "git update-ref refs/heads/master HEAD",
            f"rm -rf {out}",
            f"cp a {out}",
            f"ln -s a {out}",
            f"install a {out}",
            f"rsync a {out}",
            f"truncate -s 0 {out}",
            f"sed -i s/a/b/ {out}",
        ):
            for form in BRACKETS:
                with self.subTest(form.format(command)):
                    self.assertTrue(self.why(form.format(command)))
        for form in BRACKETS:
            self.assertTrue(self.why(form.format(RUN), self.main), form)
            self.assertEqual(self.why(form.format("rm a.pyc")), "", form)

    def test_a_run_names_no_folder_outside_the_worktree(self):
        for form in (
            f"cs-qrun --cwd {self.main} -- pytest",
            f"cs-qrun --cwd={self.main} -- pytest",
            f"cs-qrun --cwd {self.root} --cw {self.main} -- pytest",
            f"cs-qrun --cwd {self.root} --cwd {self.main} -- pytest",
            f"cs-qrun --cwd {self.main} --cwd {self.root} -- pytest",
            f"cs-qrun --cwd {self.main} pytest",
            "cs-qrun --cwd ../main -- pytest",
            "cs-qrun --cwd $MAIN -- pytest",
            f"cs-qrun -- npm --prefix {self.main} test",
            f"cs-qrun -- npm --prefix={self.main} test",
            f"cs-qrun -- make -C {self.main} test",
            f"cs-qrun -- make -C{self.main} test",
            f"env --unset={ENV_REVIEW_DIR} --chdir={self.root} cs-qrun --cwd {self.main} -- pytest",
            f"nice -n 5 snip run -- cs-qrun --cwd {self.main} -- pytest",
        ):
            with self.subTest(form):
                self.assertIn(self.root, self.why(form))
        for form in (
            f"cs-qrun --cwd {self.root} -- pytest",
            "cs-qrun --cwd . -- pytest",
            "cs-qrun -- npm --prefix sub test",
            "cs-qrun -- make -C build test",
            f"cs-qrun -- git -C {self.main} log",
            "cs-qrun -- grep -C 3 x a.py",
        ):
            with self.subTest(form):
                self.assertEqual(self.why(form), "")

    def test_a_link_out_of_the_worktree_is_outside(self):
        os.symlink(self.main, os.path.join(self.root, "link"))
        self.assertTrue(self.why("cs-qrun --cwd link -- pytest"))

    def test_each_folder_option_of_env_is_read(self):
        undo = "git checkout -- a.py"
        for form in ("-C {}", "-C{}", "--chdir={}", "--chdir {}", "--chd={}", "-iC {}", "-iC{}", "-u A -C {}", "--uns A -C {}"):
            with self.subTest(form):
                self.assertTrue(self.why(f"env {form.format(self.main)} {undo}"))
                self.assertEqual(self.why(f"env {form.format(self.root)} {undo}", self.main), "")

    def test_a_proof_in_python_text_is_told_to_use_a_script_file(self):
        why = self.why('python3 -I -c \'import subprocess; subprocess.run(["git", "add", "-A"], cwd="/tmp/x")\'')
        self.assertIn("script file", why)
        self.assertNotIn("script file", self.why("git add -A"))

    def test_deep_nesting_is_refused(self):
        for word in ("eval", "cs-qrun --", "snip", "xargs", "uv run"):
            for count in (GUARD_MAX_LAYERS + 1, 400, 3000):
                with self.subTest(word, count=count):
                    self.assertIn("nested", self.why(f"{word} " * count + "ls"))


class RunResult(unittest.TestCase):
    """Nothing may hide that a run was red."""

    def refused(self, *forms):
        for form in forms:
            with self.subTest(form):
                self.assertEqual(cmd_guard.verdict_rule(form.format(run=RUN))[0], "qrun")

    def passes(self, *forms):
        for form in forms:
            with self.subTest(form):
                self.assertEqual(cmd_guard.verdict(form.format(run=RUN)), "")

    def test_a_shell_whose_output_or_end_was_changed_before(self):
        self.refused(
            "exec >/dev/null; {run}; ls",
            "exec >/dev/null; {run}",
            "exec 1>&-; {run}; ls",
            "ls; exec 2>x >y\n{run}",
            "command exec >/dev/null; {run}",
            "{{ exec >/dev/null; }}; {run}",
            "if ls; then exec >/dev/null; fi; {run}",
            "\\exec >/dev/null; {run}",
            "trap 'exit 0' EXIT; {run}",
            "builtin trap 'exit 0' EXIT; {run}",
            "'trap' 'exit 0' EXIT; {run}",
            "eval 'exec >/dev/null'; {run}; ls",
            ". ./x.sh; {run}; ls",
            "source x.sh; {run}; ls",
        )
        self.passes("source x.sh; {run}", "source x.sh && {run} && ls", 'grep "exec >x; trap" a; {run}')

    def test_what_follows_a_run_is_a_plain_read(self):
        tails: tuple[str, ...] = (
            "\\true",
            '"true"',
            "'exit' 0",
            "sh -c 'exit 0'",
            "python3 -c 'import sys;sys.exit(0)'",
            "test 1",
            "[ 1 ]",
            "((1))",
            ". ./x.sh",
            "exec ls",
        )
        tails += (
            "eval ls",
            "command exit 0",
            "env true",
            "nice true",
            "(exit 0)",
            "{{ exit 0; }}",
            "snip true",
            "! ls",
            "x=1",
            "[[ 1 ]]",
            "f",
            "rm a",
        )
        self.refused(*(f"{{run}}{op}{tail}" for op in ("; ", "\n") for tail in tails))
        self.refused("{run} && true")
        self.passes("{run}; ls", "{run}\nwc -l a", "{run}; \\ls", "{run}; 'cat' a", f"{{run}}; {SNIP_PATH} run -- ls", "{run} && test -f a")

    def test_a_reader_that_writes_or_starts_a_program_may_not_follow_a_run(self):
        tails: tuple[str, ...] = (
            "git checkout -- a",
            "git add a",
            "git commit -m x",
            "git restore a",
            "git push",
            "git stash list",
            "git -c core.pager=x log",
            "git diff --output=x",
            "git diff --output x",
            "git log --outp=x",
            "git grep -O x",
            "git grep --open-files-in-pager=sh x",
            "git branch",
            "git branch -D x",
            "git branch new",
            "git branch --list -D x",
            "git branch --show-current -m x",
            "git",
            "GIT_PAGER=x git log",
            "env git log",
            "nice git log",
            "/tmp/x/git log",
            "./grep x a",
        )
        tails += (
            "git log $X",
            "git log $(rm a)",
            "git log `rm a`",
            "git diff <(ls)",
            "grep x a > b",
            "grep x < b",
            "git diff --no-index a - <b",
            "grep x a | tee b",
            "rg --pre sh x",
            "rg --hostname-bin=sh x",
            "ruff check --fix a",
            "ruff format a",
            "ruff check -o b a",
            "find . -delete",
            "find . -exec rm a",
            "find . -fprint b",
            "sed -i s/a/b/ a",
            "sed s/a/b/ a",
            "sed -n '1w b' a",
            "sed -n '1e rm a' a",
            "tee b",
            "sort -o b a",
            "cs-backlog add x",
            "cs-plan note x",
            "cs-qrun-x -- a",
        )
        self.refused(*(f"{{run}}{op}{tail}" for op in ("; ", "\n", " && ") for tail in tails))

    def test_a_plain_read_may_follow_a_run(self):
        tails = (
            "git status",
            "git -C d status --short",
            "git --no-pager log --oneline -3",
            "git diff --stat",
            "git show HEAD",
            "git branch --show-current",
            "git rev-parse HEAD",
            "git ls-files d",
            "git grep -n 'a; b' d",
            "grep -rn 'a|b' d",
            "rg x d",
            "sed -n 1,5p a",
            "sed -n '1p;3p' a",
            "echo done",
            "rg -n x d",
            "snip run -- git log",
            f"{SNIP_PATH} grep x a",
            "git diff --stat 2>/dev/null",
        )
        self.passes(*(f"{{run}}{op}{tail}" for op in ("; ", "\n", " && ") for tail in tails))
        self.passes("{run}; git status; {run}; git log -1", "cd d && {run}; grep x a")

    def test_a_stream_join_ends_at_its_digit(self):
        self.refused(
            "{run} >&1.txt; ls",
            "{run} >&1.txt\ngit status",
            "{run} 2>&1.txt; ls",
            "{run} >&1'x'; ls",
            "{run} >&1$X; ls",
            "{run} >/dev/null.txt; ls",
            "{run}; git show HEAD:x >&1.py",
            "{run}; cat x >&1.py",
            "{run}; cat x 2>&1.py",
            "{run}; cat x >/dev/null.py",
            "{run}; cat x >/dev/null/../../tmp/x",
            "{run} && cat x >&1.py",
        )
        self.passes("{run} 2>&1; ls", "{run} 2>&1;ls", "{run} 2>&1\nls", "{run}; cat x 2>&1", "{run}; cat x 2>/dev/null; ls", "({run} 2>&1)")
        for target in ("&1.py", "/dev/null.py"):
            self.assertTrue(cmd_guard.verdict(f"cat {LOOP} >{target}", agent=True))
        self.assertEqual(cmd_guard.verdict(f"cat {LOOP} 2>/dev/null", agent=True), "")

    def test_a_heredoc_hides_no_command(self):
        for mark in ("'<<X'", '"<<X"', "\\<<X", "'a <<X'", "<<<X", "$((1<<X))", "<<X.y", "$(cat <<X)", "# <<X"):
            for word in ("ls", "echo", "grep a"):
                with self.subTest(mark, word=word):
                    self.refused(f"{{run}}; {word} {mark}\nexit 0\nX")
        self.refused(
            "{run} # <<X\nexit 0",
            "{run} # <<X\nexit 0\nX",
            "{run} '<<X'\nexit 0\nX",
            "{run} <<X\na\nX\nexit 0",
            "{run}; cat <<X\na\nX",
            "{run}\ncat <<'X'\na\nX",
            "{run}; cat <<-X\na\n\tX",
            "{run}; cat <<X\nexit 0",
            "ls; {run}\nls\nexit 0\nls",
            "cat > f <<'E'\na\nE\n{run}\nexit 0",
            "cat > f <<'E'\na\nE\n{run} | grep ok",
            "cat > f <<'E'\na\n E\n'\nE\n{run} | grep ok #'",
            "cat > f <<'E'\na\nE \n'\nE\n{run}; exit 0 #'",
            "cat > f <<-E\na\n  E\n'\n\tE\n{run}; exit 0 #'",
        )
        self.passes("{run}; grep '<<X' a", "{run} # <<X", "{run}\nls\ngit status", "cat <<X\n{run}; exit 0\nX")
        self.passes(
            "cat > f <<'E'\nit's; a | b\nexit 0\nE\n{run}",
            "cat > f <<'E'\na\nE\n{run}; git status",
            "cd d && python3 -I - <<'E'\na\nE\n{run} 2>&1 | tail -3",
            "cat > f <<A\na\nA\ncat > g <<-B\nb\n\tB\n{run}",
            "{run} <<X\na\nX",
        )

    def test_only_the_closed_list_follows_a_run(self):
        tails: tuple[str, ...] = (
            "ruff check a",
            "ruff check --config 'fix=true' x",
            "ruff clean",
            "mypy x",
            "mypy --install-types --non-interactive x",
            "mypy --html-report d x",
            "mypy --txt-report d x",
            "mypy --linecount-report d x",
            "mypy --config-file evil.ini x",
            "lp code x",
            "lp bulk x",
            "lp index --reindex",
            "find d -name a.py",
            "stat a",
            "diff a b",
        )
        tails += (
            "git blame a",
            "git branch --list",
            "git branch --list 'x*'",
            "git -c alias.status='!x' status",
            "git -c core.pager=x --paginate log",
            "git -p log",
            "git config -l",
            "/tmp/x/ls d",
            "./ls d",
            "/bin/cat a",
            "PATH=/tmp/x ls",
            "PATH=/tmp/x cat a",
            "env ls d",
            "nice ls d",
            "sudo ls d",
        )
        self.refused(*(f"{{run}}{op}{tail}" for op in ("; ", "\n", " && ") for tail in tails))
        self.passes("{run}; ls", "{run}; ls *.py", "{run} && ls d", "{run}; git branch --show-current")

    def test_another_thing_under_the_name_of_the_run(self):
        self.refused(
            "coproc {run}",
            "coproc {{ {run}; }}",
            "coproc P {{ {run}; }}",
            "coproc ({run})",
            "alias cs-qrun=true; {run}",
            "alias a=b cs-qrun=true\n{run}",
            "alias 'cs-qrun=true'; {run}",
            "builtin alias cs-qrun=true; {run}",
            "cs-qrun() {{ true; }}; {run}",
            "cs-qrun () {{ true; }}; {run}",
            "function cs-qrun {{ true; }}; {run}",
            "function cs-qrun() (true); {run}",
            "{{ cs-qrun() {{ true; }}; }}; {run}",
        )
        self.passes("alias; {run}", "alias ll=ls; {run}", "grep 'alias cs-qrun=' a; {run}")

    def test_a_quoted_run_is_a_run(self):
        for run in ('"cs-qrun" -- a', "'cs-qrun' -- a", "\\cs-qrun -- a", 'snip run -- "cs-qrun" -- a'):
            with self.subTest(run):
                self.assertEqual(cmd_guard.verdict(run), "")
                self.assertEqual(cmd_guard.verdict_rule(f"{run} | grep ok")[0], "qrun")
                self.assertEqual(cmd_guard.verdict_rule(f"{run}; true")[0], "qrun")

    def test_a_group_hides_the_run_behind_its_redirect(self):
        self.refused(
            "({run}; ls)", "{{ {run}; ls; }}", "({run}; ls) > /dev/null", "({run}\nls) > /dev/null", "(ls; {run}; ls) | cat", "{{ ls; {run}; ls; }} > x"
        )
        self.passes("(cd d && {run})")

    def test_a_changed_environment_before_a_run(self):
        for env in (
            "env",
            "env env -C d",
            "env -i",
            "env -",
            "env -u X",
            "env -uX",
            "env --unset=X",
            "env --unset X",
            "env --uns=X",
            "env --ignore-environment",
            "env -C /tmp -i",
            "env -C /tmp -u X",
            "env -C /tmp --unset=X",
            "env -C /tmp -",
            "env -iC /tmp",
            "env -u X --chdir=/tmp",
            "env -C /tmp A=1",
            "env -C /tmp env",
            "A=1",
            "nice env",
        ):
            with self.subTest(env):
                self.assertIn("env prefix", cmd_guard.verdict(f"{env} {RUN}"))
        for env in ("env -C /tmp", "env -C/tmp", "env --chdir=/tmp", "env --chdir /tmp", "env -C /tmp --", "nice -n 5"):
            with self.subTest(env):
                self.assertEqual(cmd_guard.verdict(f"{env} {RUN}"), "")
                self.assertEqual(cmd_guard.verdict_rule(f"{env} {RUN}; true")[0], "qrun")


class NamedFiles(unittest.TestCase):
    """A command passes the rules on the loop and on servectl as a reader only when it is one of ours and writes nothing."""

    def refused(self, *forms):
        for name, agent in ((LOOP, True), (SERVE, False)):
            for form in forms:
                with self.subTest(form.format(name)):
                    self.assertTrue(cmd_guard.verdict(form.format(name), agent=agent))

    def passes(self, *forms):
        for name in (LOOP, SERVE):
            for form in forms:
                with self.subTest(form.format(name)):
                    self.assertEqual(cmd_guard.verdict(form.format(name), agent=True), "")

    def test_an_option_that_loads_or_writes(self):
        self.refused(
            "lizard --ext {}",
            "lizard --extension {}",
            "lizard --extension={}",
            "lizard -E {}",
            "lizard -E{}",
            "lizard -wE {}",
            "lizard {} -o x",
            "lizard {} -ox.html",
            "lizard {} --output_file x",
            "lizard {} --output x",
            "ruff check {0} -o {0}",
            "ruff check {0} -o{0}",
            "ruff check {0} --output-file {0}",
            "ruff check {0} --output-file={0}",
            "scripts/dev.sh fmt --x {}",
        )
        self.passes("lizard -l python -C 15 -w {}", "lizard -C15 {}", "ruff check --fix --select I {}", "ruff format --check --diff {}")

    def test_a_program_at_another_path(self):
        self.refused(
            "/any/path/snip run -- cat {}",
            "./snip cat {}",
            "python3 /tmp/tools/pipeline/affected.py {}",
            "python3 -I tools/pipeline/affected.py {}",
            "cd /tmp && scripts/dev.sh fmt {}",
            "env -C /tmp scripts/dev.sh fmt {}",
            "/tmp/uv run ruff check {}",
            "/tmp/lizard {}",
        )
        self.passes(f"{SNIP_PATH} run -- cat {{}}", "snip cat {}", f"python3 -I {TOOLS}/pipeline/affected.py {{}}", "scripts/dev.sh fmt {}")

    def test_only_harmless_options_of_a_runner(self):
        self.assertEqual(cmd_guard_rules._unwrap_runner(shlex.split("uv run --frozen -q ruff check a")), ["ruff", "check", "a"])
        self.assertEqual(cmd_guard_rules._unwrap_runner(shlex.split("uv run --with x ruff check a"))[0], "--with")
        self.refused("uv run --with x ruff check {}", "uv run --project /tmp ruff check {}", "uv tool run ruff check {}")
        self.passes("uv run --frozen --no-sync ruff check {}")


class PythonText(unittest.TestCase):
    def test_each_way_to_start_a_command(self):
        for code in (
            'import os; os.popen("git push")',
            'import os; c = "git push"; os.system(c)',
            'import subprocess; subprocess.check_output(["git", "push"])',
            'import subprocess; c = ["git", "push"]; subprocess.Popen(c)',
            'import subprocess; subprocess.getoutput("git push")',
            'import os; os.execvp("git", ["git", "push"])',
            'import os; os.execlp("git", "git", "push")',
            'import os; os.spawnlp(os.P_WAIT, "git", "git", "push")',
        ):
            for form in (f"python3 -c {shlex.quote(code)}", f"python3 -Ic {shlex.quote(code)}", f"python3 -c{shlex.quote(code)}"):
                with self.subTest(form):
                    self.assertTrue(review_guard.bash_verdict(form, "/tmp/wt", "/tmp/wt"))
                    self.assertIn("script file", vibe_behaviour.behaviour_reason(form))


class Limits(unittest.TestCase):
    def test_a_long_or_wide_command_is_refused(self):
        wide, long = "ls\n" * (GUARD_MAX_PARTS + 1), "echo " + "a" * GUARD_MAX_CHARS
        nested = "eval " * (GUARD_MAX_LAYERS + 1) + "ls"
        for command, word in ((wide, "parts"), (long, "characters"), (nested, "nested")):
            self.assertIn(word, cmd_guard.verdict(command))
            self.assertIn(word, review_guard.bash_verdict(command, "/tmp", "/tmp"))
            self.assertIn(word, vibe_confine.check({"tool_name": "file_system.bash", "tool_input": {"command": command}}, "/tmp/wt", "/tmp/scratch"))
        self.assertEqual(cmd_guard.verdict("ls\n" * (GUARD_MAX_PARTS - 1)), "")
        self.assertEqual(command_wrap.limit_why("cat <<'E'\n" + "a b\n" * (GUARD_MAX_PARTS + 1) + "E\n"), "")  # a heredoc body is no command

    def test_the_time_grows_with_the_length(self):
        for part in (f"cat {LOOP}", "cs-qrun -- a", "sed -n 3p a", "if ls; then ls; fi", f"python3 {SERVE} list"):
            started = time.process_time()
            cmd_guard.verdict((part + "\n") * (GUARD_MAX_PARTS // 4), agent=True)
            with self.subTest(part):
                self.assertLess(time.process_time() - started, 3)

    def test_a_guard_that_takes_too_long_denies(self):
        for guard in ("cmd_guard", "review_guard"):
            code = f"import sys; sys.path.insert(0, {TOOLS!r}); from pipeline import guard_deadline; guard_deadline.arm({guard!r}, 1)\nwhile True: pass"
            done = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True, timeout=60, check=False)
            self.assertEqual(done.returncode, 2)
            self.assertIn(guard, done.stderr)

    def test_both_guards_set_the_deadline(self):
        payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": "ls"}})
        for guard in (cmd_guard, review_guard):
            with (
                self.subTest(guard.__name__),
                mock.patch.object(guard_deadline, "arm") as arm,
                mock.patch.object(sys, "stdin", io.StringIO(payload)),
                mock.patch.object(sys, "excepthook"),
                mock.patch.dict(os.environ),
                self.assertRaises(SystemExit) as end,
            ):
                os.environ.pop(ENV_REVIEW_DIR, None)
                runpy.run_path(os.path.join(TOOLS, f"{guard.__name__}.py"), run_name="__main__")
            self.assertEqual(end.exception.code, 0)
            arm.assert_called_once()


class Head(unittest.TestCase):
    def test_the_control_words_and_brackets_go(self):
        for text, want in (
            ("{ (git push", "git push"),
            ("( { ( a b", "a b"),
            ("then(a)", "a)"),
            ("function f { a b", "a b"),
            ("f() { a", "a"),
            ("case x in a) b 'c  d'", "b 'c  d'"),
            ("echo {", "echo {"),
        ):
            with self.subTest(text):
                self.assertEqual(qrun_chain.drop_controls(text), want)


if __name__ == "__main__":
    unittest.main()
