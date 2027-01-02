"""The command guards look behind a wrapper: what a guard refuses on its own stays refused behind nice, env, timeout, snip, cs-qrun, xargs, a shell or python."""

import os
import shlex
import sys
import tempfile
import unittest
import warnings

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cmd_guard
import review_guard
from pipeline import command_wrap, python_calls, vibe_behaviour, vibe_confine

PREFIXES = (
    "nice",
    "nice -n 10",
    "nice --adjustment 10",
    "nice -10",
    "/usr/bin/nice -n 10",
    "env",
    "env -u HOME",
    "env A=1",
    "timeout 5",
    "timeout -k 2 -s TERM 5",
    "nohup",
    "stdbuf -o L",
    "ionice -c 3",
    "setsid",
    "nice -n 5 timeout 9 env B=1",
)
RUNNERS = (
    "cs-qrun --",
    "cs-qrun",
    "/opt/bin/cs-qrun --max-lines 9 --",
    "cs-qrun --max-lines=9 --",
    "python3 -I /opt/tools/qrun.py --",
    "nice -n 10 cs-qrun -- timeout 5",
    "snip run --",
    "snip run",
    "snip",
    "snip -v",
    "snip proxy --",
    "/opt/bin/snip run -- cs-qrun --",
    "uv run",
    "uv run --no-sync --with pytest --",
)

TEXTS = (  # a word or a text that names a refused command
    "for f in tools/wt.py tools/commit.py; do wc -l $f; done",
    "python3 -I -c \"\nfor l in open('a'):\n    if '\\\"b\\\"' in l: print(l); x = 1\nprint('git push')\"",
)

SETUP = "cs-qrun -- bash -c 'eval \"$(scripts/db.sh env)\" && python -m pytest -q'"  # a project starts its test database this way


def wrapped(command):
    """-> COMMAND behind each wrapper this file names."""
    quoted = shlex.quote(command)
    words = shlex.split(command)
    return (
        *(f"{prefix} {command}" for prefix in (*PREFIXES, *RUNNERS)),
        f"env -S {quoted}",
        *(f"{shell} {quoted}" for shell in ("bash -c", "sh -ec", "bash -o pipefail -c", "/bin/bash -lc", "eval", "cs-qrun -- bash -c", "nice -n 3 sh -c")),
        f"python3 -c {shlex.quote(f'import subprocess; subprocess.run({words!r})')}",
        f"python3 -I -c {shlex.quote(f'import os; os.system({command!r})')}",
        f"cs-qrun -- python3 -c {shlex.quote(f'import subprocess as s; c = {words!r}; s.check_call(c)')}",
    )


class ReviewerWrappers(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base = os.path.realpath(folder.name)
        self.root = os.path.join(self.base, "wt")
        os.makedirs(self.root)

    def why(self, command, cwd=""):
        return review_guard.bash_verdict(command, cwd or self.root, self.root)

    def test_a_refused_command_is_refused_behind_each_wrapper(self):
        for command in (
            "git commit -m x",
            "git push",
            "git reset --hard",
            f"rm -rf {self.base}/main",
            f"touch {self.base}/a",
            "python3 -I /opt/tools/wt.py commit",
        ):
            self.assertTrue(self.why(command), command)
            for form in wrapped(command):
                with self.subTest(form):
                    self.assertTrue(self.why(form))

    def test_xargs_and_sudo_behind_a_wrapper(self):
        for command in ("xargs rm", "xargs git push", "sudo ls", "find . -delete", "find . -exec rm {} +"):
            for form in (command, f"cs-qrun -- {command}", f"nice -n 5 {command}", f"snip {command}"):
                with self.subTest(form):
                    self.assertTrue(self.why(form))

    def test_a_group_a_keyword_or_a_redirect_before_the_command_hides_nothing(self):
        forms = (
            "(git push)",
            "{ git push; }",
            "(cs-qrun -- git push)",
            "if true; then nice git push; fi",
            "2>/dev/null git push",
            'A="b c" git push',
            "! git push",
        )
        for form in forms:
            with self.subTest(form):
                self.assertTrue(self.why(form))

    def test_arguments_of_a_shell_text_are_read(self):
        for form in ("bash -c '\"$@\"' _ git push", "sh -c '$0 push' git", "bash -c 'git \"$1\"' _ push"):
            with self.subTest(form):
                self.assertTrue(self.why(form))

    def test_the_folder_of_a_wrapper_counts(self):
        main = os.path.join(self.base, "main")
        os.makedirs(main)
        undo = "git checkout -- a.py"
        self.assertEqual(self.why(undo), "")
        for form in (f"env -C {main} {undo}", f"env --chdir={main} {undo}", f"env -C {main} rm a.py", f"env -C {main} touch a.py"):
            with self.subTest(form):
                self.assertTrue(self.why(form))
        for form in (f"env -C {self.root} {undo}", f"cs-qrun --cwd {self.root} -- {undo}", f"env -C {self.root} cs-qrun -- pytest -q"):
            with self.subTest(form):
                self.assertEqual(self.why(form, self.base), "")

    def test_the_log_of_a_run_is_a_write(self):
        for option in ("--log {}", "--log={}", "--lo {}"):
            self.assertTrue(self.why(f"cs-qrun {option.format(self.base + '/a.py')} -- pytest"), option)
            self.assertEqual(self.why(f"cs-qrun {option.format(self.root + '/run.log')} -- pytest"), "", option)

    def test_test_runs_and_reads_pass_behind_the_wrappers(self):
        for command in (
            "pytest -q tests/test_a.py",
            "scripts/dev.sh test",
            "git diff -p",
            "git log --oneline -3",
            "node --test a.js",
            "rm a.pyc",
            "grep -n push a.py",
        ):
            self.assertEqual(self.why(command), "", command)
            for form in wrapped(command):
                with self.subTest(form):
                    self.assertEqual(self.why(form), "")
        for form in (
            "cs-qrun -- pytest -k 'commit or push'",
            "cs-qrun -- pytest 2>&1 | tail -5",
            "snip gain",
            "snip check -- git push",
            "command -v git",
            *TEXTS,
        ):
            with self.subTest(form):
                self.assertEqual(self.why(form), "")


class RunAlone(unittest.TestCase):
    HEADS = (
        "nice -n 10 cs-qrun -- a",
        "/opt/bin/snip run -- cs-qrun -- a",
        "snip cs-qrun -- a",
        "env -C /tmp cs-qrun -- a",
        "nice -n 3 snip run -- cs-qrun -- a",
    )

    def test_what_hides_the_result_is_refused_for_each_wrapped_run(self):
        for head in self.HEADS:
            self.assertEqual(cmd_guard.verdict(head), "", head)
            self.assertEqual(cmd_guard.verdict(f"{head} | tail -5"), "", head)
            self.assertEqual(cmd_guard.verdict(f"{head}; git status --short"), "", head)
            for tail in (" | grep ok", " || true", "; echo $?", " &", " > out.txt; ls"):
                with self.subTest(head + tail):
                    self.assertTrue(cmd_guard.verdict(head + tail))

    def test_a_run_inside_a_control_structure_is_refused(self):
        forms = (
            "for i in 1 2; do {run}; done",
            "for i in 1 2; do ls; {run}; done",
            "for i in 1 2\ndo\n{run}\ndone",
            "if {run}; then ls; fi",
            "if ls; then {run}; fi",
            "if ls; then ls; else {run}; fi",
            "if ls; then ls; elif {run}; then ls; fi",
            "while {run}; do ls; done",
            "until {run}; do sleep 5; done",
            "case a in a) {run};; esac",
            "! {run}",
            "f() {{ {run}; }}; f",
        )
        for run in ("cs-qrun -- a", "nice -n 10 cs-qrun -- a", "snip run -- cs-qrun -- a"):
            for form in forms:
                with self.subTest(form.format(run=run)):
                    self.assertTrue(cmd_guard.verdict(form.format(run=run)))

    def test_a_group_keeps_its_rule(self):
        for run in ("cs-qrun -- a", "nice -n 10 cs-qrun -- a"):
            self.assertEqual(cmd_guard.verdict(f"(cd d && {run})"), "")
            for form in (f"({run}) | grep x", f"{{ {run}; ls; }}", f"({run}; ls) > out.txt"):
                with self.subTest(form):
                    self.assertTrue(cmd_guard.verdict(form))

    def test_a_loop_word_in_a_text_is_no_loop(self):
        for form in ('grep -n "do cs-qrun -- a" x.md', "git log --grep 'if cs-qrun'", "for f in a b; do wc -l $f; done; cs-qrun -- a"):
            with self.subTest(form):
                self.assertEqual(cmd_guard.verdict(form), "")


class CommandGuardWrappers(unittest.TestCase):
    def test_a_refused_command_is_refused_behind_each_wrapper(self):
        for command in ("sed -n 'w out.txt' a.py", "cs-servectl kill", "python3 -m http.server 8000"):
            self.assertTrue(cmd_guard.verdict(command), command)
            for form in (*wrapped(command), f"xargs {command}"):
                with self.subTest(form):
                    self.assertTrue(cmd_guard.verdict(form))

    def test_a_backlog_call_of_an_agent_is_refused_behind_each_wrapper(self):
        for command in ("cs-backlog close 12", "cs-backlog-loop"):
            self.assertTrue(cmd_guard.verdict(command, agent=True), command)
            for form in (*wrapped(command), f"xargs {command}"):
                with self.subTest(form):
                    self.assertTrue(cmd_guard.verdict(form, agent=True))

    def test_plain_commands_pass_behind_the_wrappers(self):
        for command in ("sed -n 3,9p a.py", "git status --short", "scripts/dev.sh check", "pytest -q"):
            for form in (*wrapped(command), f"env -C /tmp {command}"):
                if command.startswith(("pytest", "scripts")) and ("env -S" in form or "env -u" in form or "=1" in form or form == f"env {command}"):
                    continue  # a test run with an env prefix has its own rule
                with self.subTest(form):
                    self.assertEqual(cmd_guard.verdict(form), "")


class VibeWrappers(unittest.TestCase):
    def test_a_refused_git_call_is_refused_behind_each_wrapper(self):
        for command in ("git push", "git commit -m x"):
            for form in (*wrapped(command), f"xargs {command}"):
                with self.subTest(form):
                    self.assertTrue(vibe_behaviour.behaviour_reason(form))
                    self.assertTrue(vibe_confine.check({"tool_name": "file_system.bash", "tool_input": {"command": form}}, "/tmp/wt", "/tmp/scratch"))

    def test_a_recursive_read_outside_is_refused_behind_a_run(self):
        for form in ("cs-qrun -- grep -rn x /etc", "snip run -- find /etc -name x", "cs-qrun -- bash -c 'grep -rn x /etc'"):
            with self.subTest(form):
                self.assertTrue(vibe_confine.check({"tool_name": "file_system.bash", "tool_input": {"command": form}}, "/tmp/wt", "/tmp/scratch"))

    def test_a_bare_test_run_is_refused_behind_what_is_no_run(self):
        for form in ("nice -n 5 pytest -q", "snip run -- pytest -q", "uv run pytest -q", "bash -o pipefail -c 'pytest -q'"):
            with self.subTest(form):
                self.assertIn("cs-qrun", vibe_behaviour.behaviour_reason(form))

    def test_a_wrapped_test_run_passes(self):
        for form in ("cs-qrun -- pytest -q", "cs-qrun -- bash -c 'pytest -q'", "nice -n 10 cs-qrun -- pytest -q", SETUP):
            with self.subTest(form):
                self.assertEqual(vibe_behaviour.behaviour_reason(form), "")
                self.assertEqual(vibe_confine.check({"tool_name": "file_system.bash", "tool_input": {"command": form}}, "/tmp/wt", "/tmp/scratch"), "")


class Peel(unittest.TestCase):
    def test_what_a_runner_starts(self):
        cases = {
            "cs-qrun --cwd d --log l -- a b": (["a", "b"], "d", "l"),
            "cs-qrun a --log l": (["a", "--log", "l"], "", ""),
            "snip run -- a": (["a"], "", ""),
            "uv run --with x a": (["a"], "", ""),
        }
        for command, want in cases.items():
            self.assertEqual(tuple(command_wrap.started(shlex.split(command)) or ()), want, command)
        for command in ("snip check -- a", "uv sync", "grep cs-qrun a", ""):
            self.assertIsNone(command_wrap.started(shlex.split(command)), command)

    def test_an_odd_escape_in_python_text_prints_no_warning(self):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            python_calls.started_commands(r"print('\$')")
        self.assertEqual(caught, [])

    def test_python_text_that_starts_nothing(self):
        self.assertEqual(command_wrap.run_texts(["python3", "-c", "print('git push')"]), [])
        self.assertEqual(command_wrap.run_texts(["python3", "a.py", "-c", "x"]), [])
        self.assertEqual(command_wrap.run_texts(["bash", "a.sh", "-c", "x"]), [])


if __name__ == "__main__":
    unittest.main()
