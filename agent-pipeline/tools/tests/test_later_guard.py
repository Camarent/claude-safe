"""cs-later in the guard: agents may run its add and list subcommands only; the lead runs every subcommand; the unattended loop script is lead-only."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS_DIR)
import cmd_guard
from cmd_guard_rules import later_why
from pipeline.configuration import BASH_ALLOW, DEFAULT_FLAGS, LATER_AGENT_SUBCOMMANDS, LATER_LOOP_SCRIPT, LATER_SCRIPT, LATER_WRAPPER

TOOLS = "/root/.claude/tools"  # a path only: the rule matches the script name, nothing is run
SCRIPT = f"python3 -I {TOOLS}/{LATER_SCRIPT}"
LOOP = f"python3 -I {TOOLS}/{LATER_LOOP_SCRIPT}"


def hook(payload):
    """-> stdout of cmd_guard.check() for one hook payload; the denial log is replaced by a mock so no file is written."""
    out = io.StringIO()
    with (
        mock.patch.object(cmd_guard, "denial_log", mock.MagicMock()),
        mock.patch.object(sys, "stdin", io.StringIO(json.dumps(payload))),
        contextlib.redirect_stdout(out),
    ):
        cmd_guard.check()
    return out.getvalue()


class LaterGuardTest(unittest.TestCase):
    def test_c1_allowlist_holds_cs_later_only_by_subcommand(self):
        for sub in LATER_AGENT_SUBCOMMANDS:
            self.assertIn(f"{LATER_WRAPPER} {sub}", BASH_ALLOW)
            self.assertIn(f"{LATER_WRAPPER} {sub} *", BASH_ALLOW)
            self.assertIn(f"'Bash({LATER_WRAPPER} {sub} *)'", DEFAULT_FLAGS)
        self.assertNotIn(f"{LATER_WRAPPER} *", BASH_ALLOW)
        self.assertNotIn(f"'Bash({LATER_WRAPPER} *)'", DEFAULT_FLAGS)

    def test_c2_agent_denied_for_other_subcommands(self):
        for cmd in (
            f"{LATER_WRAPPER} remove 3",
            f"{SCRIPT} clear --id 3",
            f"cd wt && {LATER_WRAPPER} remove 3",
            f"echo ok; {LATER_WRAPPER} remove 3",
            f"bash -c '{LATER_WRAPPER} remove 3'",
            f"echo $({LATER_WRAPPER} remove 3)",
            f"echo `{LATER_WRAPPER} remove 3`",
            LATER_WRAPPER,
        ):
            self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "later", cmd)
            self.assertIn(LATER_WRAPPER, cmd_guard.verdict(cmd, True), cmd)

    def test_command_position_every_cs_later_call_in_a_segment_denied(self):
        for cmd in (
            f"{LATER_WRAPPER} list $({LATER_WRAPPER} close L1)",
            f"{LATER_WRAPPER} add --done `{LATER_WRAPPER} close L1`",
            f'{LATER_WRAPPER} add --kind bug --problem "$({LATER_WRAPPER} pause)" --done y',
            f"{LATER_WRAPPER} list <({LATER_WRAPPER} close L1)",
            f"{LATER_WRAPPER} close L1",
            f"snip {LATER_WRAPPER} close L1",
            f"nohup {LATER_WRAPPER} close L1",
            f"timeout 5 {LATER_WRAPPER} close L1",
            f"env {LATER_WRAPPER} close L1",
            f"snip run -- {LATER_WRAPPER} close L1",
            f"xargs -I{{}} {LATER_WRAPPER} close {{}}",
            f"sudo -u root {LATER_WRAPPER} close L1",
            f"echo ok; nohup {LATER_WRAPPER} remove 3",
            f"cat <<< '{LATER_WRAPPER} close L1' | bash",
            f"cat <<< {LATER_WRAPPER} | bash",
            f"git -c alias.x='!{LATER_WRAPPER} close L1' x",
            f"GIT_EXTERNAL_DIFF={LATER_WRAPPER} git diff",
            f"git -c core.pager={LATER_WRAPPER} log",
        ):
            self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "later", cmd)
            self.assertNotEqual(later_why([cmd]), "", cmd)

    def test_cs_later_behind_any_shell_form_or_runner_denied(self):
        for cmd in (
            f"if {LATER_WRAPPER} close L1; then echo y; fi",
            f"while {LATER_WRAPPER} close L1; do sleep 1; done",
            f'X="a b" {LATER_WRAPPER} close L1',
            f"2>/dev/null {LATER_WRAPPER} close L1",
            f">out {LATER_WRAPPER} close L1",
            f"case x in x) {LATER_WRAPPER} close L1;; esac",
            f"coproc {LATER_WRAPPER} close L1",
            f"cs-qrun -- {LATER_WRAPPER} close L1",
            f"cs-qrun -- bash /x/{LATER_LOOP_SCRIPT}",
            f"bash {TOOLS}/{LATER_WRAPPER} close L1",
            f"xargs -I {{}} {LATER_WRAPPER} close {{}}",
            f"find . -maxdepth 0 -exec {LATER_WRAPPER} close L1 ;",
            f"setsid {LATER_WRAPPER} close L1",
            f"stdbuf -oL {LATER_WRAPPER} close L1",
            f"python3 -X utf8 /x/{LATER_SCRIPT} close L1",
            f"uv run /x/{LATER_SCRIPT} close L1",
            f'GIT_EXTERNAL_DIFF="{LATER_WRAPPER} close L1" git diff',
            f"git rebase -x '{LATER_WRAPPER} close L1' HEAD~1",
            f"wc -l x <({LATER_WRAPPER} close L1)",
        ):
            self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "later", cmd)

    def test_long_repeated_words_are_judged_without_backtracking(self):
        for cmd in ("env " + "-u 1 " * 5000 + f"x {LATER_WRAPPER} close", "echo " + "a=" * 5000 + f" y {LATER_WRAPPER}"):
            self.assertNotEqual(later_why([cmd]), "", cmd[:40])

    def test_argument_naming_later_script_allowed_for_agent(self):
        for cmd in (
            f"git diff -- agent-pipeline/tools/{LATER_SCRIPT}",
            "git log --oneline -- agent-pipeline/tools/later_loop.py",
            "lp nav outline agent-pipeline/tools/later_loop.py",
            f"lp nav refs agent-pipeline/tools/{LATER_SCRIPT} main",
            f"wc -l agent-pipeline/tools/{LATER_SCRIPT}",
            f"git add agent-pipeline/tools/{LATER_SCRIPT}",
            f"snip git diff -- agent-pipeline/tools/{LATER_SCRIPT}",
            f'{LATER_WRAPPER} add --problem "{LATER_WRAPPER} close fails" --done y',
            f"git -C wt diff -- agent-pipeline/tools/{LATER_SCRIPT}",
            f"git --no-pager diff -- agent-pipeline/tools/{LATER_SCRIPT}",
            f"git -C wt add agent-pipeline/tools/{LATER_SCRIPT}",
            f"git -C wt log -- agent-pipeline/tools/{LATER_SCRIPT}",
            f"git commit -m 'fix {LATER_SCRIPT}'",
            f"git restore agent-pipeline/tools/{LATER_SCRIPT}",
            f"git checkout -- agent-pipeline/tools/{LATER_SCRIPT}",
            f"git grep {LATER_SCRIPT}",
            f"rg {LATER_SCRIPT} agent-pipeline/tools",
            f"sed -n 1,20p agent-pipeline/tools/{LATER_SCRIPT}",
            f"sed -n 3,7p agent-pipeline/tools/{LATER_SCRIPT}",
            f"sed -n '1,20p' agent-pipeline/tools/{LATER_SCRIPT}",
            f'sed -n "1,20p" agent-pipeline/tools/{LATER_SCRIPT}',
            f"stat agent-pipeline/tools/{LATER_SCRIPT}",
            f"diff agent-pipeline/tools/{LATER_SCRIPT} agent-pipeline/tools/{LATER_LOOP_SCRIPT}",
            f"ruff check agent-pipeline/tools/{LATER_SCRIPT}",
            f"mypy agent-pipeline/tools/{LATER_SCRIPT}",
            f"cs-qrun -- ruff check agent-pipeline/tools/{LATER_SCRIPT}",
            f"cs-qrun -- mypy agent-pipeline/tools/{LATER_SCRIPT}",
            f"find agent-pipeline/tools -name {LATER_SCRIPT}",
        ):
            self.assertEqual(later_why([cmd]), "", cmd)
            self.assertEqual(cmd_guard.verdict(cmd, True), "", cmd)

    def test_run_forms_of_reader_commands_stay_denied(self):
        for cmd in (
            f"git -c core.pager={LATER_WRAPPER} diff -- agent-pipeline/tools/{LATER_SCRIPT}",
            f"git --no-pager -c core.pager={LATER_WRAPPER} log",
            f"git -C wt -c core.pager={LATER_WRAPPER} log",
            f"sed -i 1d agent-pipeline/tools/{LATER_SCRIPT}",
            f"sed -n -i 1p agent-pipeline/tools/{LATER_SCRIPT}",
            f"snip sed -n -i 1p agent-pipeline/tools/{LATER_SCRIPT}",
            f"sed -n 1w/tmp/x agent-pipeline/tools/{LATER_SCRIPT}",
            f"find agent-pipeline/tools -name {LATER_SCRIPT} -exec {LATER_WRAPPER} close L1 ;",
            f"find agent-pipeline/tools -name {LATER_SCRIPT} -okdir {LATER_WRAPPER} close L1 ;",
            f"cs-qrun -- python3 -I {TOOLS}/{LATER_SCRIPT} close",
            f"git -C wt rebase -x '{LATER_WRAPPER} close L1' HEAD~1",
            f"find . -maxdepth 0 '-exec' {LATER_WRAPPER} close L1 ;",
            f'find . -maxdepth 0 "-exec" {LATER_WRAPPER} close L1 ;',
            f"find . -maxdepth 0 \\-exec {LATER_WRAPPER} close L1 ;",
            f"find . -maxdepth 0 -ex''ec {LATER_WRAPPER} close L1 ;",
            f"find . -maxdepth 0 -$'exec' {LATER_WRAPPER} close L1 ;",
            f"find agent-pipeline/tools -name {LATER_SCRIPT} -delete",
            f"find agent-pipeline/tools -name {LATER_SCRIPT} -fprint /tmp/x",
            f"find agent-pipeline/tools -name {LATER_SCRIPT} -fprint0 /tmp/x",
            f"find agent-pipeline/tools -name {LATER_SCRIPT} -fprintf /tmp/x %p",
            f"find agent-pipeline/tools -name {LATER_SCRIPT} -fls /tmp/x",
            f"find . -maxdepth 0 -execdir {LATER_WRAPPER} close L1 ;",
            f"find . -maxdepth 0 -ok {LATER_WRAPPER} close L1 ;",
            f"find . -maxdepth 0 -exe? {LATER_WRAPPER} close L1 ;",
            f"find . -maxdepth 0 -ex* {LATER_WRAPPER} close L1 ;",
            f"find . -maxdepth 0 -ex[e]c {LATER_WRAPPER} close L1 ;",
            f"ruff check --fix agent-pipeline/tools/{LATER_SCRIPT}",
            f"ruff check --unsafe-fixes agent-pipeline/tools/{LATER_SCRIPT}",
            f"ruff check --add-noqa agent-pipeline/tools/{LATER_SCRIPT}",
            f"ruff format agent-pipeline/tools/{LATER_SCRIPT}",
            f"ruff -q format agent-pipeline/tools/{LATER_SCRIPT}",
            f"cs-qrun -- ruff --config ruff.toml format agent-pipeline/tools/{LATER_SCRIPT}",
            f"cs-qrun -- ruff format --check agent-pipeline/tools/{LATER_SCRIPT}",
            f"rg --pre {TOOLS}/{LATER_LOOP_SCRIPT} x .",
            f"rg --pre={TOOLS}/{LATER_LOOP_SCRIPT} x .",
            f"git grep -O{TOOLS}/{LATER_LOOP_SCRIPT} x",
            f"git grep -nO{TOOLS}/{LATER_LOOP_SCRIPT} x",
            f"git grep --open-files-in-pager={TOOLS}/{LATER_LOOP_SCRIPT} x",
            f"git grep --op='{LATER_WRAPPER} close L1' x",
            f"mypy --python-executable {TOOLS}/{LATER_LOOP_SCRIPT} x.py",
            f"mypy --python-e {TOOLS}/{LATER_LOOP_SCRIPT} x.py",
            f"rg --pre=$X agent-pipeline/tools/{LATER_SCRIPT} .",
            f"rg {{pre,x}} agent-pipeline/tools/{LATER_SCRIPT} .",
            f'sed -n 1p "$F" agent-pipeline/tools/{LATER_SCRIPT}',
            f"diff agent-pipeline/tools/{LATER_SCRIPT} agent-pipeline/tools/{LATER_LOOP_SCRIPT} > agent-pipeline/tools/{LATER_SCRIPT}",
            f"diff agent-pipeline/tools/{LATER_SCRIPT} agent-pipeline/tools/{LATER_LOOP_SCRIPT} >> agent-pipeline/tools/{LATER_SCRIPT}",
            f"diff agent-pipeline/tools/{LATER_SCRIPT} agent-pipeline/tools/{LATER_LOOP_SCRIPT} >agent-pipeline/tools/{LATER_SCRIPT}",
            f"diff agent-pipeline/tools/{LATER_SCRIPT} agent-pipeline/tools/{LATER_LOOP_SCRIPT} 2>agent-pipeline/tools/{LATER_SCRIPT}",
            f"stat agent-pipeline/tools/{LATER_SCRIPT} &>agent-pipeline/tools/{LATER_SCRIPT}",
            f"git log --output=agent-pipeline/tools/{LATER_SCRIPT}",
            f"git diff --output agent-pipeline/tools/{LATER_SCRIPT}",
            f"git -C wt diff --output=agent-pipeline/tools/{LATER_SCRIPT}",
            f"ruff check --output-file=agent-pipeline/tools/{LATER_SCRIPT} agent-pipeline/tools/{LATER_SCRIPT}",
        ):
            self.assertNotEqual(later_why([cmd]), "", cmd)

    def test_quoted_patterns_harmless_redirects_and_reader_globs_pass(self):
        script = f"agent-pipeline/tools/{LATER_SCRIPT}"
        for cmd in (
            f'grep -n "def .*store" {script}',
            f"grep -n 'def ' {script} 2>/dev/null",
            f"grep -n main {script} 2>&1",
            f"git diff -- {script} 2>&1 | head -50",
            f"git diff -- {script} 2>/dev/null",
            f"grep -n '^def [a-z]' {script}",
            f"grep -n '^def .*' {script}",
            f"grep -n 'end$' {script}",
            f"grep -n 'x$' {script}",
            f'grep -n "[a-z]" {script}',
            f"grep -n '-> int' {script}",
            f"grep -c '{{' {script}",
            f'lp find "what does {LATER_SCRIPT} do?"',
            f"cat {script} 2>&1",
            f"ls {script} agent-pipeline/tools/pipeline/later_*.py",
            f"grep -rn '{LATER_SCRIPT}' agent-pipeline --include='*.py'",
            f"git diff HEAD@'{{1}}' -- {script}",
            f"git diff HEAD@{{1}} -- {script}",
            f"git commit -m 'fix({LATER_SCRIPT}): a -> b' -- {script}",
            f"git commit -m 'fix {LATER_SCRIPT}\n\nCo-Authored-By: A Name <a@example.com>' -- {script}",
        ):
            self.assertEqual(cmd_guard.verdict(cmd, True), "", cmd)

    def test_unquoted_expansions_and_file_redirects_stay_denied(self):
        script = f"agent-pipeline/tools/{LATER_SCRIPT}"
        for cmd in (
            f'grep "$(x)" {script}',
            f'grep "$X" {script}',
            f"rg x* {script}",
            f"git diff {{--output=x,--stat}} -- {script}",
            f"wc -l {script} > x.txt",
            f"grep 'a' {script} 2>/dev/null >x",
            f"grep \\' {script} > x \\'",
            f"ruff check -o x {script}",
            f"ruff check --add-ignore {script}",
            f"mypy --junit-xml x {script}",
        ):
            self.assertNotEqual(later_why([cmd]), "", cmd)

    def test_a_projects_own_later_script_may_run(self):
        with tempfile.TemporaryDirectory() as project:
            os.mkdir(os.path.join(project, "src"))
            own = os.path.join(project, "src", LATER_SCRIPT)
            with open(own, "w"):
                pass
            self.assertEqual(later_why([f"python3 {own} close"]), "")
            self.addCleanup(os.chdir, os.getcwd())
            os.chdir(project)
            self.assertEqual(later_why([f"python3 src/{LATER_SCRIPT} close"]), "")
            self.assertNotEqual(later_why(["cd /x", f"python3 src/{LATER_SCRIPT} close"]), "")
            os.chdir(os.path.join(project, "src"))
            self.assertNotEqual(later_why([f"python3 {LATER_SCRIPT} close"]), "")
            os.chdir(TOOLS_DIR)
            self.assertNotEqual(later_why([f"python3 ./{LATER_SCRIPT} close"]), "")

    def test_reader_chained_to_lead_call_denied(self):
        for cmd in (
            f"rg x . & {LATER_WRAPPER} close L1",
            f"git grep x || {LATER_WRAPPER} close L1",
            f"sed -n 1p agent-pipeline/tools/{LATER_SCRIPT} ; {LATER_WRAPPER} close L1",
        ):
            self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "later", cmd)

    def test_c3_agent_denied_the_loop_script(self):
        for cmd in (LOOP, f"{LOOP} run", f"cd wt && {LOOP} run"):
            self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "later", cmd)

    def test_c4_lead_not_denied_by_the_later_rule(self):
        for cmd in (f"{LATER_WRAPPER} remove 3", f"{SCRIPT} clear --id 3", LOOP, f"{LOOP} run"):
            self.assertEqual(cmd_guard.verdict(cmd), "", cmd)

    def test_c5_agent_add_and_list_pass(self):
        for cmd in (
            f"{LATER_WRAPPER} add --problem 'close the gap'",
            f'{LATER_WRAPPER} add --problem "close the gap"',
            f"{LATER_WRAPPER} list",
            f"{SCRIPT} list",
            f"cd wt && {LATER_WRAPPER} add --problem close",
        ):
            self.assertEqual(cmd_guard.verdict(cmd, True), "", cmd)

    def test_c6_rule_lives_in_rules_and_names_subcommands(self):
        why = later_why([f"{LATER_WRAPPER} remove 3"])
        self.assertIn(LATER_WRAPPER, why)
        for sub in LATER_AGENT_SUBCOMMANDS:
            self.assertIn(sub, why)
        self.assertEqual(later_why([f"{LATER_WRAPPER} list"]), "")

    def test_hook_payload_with_agent_type_denies_and_lead_passes(self):
        cmd = f"{LATER_WRAPPER} remove 3"
        self.assertIn('"permissionDecision": "deny"', hook({"tool_input": {"command": cmd}, "agent_type": "dev"}))
        self.assertEqual(hook({"tool_input": {"command": cmd}}), "")
        self.assertEqual(hook({"tool_input": {"command": f"{LATER_WRAPPER} add --problem x"}, "agent_type": "dev"}), "")


if __name__ == "__main__":
    unittest.main()
