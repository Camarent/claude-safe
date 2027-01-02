"""Three guard rules and the action each one stops: starting the backlog loop, running servectl outside its subcommands, a reviewer command that cannot be
read. A command that only names such a file, or only searches for a text with a quote in it, passes."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cmd_guard
import review_guard
from pipeline.configuration import BACKLOG_LOOP_FORWARDER, BACKLOG_LOOP_SCRIPT, BACKLOG_LOOP_WRAPPER, SERVE_SCRIPT, SERVE_WRAPPER

SNIP = '"/usr/local/bin/snip" run -- '
LOOP = f"tools/{BACKLOG_LOOP_SCRIPT}"
OLD_LOOP = f"tools/{BACKLOG_LOOP_FORWARDER}"
SERVE = f"tools/{SERVE_SCRIPT}"
AFFECTED = os.path.join(os.path.dirname(os.path.abspath(cmd_guard.__file__)), "pipeline", "affected.py")


def _runs(script, wrapper, action):
    """-> the forms in which a session can run SCRIPT or its WRAPPER with the word ACTION, plain and disguised."""
    return (
        f"{wrapper} {action}",
        f"/usr/local/bin/{wrapper} {action}",
        f"./bin/{wrapper} {action}",
        f"python3 {script} {action}",
        f"python3 -I {script} {action}",
        f"/usr/bin/python3.12 -I {script} {action}",
        f"{script} {action}",
        f"env A=1 python3 {script} {action}",
        f"A=1 {wrapper} {action}",
        f"timeout 5 {wrapper} {action}",
        f"nohup {wrapper} {action}",
        f"cs-qrun -- {wrapper} {action}",
        f"{SNIP}{wrapper} {action}",
        f"{SNIP}python3 {script} {action}",
        f"snip run -- {wrapper} {action}",
        f"uv run python {script} {action}",
        f"uv run --with x {script} {action}",
        f"bash {script} {action}",
        f"bash -c '{wrapper} {action}'",
        f'bash -c "python3 {script} {action}"',
        f"cat README.md && {wrapper} {action}",
        f"cat README.md; python3 {script} {action}",
        f"ruff check {script} && python3 {script} {action}",
        f"grep -n x {script} | head -3; {wrapper} {action}",
        f"cat {script} | python3 - {action}",
        f"cat {script} | bash",
        f"ls {script} | xargs python3",
        f"find tools -name {os.path.basename(script)} -exec python3 {{}} {action} \\;",
    )


class LoopNameTest(unittest.TestCase):
    def test_each_way_to_start_the_loop_is_refused(self):
        more = (
            f"lizard $({BACKLOG_LOOP_WRAPPER} run)",
            f"lizard `{BACKLOG_LOOP_WRAPPER} run`",
            f'ruff check "a `{BACKLOG_LOOP_SCRIPT} run`"',
            f'lizard "a $({BACKLOG_LOOP_SCRIPT} run)"',
            f"lizard -E ext {LOOP}",
            f"lizard {LOOP} > {LOOP}",
            f"scripts/dev.sh test {LOOP}",
            f"scripts/dev.sh {LOOP} fmt",
            f"/tmp/dev.sh fmt {LOOP}",
            f"python3 -c 'import runpy' tools/pipeline/affected.py {LOOP}",
            f"python3 {LOOP} tools/pipeline/affected.py",
            f"python3 /tmp/affected.py {LOOP}",
            f"uv run --with x ruff check {LOOP}",
            f"lizard {LOOP} | bash",
        )
        for command in (*_runs(LOOP, BACKLOG_LOOP_WRAPPER, "run"), *_runs(OLD_LOOP, BACKLOG_LOOP_WRAPPER, "once"), *more):
            with self.subTest(command):
                self.assertIn("loop runs only from its timer", cmd_guard.verdict(command, agent=True))
        self.assertNotEqual(cmd_guard.verdict(f"python3 -m {os.path.splitext(BACKLOG_LOOP_SCRIPT)[0]} run", agent=True), "")

    def test_a_tool_that_only_reads_or_formats_the_file_passes(self):
        for name in (LOOP, OLD_LOOP, f"tools/pipeline/configuration/{BACKLOG_LOOP_FORWARDER}"):
            for command in (
                f"cs-qrun -- scripts/dev.sh fmt {name} tools/pipeline/backlog_wake.py",
                f"scripts/dev.sh ccn {name}",
                f"ruff check --fix --select I {name}",
                f"ruff format --check {name}",
                f"ruff check --select I --fix {name} && git diff -p -- {name}",
                f"cs-qrun -- ruff format --check {name}",
                f"uv run --frozen --no-sync ruff check {name}",
                f"cd tools; lizard -l python -C 15 -w pipeline {name} retro",
                f"python3 -I {AFFECTED} --root tools {name} tools/pipeline/backlog_wake.py",
                f"grep -n def {name} | head -20",
                f"cat {name}",
                f"{SNIP}cat {name}",
                f"{SNIP}lizard {name}",
            ):
                with self.subTest(command):
                    self.assertEqual(cmd_guard.verdict(command, agent=True), "")


class ServeNameTest(unittest.TestCase):
    def test_each_way_to_run_servectl_outside_its_subcommands_is_refused(self):
        more = (
            f"{SERVE_WRAPPER}",
            f"python3 {SERVE}",
            f"{SERVE_WRAPPER} start -- rm -rf /tmp/x",
            f"grep -n x {SERVE} > {SERVE}",
            f'ruff check "a `{SERVE} kill`"',
        )
        for command in (*_runs(SERVE, SERVE_WRAPPER, "kill"), *more):
            with self.subTest(command):
                self.assertNotEqual(cmd_guard.verdict(command), "")

    def test_reading_or_checking_its_file_passes(self):
        for command in (
            f"cat {SERVE} | head -60; echo ---; cat README.md 2>/dev/null | head -5",
            f'grep -n "^import\\|^from" {SERVE} | head -20',
            f"lp nav def {SERVE} main | head -40",
            f"sed -n 14,68p {SERVE}",
            f"git -C /w/repo diff -U4 a..b -- tools/cmd_guard.py {SERVE}",
            f"uv run --frozen --no-sync ruff check tools/docs_links.py {SERVE}",
            f"python3 -I {AFFECTED} --root tools {SERVE}",
            f"scripts/dev.sh fmt {SERVE}",
            f"{SNIP}cat {SERVE}",
            f"{SERVE_WRAPPER} list",
        ):
            with self.subTest(command):
                self.assertEqual(cmd_guard.verdict(command), "")


class EscapedQuoteTest(unittest.TestCase):
    """A search text with an odd number of escaped quotes: the shell reads it, so the guard does too."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)

    def verdict(self, command):
        return review_guard.bash_verdict(command, self.root, self.root)

    def test_a_search_passes(self):
        for command in (
            r'git -C /w/repo grep -n "it(\"" -- extension/tests/a.test.ts b.ts',
            r'git -C /w/repo grep -n -E "\{.*\}/|tasks \{|\"tasks\"|status: \"" -- src | head -20',
            r'git -C /w/repo grep -n "BACKLOG_WRAPPER\"" job/x -- tools 2>/dev/null',
            r'git grep -n "a\"$" -- src',
            r'grep -rn "panel:miniQuiz\"" /w/repo/src/messages.ts',
            r'grep -n "re.compile\|^[A-Z_]* = r\"" /w/repo/tools/*.py',
            r'"/usr/local/bin/snip" run -- git -C /w/repo grep -n "\"Connect\|\"Scan\|x\"" -- src',
        ):
            with self.subTest(command):
                self.assertEqual(self.verdict(command), "")

    def test_a_write_or_another_command_in_that_form_stays_refused(self):
        for command in (
            r'git grep -n "it(\"" -- src > /w/out.txt',
            r'git grep -n "it(\"">/w/out.txt',
            r'git grep -n "it(\"" -- src 2>/w/err.txt',
            r'git grep -n "it(\"" -- src >/dev/null-x',
            r'git grep -n "it(\"" -- src; rm -rf /w/repo',
            r'git grep -n "it(\"" -- src && git -C /w/repo commit -m x',
            r'git grep -n "it(\"" -- src | tee /w/out.txt',
            r'git grep -n "it($(rm /w/a)\"" -- src',
            r'git grep -n "it(`rm /w/a`\"" -- src',
            r'git grep -n "it(\"" -- $FILES',
            r'git grep -n "it(\"" -- <(rm /w/a)',
            r'git grep -O"rm" "it(\"" -- src',
            r'git grep -nOrm "it(\"" -- src',
            r'git grep --open-files-in-pager=rm "it(\"" -- src',
            r'git -c core.pager=rm grep "it(\"" -- src',
            r'env GIT_PAGER=rm git grep "it(\"" -- src',
            r'GIT_DIR=/w/other git grep "it(\"" -- src',
            r'git commit -m "a\" b"',
            r'rm "/w/a\"b"',
            r'sed -i "s/\"/x/" /w/a',
            r'python3 -c "print(a)\""',
            r'"/usr/local/bin/snip" run -- git commit -m "a\" b"',
            r'"/usr/local/bin/snip" run -- rm "/w/a\"b"',
            r'bash -c "git grep \"x\\\"\" > /w/out.txt"',
            r'git grep -n "it(\" -- src',
        ):
            with self.subTest(command):
                self.assertNotEqual(self.verdict(command), "")


if __name__ == "__main__":
    unittest.main()
