"""cs-backlog in the guard: agents may run its add and list subcommands only; the lead runs every subcommand; the unattended loop script is lead-only."""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cmd_guard
from cmd_guard_rules import backlog_why
from pipeline.configuration import (
    BACKLOG_AGENT_SUBCOMMANDS,
    BACKLOG_LOOP_FORWARDER,
    BACKLOG_LOOP_SCRIPT,
    BACKLOG_LOOP_WRAPPER,
    BACKLOG_OLD_SCRIPT,
    BACKLOG_PLAN_CMD_NAME,
    BACKLOG_PLAN_SCRIPT,
    BACKLOG_SCRIPT,
    BACKLOG_SHELL_RUNNERS,
    BACKLOG_TOOL_NEIGHBOUR,
    BACKLOG_WRAPPER,
    BASH_ALLOW,
    DEFAULT_FLAGS,
    QRUN_WRAPPER,
)

TOOLS = "/root/.claude/tools"  # a path only: the rule matches the script name, nothing is run
SCRIPT = f"python3 -I {TOOLS}/{BACKLOG_SCRIPT}"
LOOP = f"python3 -I {TOOLS}/{BACKLOG_LOOP_SCRIPT}"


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


class BacklogGuardTest(unittest.TestCase):
    def test_c1_allowlist_holds_cs_backlog_only_by_subcommand(self):
        for sub in BACKLOG_AGENT_SUBCOMMANDS:
            self.assertIn(f"{BACKLOG_WRAPPER} {sub}", BASH_ALLOW)
            self.assertIn(f"{BACKLOG_WRAPPER} {sub} *", BASH_ALLOW)
            self.assertIn(f"'Bash({BACKLOG_WRAPPER} {sub} *)'", DEFAULT_FLAGS)
        self.assertNotIn(f"{BACKLOG_WRAPPER} *", BASH_ALLOW)
        self.assertNotIn(f"'Bash({BACKLOG_WRAPPER} *)'", DEFAULT_FLAGS)

    def test_c2_agent_denied_for_other_subcommands(self):
        for cmd in (
            f"{BACKLOG_WRAPPER} remove 3",
            f"{SCRIPT} clear --id 3",
            f"cd wt && {BACKLOG_WRAPPER} remove 3",
            f"echo ok; {BACKLOG_WRAPPER} remove 3",
            f"bash -c '{BACKLOG_WRAPPER} remove 3'",
            f"echo $({BACKLOG_WRAPPER} remove 3)",
            f"echo `{BACKLOG_WRAPPER} remove 3`",
            BACKLOG_WRAPPER,
        ):
            self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "backlog", cmd)
            self.assertIn(BACKLOG_WRAPPER, cmd_guard.verdict(cmd, True), cmd)

    def test_command_position_every_cs_backlog_call_in_a_segment_denied(self):
        for cmd in (
            f"{BACKLOG_WRAPPER} list $({BACKLOG_WRAPPER} close L1)",
            f"{BACKLOG_WRAPPER} add --done `{BACKLOG_WRAPPER} close L1`",
            f'{BACKLOG_WRAPPER} add --kind bug --problem "$({BACKLOG_WRAPPER} pause)" --done y',
            f"{BACKLOG_WRAPPER} list <({BACKLOG_WRAPPER} close L1)",
            f"{BACKLOG_WRAPPER} close L1",
            f"snip {BACKLOG_WRAPPER} close L1",
            f"nohup {BACKLOG_WRAPPER} close L1",
            f"timeout 5 {BACKLOG_WRAPPER} close L1",
            f"env {BACKLOG_WRAPPER} close L1",
            f"snip run -- {BACKLOG_WRAPPER} close L1",
            f"xargs -I{{}} {BACKLOG_WRAPPER} close {{}}",
            f"sudo -u root {BACKLOG_WRAPPER} close L1",
            f"echo ok; nohup {BACKLOG_WRAPPER} remove 3",
            f"cat <<< '{BACKLOG_WRAPPER} close L1' | bash",
            f"cat <<< {BACKLOG_WRAPPER} | bash",
            f"git -c alias.x='!{BACKLOG_WRAPPER} close L1' x",
            f"GIT_EXTERNAL_DIFF={BACKLOG_WRAPPER} git diff",
            f"git -c core.pager={BACKLOG_WRAPPER} log",
        ):
            self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "backlog", cmd)
            self.assertNotEqual(backlog_why([cmd]), "", cmd)

    def test_cs_backlog_behind_any_shell_form_or_runner_denied(self):
        for cmd in (
            f"if {BACKLOG_WRAPPER} close L1; then echo y; fi",
            f"while {BACKLOG_WRAPPER} close L1; do sleep 1; done",
            f'X="a b" {BACKLOG_WRAPPER} close L1',
            f"2>/dev/null {BACKLOG_WRAPPER} close L1",
            f">out {BACKLOG_WRAPPER} close L1",
            f"case x in x) {BACKLOG_WRAPPER} close L1;; esac",
            f"coproc {BACKLOG_WRAPPER} close L1",
            f"cs-qrun -- {BACKLOG_WRAPPER} close L1",
            f"cs-qrun -- bash /x/{BACKLOG_LOOP_SCRIPT}",
            f"bash {TOOLS}/{BACKLOG_WRAPPER} close L1",
            f"xargs -I {{}} {BACKLOG_WRAPPER} close {{}}",
            f"find . -maxdepth 0 -exec {BACKLOG_WRAPPER} close L1 ;",
            f"setsid {BACKLOG_WRAPPER} close L1",
            f"stdbuf -oL {BACKLOG_WRAPPER} close L1",
            f"python3 -X utf8 /x/{BACKLOG_SCRIPT} close L1",
            f"uv run /x/{BACKLOG_SCRIPT} close L1",
            f'GIT_EXTERNAL_DIFF="{BACKLOG_WRAPPER} close L1" git diff',
            f"git rebase -x '{BACKLOG_WRAPPER} close L1' HEAD~1",
            f"wc -l x <({BACKLOG_WRAPPER} close L1)",
        ):
            self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "backlog", cmd)

    def test_backlog_file_of_another_project_is_allowed(self):
        with tempfile.TemporaryDirectory() as other, contextlib.chdir(other):
            os.mkdir("app")
            for name in (BACKLOG_LOOP_FORWARDER, BACKLOG_OLD_SCRIPT, f"app/{BACKLOG_OLD_SCRIPT}"):
                Path(name).touch()
            for cmd in (
                "python3 backlog.py close 1",
                "python3 -m backlog close 1",
                "python3 app/backlog.py",
                "cd app && python3 backlog.py close 1",
                f"python3 {other}/{BACKLOG_LOOP_FORWARDER} run",
            ):
                self.assertEqual(cmd_guard.verdict_rule(cmd, True), ("", ""), cmd)

    def test_old_names_in_a_checkout_from_before_the_rename_are_refused(self):
        with tempfile.TemporaryDirectory() as root, contextlib.chdir(root):
            tools = os.path.join(root, "old", "tools")
            neighbour = Path(tools, BACKLOG_TOOL_NEIGHBOUR)
            neighbour.parent.mkdir(parents=True)
            for path in (neighbour, Path(tools, BACKLOG_LOOP_FORWARDER), Path(tools, BACKLOG_OLD_SCRIPT), Path(root, BACKLOG_OLD_SCRIPT)):
                path.touch()
            for cmd in (
                f"python3 -I {tools}/{BACKLOG_LOOP_FORWARDER} run --project /p",
                f"python3 -I {tools}/{BACKLOG_OLD_SCRIPT} run L1",
                f"python3 -I old/tools/{BACKLOG_OLD_SCRIPT} close L1",
                f"cd {tools} && python3 {BACKLOG_OLD_SCRIPT} close L1",
                "cd old && cd tools && python3 -m backlog close L1",
                f"cd $W && python3 {BACKLOG_OLD_SCRIPT} close L1",
                f"python3 $W/{BACKLOG_OLD_SCRIPT} close L1",
                f"python3 ${{W}}/{BACKLOG_OLD_SCRIPT} close L1",
                f"python3 missing/{BACKLOG_OLD_SCRIPT} close L1",
                f"cd {tools} && python3 -m backlog_loop run",
                f"env -C {tools} python3 {BACKLOG_OLD_SCRIPT} close L1",
                "".join(f"cd d{i} && " for i in range(60)) + f"python3 {BACKLOG_OLD_SCRIPT} close L1",
            ):
                self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "backlog", cmd)

    def test_forwarder_of_the_loop_is_refused(self):
        ours = os.path.dirname(cmd_guard.__file__)
        for cmd in (
            f"python3 -I {ours}/{BACKLOG_LOOP_FORWARDER} run",
            f"cd {ours} && python3 {BACKLOG_LOOP_FORWARDER} run",
            f"python3 $DIR/{BACKLOG_LOOP_FORWARDER} run",
        ):
            self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "backlog", cmd)

    def test_long_repeated_words_are_judged_without_backtracking(self):
        for cmd in ("env " + "-u 1 " * 5000 + f"x {BACKLOG_WRAPPER} close", "echo " + "a=" * 5000 + f" y {BACKLOG_WRAPPER}"):
            self.assertNotEqual(backlog_why([cmd]), "", cmd[:40])

    def test_argument_naming_later_script_allowed_for_agent(self):
        for cmd in (
            f"git diff -- agent-pipeline/tools/{BACKLOG_SCRIPT}",
            "git log --oneline -- agent-pipeline/tools/cs_backlog_loop.py",
            "lp nav outline agent-pipeline/tools/cs_backlog_loop.py",
            f"lp nav refs agent-pipeline/tools/{BACKLOG_SCRIPT} main",
            f"wc -l agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"git add agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"snip git diff -- agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f'{BACKLOG_WRAPPER} add --problem "{BACKLOG_WRAPPER} close fails" --done y',
            f"git -C wt diff -- agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"git --no-pager diff -- agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"git -C wt add agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"git -C wt log -- agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"git commit -m 'fix {BACKLOG_SCRIPT}'",
            f"git restore agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"git checkout -- agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"git grep {BACKLOG_SCRIPT}",
            f"rg {BACKLOG_SCRIPT} agent-pipeline/tools",
            f"sed -n 1,20p agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"sed -n 3,7p agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"sed -n '1,20p' agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f'sed -n "1,20p" agent-pipeline/tools/{BACKLOG_SCRIPT}',
            f"stat agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"diff agent-pipeline/tools/{BACKLOG_SCRIPT} agent-pipeline/tools/{BACKLOG_LOOP_SCRIPT}",
            f"ruff check agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"mypy agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"cs-qrun -- ruff check agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"cs-qrun -- mypy agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"find agent-pipeline/tools -name {BACKLOG_SCRIPT}",
        ):
            self.assertEqual(backlog_why([cmd]), "", cmd)
            self.assertEqual(cmd_guard.verdict(cmd, True), "", cmd)

    def test_run_forms_of_reader_commands_stay_denied(self):
        for cmd in (
            f"git -c core.pager={BACKLOG_WRAPPER} diff -- agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"git --no-pager -c core.pager={BACKLOG_WRAPPER} log",
            f"git -C wt -c core.pager={BACKLOG_WRAPPER} log",
            f"sed -i 1d agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"sed -n -i 1p agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"snip sed -n -i 1p agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"sed -n 1w/tmp/x agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"find agent-pipeline/tools -name {BACKLOG_SCRIPT} -exec {BACKLOG_WRAPPER} close L1 ;",
            f"find agent-pipeline/tools -name {BACKLOG_SCRIPT} -okdir {BACKLOG_WRAPPER} close L1 ;",
            f"cs-qrun -- python3 -I {TOOLS}/{BACKLOG_SCRIPT} close",
            f"git -C wt rebase -x '{BACKLOG_WRAPPER} close L1' HEAD~1",
            f"find . -maxdepth 0 '-exec' {BACKLOG_WRAPPER} close L1 ;",
            f'find . -maxdepth 0 "-exec" {BACKLOG_WRAPPER} close L1 ;',
            f"find . -maxdepth 0 \\-exec {BACKLOG_WRAPPER} close L1 ;",
            f"find . -maxdepth 0 -ex''ec {BACKLOG_WRAPPER} close L1 ;",
            f"find . -maxdepth 0 -$'exec' {BACKLOG_WRAPPER} close L1 ;",
            f"find agent-pipeline/tools -name {BACKLOG_SCRIPT} -delete",
            f"find agent-pipeline/tools -name {BACKLOG_SCRIPT} -fprint /tmp/x",
            f"find agent-pipeline/tools -name {BACKLOG_SCRIPT} -fprint0 /tmp/x",
            f"find agent-pipeline/tools -name {BACKLOG_SCRIPT} -fprintf /tmp/x %p",
            f"find agent-pipeline/tools -name {BACKLOG_SCRIPT} -fls /tmp/x",
            f"find . -maxdepth 0 -execdir {BACKLOG_WRAPPER} close L1 ;",
            f"find . -maxdepth 0 -ok {BACKLOG_WRAPPER} close L1 ;",
            f"find . -maxdepth 0 -exe? {BACKLOG_WRAPPER} close L1 ;",
            f"find . -maxdepth 0 -ex* {BACKLOG_WRAPPER} close L1 ;",
            f"find . -maxdepth 0 -ex[e]c {BACKLOG_WRAPPER} close L1 ;",
            f"ruff check --fix agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"ruff check --unsafe-fixes agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"ruff check --add-noqa agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"ruff format agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"ruff -q format agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"cs-qrun -- ruff --config ruff.toml format agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"cs-qrun -- ruff format --check agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"rg --pre {TOOLS}/{BACKLOG_LOOP_SCRIPT} x .",
            f"rg --pre={TOOLS}/{BACKLOG_LOOP_SCRIPT} x .",
            f"git grep -O{TOOLS}/{BACKLOG_LOOP_SCRIPT} x",
            f"git grep -nO{TOOLS}/{BACKLOG_LOOP_SCRIPT} x",
            f"git grep --open-files-in-pager={TOOLS}/{BACKLOG_LOOP_SCRIPT} x",
            f"git grep --op='{BACKLOG_WRAPPER} close L1' x",
            f"mypy --python-executable {TOOLS}/{BACKLOG_LOOP_SCRIPT} x.py",
            f"mypy --python-e {TOOLS}/{BACKLOG_LOOP_SCRIPT} x.py",
            f"rg --pre=$X agent-pipeline/tools/{BACKLOG_SCRIPT} .",
            f"rg {{pre,x}} agent-pipeline/tools/{BACKLOG_SCRIPT} .",
            f'sed -n 1p "$F" agent-pipeline/tools/{BACKLOG_SCRIPT}',
            f"diff agent-pipeline/tools/{BACKLOG_SCRIPT} agent-pipeline/tools/{BACKLOG_LOOP_SCRIPT} > agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"diff agent-pipeline/tools/{BACKLOG_SCRIPT} agent-pipeline/tools/{BACKLOG_LOOP_SCRIPT} >> agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"diff agent-pipeline/tools/{BACKLOG_SCRIPT} agent-pipeline/tools/{BACKLOG_LOOP_SCRIPT} >agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"diff agent-pipeline/tools/{BACKLOG_SCRIPT} agent-pipeline/tools/{BACKLOG_LOOP_SCRIPT} 2>agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"stat agent-pipeline/tools/{BACKLOG_SCRIPT} &>agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"git log --output=agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"git diff --output agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"git -C wt diff --output=agent-pipeline/tools/{BACKLOG_SCRIPT}",
            f"ruff check --output-file=agent-pipeline/tools/{BACKLOG_SCRIPT} agent-pipeline/tools/{BACKLOG_SCRIPT}",
        ):
            self.assertNotEqual(backlog_why([cmd]), "", cmd)

    def test_quoted_patterns_harmless_redirects_and_reader_globs_pass(self):
        script = f"agent-pipeline/tools/{BACKLOG_SCRIPT}"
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
            f'lp find "what does {BACKLOG_SCRIPT} do?"',
            f"cat {script} 2>&1",
            f"ls {script} agent-pipeline/tools/pipeline/backlog_*.py",
            f"grep -rn '{BACKLOG_SCRIPT}' agent-pipeline --include='*.py'",
            f"git diff HEAD@'{{1}}' -- {script}",
            f"git diff HEAD@{{1}} -- {script}",
            f"git commit -m 'fix({BACKLOG_SCRIPT}): a -> b' -- {script}",
            f"git commit -m 'fix {BACKLOG_SCRIPT}\n\nCo-Authored-By: A Name <a@example.com>' -- {script}",
        ):
            self.assertEqual(cmd_guard.verdict(cmd, True), "", cmd)

    def test_unquoted_expansions_and_file_redirects_stay_denied(self):
        script = f"agent-pipeline/tools/{BACKLOG_SCRIPT}"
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
            self.assertNotEqual(backlog_why([cmd]), "", cmd)

    def test_reader_output_piped_into_shell_or_xargs_denied(self):
        for runner in BACKLOG_SHELL_RUNNERS:
            for cmd in (
                f"grep -h '{BACKLOG_WRAPPER} close L1' notes | {runner}",
                f"git log --format='{BACKLOG_WRAPPER} close L1' | {runner}",
                f"grep -h '{BACKLOG_WRAPPER} close L1' notes | snip {runner}",
            ):
                self.assertNotEqual(backlog_why(cmd_guard.split_commands(cmd)), "", cmd)
                self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "backlog", cmd)

    def test_reader_without_shell_or_xargs_stays_data(self):
        for cmd in (
            f"grep -h '{BACKLOG_WRAPPER} close L1' notes",
            f"git log --format='{BACKLOG_WRAPPER} close L1'",
            f"grep -h '{BACKLOG_WRAPPER} close L1' notes | wc -l",
        ):
            self.assertEqual(backlog_why(cmd_guard.split_commands(cmd)), "", cmd)
            self.assertEqual(cmd_guard.verdict(cmd, True), "", cmd)

    def test_git_dash_c_reads_of_the_tool_pass(self):
        script = f"agent-pipeline/tools/{BACKLOG_SCRIPT}"
        for cmd in (
            f"git -C wt diff -- {script}",
            f"git -C wt log -- {script}",
        ):
            self.assertEqual(backlog_why(cmd_guard.split_commands(cmd)), "", cmd)
            self.assertEqual(cmd_guard.verdict(cmd, True), "", cmd)

    def test_git_c_and_writing_git_dash_c_stay_denied(self):
        for cmd in (
            f"git -c core.pager={BACKLOG_WRAPPER} log",
            f"git -C wt rebase -x '{BACKLOG_WRAPPER} close L1' HEAD~1",
        ):
            self.assertNotEqual(backlog_why(cmd_guard.split_commands(cmd)), "", cmd)

    def test_reader_chained_to_lead_call_denied(self):
        for cmd in (
            f"rg x . & {BACKLOG_WRAPPER} close L1",
            f"git grep x || {BACKLOG_WRAPPER} close L1",
            f"sed -n 1p agent-pipeline/tools/{BACKLOG_SCRIPT} ; {BACKLOG_WRAPPER} close L1",
        ):
            self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "backlog", cmd)

    def test_c3_agent_denied_the_loop_script(self):
        for cmd in (LOOP, f"{LOOP} run", f"cd wt && {LOOP} run"):
            self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "backlog", cmd)

    def test_c3b_agent_denied_the_loop_wrapper_bare_and_by_path(self):
        for cmd in (
            f"{BACKLOG_LOOP_WRAPPER} run --project .",
            f"{BACKLOG_LOOP_WRAPPER} uninstall",
            f"/usr/local/bin/{BACKLOG_LOOP_WRAPPER} run --project .",
            f"cd wt && {BACKLOG_LOOP_WRAPPER} uninstall",
        ):
            self.assertIn("runs only from its timer", backlog_why([cmd]), cmd)
            self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "backlog", cmd)

    def test_c4_lead_not_denied_by_the_backlog_rule(self):
        for cmd in (f"{BACKLOG_WRAPPER} remove 3", f"{SCRIPT} clear --id 3", LOOP, f"{LOOP} run"):
            self.assertEqual(cmd_guard.verdict(cmd), "", cmd)

    def test_c5_agent_add_and_list_pass(self):
        for cmd in (
            f"{BACKLOG_WRAPPER} add --problem 'close the gap'",
            f'{BACKLOG_WRAPPER} add --problem "close the gap"',
            f"{BACKLOG_WRAPPER} list",
            f"{SCRIPT} list",
            f"cd wt && {BACKLOG_WRAPPER} add --problem close",
        ):
            self.assertEqual(cmd_guard.verdict(cmd, True), "", cmd)

    def test_c6_rule_lives_in_rules_and_names_subcommands(self):
        why = backlog_why([f"{BACKLOG_WRAPPER} remove 3"])
        self.assertIn(BACKLOG_WRAPPER, why)
        for sub in BACKLOG_AGENT_SUBCOMMANDS:
            self.assertIn(sub, why)
        self.assertEqual(backlog_why([f"{BACKLOG_WRAPPER} list"]), "")

    def test_plan_text_call_naming_loop_passes_for_agent(self):
        for cmd in (
            f"{BACKLOG_PLAN_CMD_NAME} task --stage s --title 'run {BACKLOG_LOOP_SCRIPT} run' --done 'close with {BACKLOG_WRAPPER} close'",
            f"{BACKLOG_PLAN_CMD_NAME} edit-task --stage s --id 1 --title 'see {BACKLOG_LOOP_SCRIPT}'",
            f"{BACKLOG_PLAN_CMD_NAME} acceptance --feature f --file {BACKLOG_LOOP_SCRIPT}",
            f"{BACKLOG_PLAN_CMD_NAME} task --stage s --title 'import pipeline.configuration.backlog_loop'",
            f"python3 -I {TOOLS}/{BACKLOG_PLAN_SCRIPT} task --stage s --title 'run {BACKLOG_LOOP_SCRIPT} run'",
            f"python3 {TOOLS}/{BACKLOG_PLAN_SCRIPT} task --stage s --title 'run {BACKLOG_LOOP_SCRIPT} run'",
            f"snip {BACKLOG_PLAN_CMD_NAME} task --stage s --title 'run {BACKLOG_LOOP_SCRIPT} run'",
            f"{QRUN_WRAPPER} -- {BACKLOG_PLAN_CMD_NAME} task --stage s --title 'run {BACKLOG_LOOP_SCRIPT} run'",
        ):
            self.assertEqual(backlog_why([cmd]), "", cmd)
            self.assertEqual(cmd_guard.verdict(cmd, True), "", cmd)

    def test_agent_loop_call_denied_in_every_run_form(self):
        for cmd in (
            LOOP,
            f"python3 {TOOLS}/{BACKLOG_LOOP_SCRIPT} run",
            f"{QRUN_WRAPPER} -- {LOOP} run",
            f"snip run -- python3 -I {TOOLS}/{BACKLOG_LOOP_SCRIPT}",
        ):
            self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "backlog", cmd)

    def test_plan_text_call_with_substitution_redirect_or_shell_pipe_denied(self):
        for cmd in (
            f"{BACKLOG_PLAN_CMD_NAME} task --title $(python3 -I {TOOLS}/{BACKLOG_LOOP_SCRIPT} run)",
            f"{BACKLOG_PLAN_CMD_NAME} task --title `{BACKLOG_LOOP_SCRIPT} run`",
            f"{BACKLOG_PLAN_CMD_NAME} task --title '{BACKLOG_LOOP_SCRIPT} run' > notes.txt",
            f"{BACKLOG_PLAN_CMD_NAME} task --title '{BACKLOG_LOOP_SCRIPT} run' | sh",
            f"{BACKLOG_PLAN_CMD_NAME} task --title '{BACKLOG_LOOP_SCRIPT} run' | xargs {BACKLOG_PLAN_CMD_NAME}",
        ):
            self.assertNotEqual(cmd_guard.verdict(cmd, True), "", cmd)

    def test_plan_text_call_chained_to_loop_call_denied(self):
        for cmd in (
            f"{BACKLOG_PLAN_CMD_NAME} task --title x && {LOOP} run",
            f"{BACKLOG_PLAN_CMD_NAME} task --title x; {LOOP} run",
        ):
            self.assertEqual(cmd_guard.verdict_rule(cmd, True)[0], "backlog", cmd)

    def test_plan_cmd_at_any_path_is_not_the_plan_tool(self):
        for cmd in (
            f"/tmp/x/{BACKLOG_PLAN_CMD_NAME} task --stage s --title 'run {BACKLOG_LOOP_SCRIPT} run'",
            f"./{BACKLOG_PLAN_CMD_NAME} task --stage s --title 'run {BACKLOG_LOOP_SCRIPT} run'",
        ):
            self.assertNotEqual(backlog_why([cmd]), "", cmd)

    def test_plan_script_outside_tools_and_run_or_check_not_data(self):
        for cmd in (
            f"python3 -I /root/.claude/scripts/{BACKLOG_PLAN_SCRIPT} task --title 'run {BACKLOG_LOOP_SCRIPT}'",
            f"{BACKLOG_PLAN_CMD_NAME} check --feature f --title {BACKLOG_LOOP_SCRIPT}",
            f"{BACKLOG_PLAN_CMD_NAME} run --feature f --prompt-file {BACKLOG_LOOP_SCRIPT}",
        ):
            self.assertNotEqual(backlog_why([cmd]), "", cmd)

    def test_hook_payload_with_agent_type_denies_and_lead_passes(self):
        cmd = f"{BACKLOG_WRAPPER} remove 3"
        self.assertIn('"permissionDecision": "deny"', hook({"tool_input": {"command": cmd}, "agent_type": "dev"}))
        self.assertEqual(hook({"tool_input": {"command": cmd}}), "")
        self.assertEqual(hook({"tool_input": {"command": f"{BACKLOG_WRAPPER} add --problem x"}, "agent_type": "dev"}), "")


if __name__ == "__main__":
    unittest.main()
