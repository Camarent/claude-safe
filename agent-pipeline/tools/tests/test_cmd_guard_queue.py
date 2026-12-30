"""The guard keeps the queue file for cs-backlog: an agent's redirect, in-place edit, file command or python text on it is refused, a read passes."""

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # -I drops the script dir; the tests import the tool modules by name

import cmd_guard
from pipeline.configuration import BACKLOG_LOOP_SCRIPT, BACKLOG_NOTES_PATH, BACKLOG_PLAN_CMD_NAME, BACKLOG_WRAPPER, CS_PLAN

QUEUE = BACKLOG_NOTES_PATH
LINE = f"{BACKLOG_WRAPPER} close L1"


def _rule(cmd: str) -> str:
    return cmd_guard.verdict_rule(cmd, True)[0]


class QueueWriteTest(unittest.TestCase):
    def test_each_way_to_write_the_queue_is_refused(self):
        for cmd in (
            f"echo x >> {QUEUE}",
            f"echo x >{QUEUE}",
            f"echo x >| '/repo/{QUEUE}'",
            f"cat a &> {QUEUE}",
            f"cat > /repo/{QUEUE} <<'EOF'\n- L1\nEOF",
            f"bash -c 'echo x > {QUEUE}'",
            f"cd /repo && sed -i '/L12/d' {QUEUE}",
            f"sed -E -i.bak 's/a/b/' /repo/{QUEUE}",
            f"sed --in-place 1d {QUEUE}",
            f"perl -pi -e 's/a/b/' {QUEUE}",
            f"echo x | tee -a {QUEUE}",
            f"cp /tmp/new.md {QUEUE}",
            f"mv {QUEUE} /tmp/old.md",
            f"rm -f {QUEUE}",
            f"dd if=/tmp/a of={QUEUE}",
            "cd /repo/.notes && sed -i 1d backlog.md",
            f"python3 - <<'EOF'\nfrom pathlib import Path\nPath('{QUEUE}').write_text('')\nEOF",
            f"python3 -I - <<'EOF'\nopen('{QUEUE}', 'a').write('x')\nEOF",
            f"python3 -c \"open('{QUEUE}', mode='w')\"",
            f"python3 -c \"import os; os.remove('{QUEUE}')\"",
        ):
            with self.subTest(cmd=cmd):
                self.assertEqual(_rule(cmd), "backlog")
                self.assertIn(BACKLOG_WRAPPER, cmd_guard.verdict(cmd, True))

    def test_reads_of_the_queue_and_other_files_pass(self):
        for cmd in (
            f"grep -n '> x' {QUEUE}",
            f"cat {QUEUE} | wc -l",
            f"tail -5 {QUEUE} 2>/dev/null",
            f"sed -n '1,5p' {QUEUE}",
            f"cp {QUEUE} /tmp/copy.md",
            f"echo 'write > {QUEUE} never'",
            "sed -i 1d docs/backlog.md",
            "cat > /tmp/report.md <<'EOF'\nthe loop reads .notes/backlog.md\nsed -i 1d .notes/backlog.md is refused\nEOF",
            f"python3 -c \"print(open('{QUEUE}').read())\"",
            f"python3 - <<'EOF'\nprint(open('{QUEUE}', 'r').read())\nEOF",
            f"{BACKLOG_WRAPPER} add --kind bug --problem 'sed -i on {QUEUE} passes' --done 'refused'",
        ):
            with self.subTest(cmd=cmd):
                self.assertEqual(cmd_guard.verdict(cmd, True), "")

    def test_the_lead_is_not_stopped(self):
        self.assertEqual(cmd_guard.verdict(f"sed -i 1d {QUEUE}"), "")


class PipedInterpreterTest(unittest.TestCase):
    """What an interpreter does with the text a reader pipes into it decides: code it runs is denied, data for a named script or -c text is allowed."""

    def test_an_interpreter_that_runs_its_input_is_denied(self):
        for runner in (
            "sh", "bash", "bash -s", "zsh", "dash", "ksh", "fish", "xargs", "parallel",  # shells and command builders: each input line is a command
            "python3", "python", "python3 -", "python3 -I", "python3 -X utf8", "python3 /dev/stdin",  # no script and no -c: the input is the program
            "perl", "perl -w", "ruby", "node", "node -",
        ):  # fmt: skip
            with self.subTest(runner=runner):
                self.assertEqual(_rule(f"grep -h '{LINE}' notes | {runner}"), "backlog")

    def test_an_interpreter_that_reads_its_input_as_data_passes(self):
        for runner in (
            "python3 -c 'import sys; print(len(sys.stdin.read()))'", "python3 -m json.tool", "python3 count.py",  # the code is named: the input is data
            "perl -ne 'print if /x/'", "ruby -e 'puts gets'", "node -e '1'", "node count.js",
            "awk '{print $1}'", "jq .", "sort", "wc -l",  # they never run their input
        ):  # fmt: skip
            with self.subTest(runner=runner):
                self.assertEqual(cmd_guard.verdict(f"grep -h '{LINE}' notes | {runner}", True), "")


class PlanTextTest(unittest.TestCase):
    def test_backticks_inside_single_quotes_are_text(self):
        for cmd in (
            f"{BACKLOG_PLAN_CMD_NAME} task --stage s --title 'run `{BACKLOG_LOOP_SCRIPT}` once'",
            f"{BACKLOG_PLAN_CMD_NAME} task --stage s --title 'see $({BACKLOG_LOOP_SCRIPT})' --done \"it's done\"",
        ):
            with self.subTest(cmd=cmd):
                self.assertEqual(cmd_guard.verdict(cmd, True), "")

    def test_backticks_the_shell_runs_stay_refused(self):
        for cmd in (
            f'{BACKLOG_PLAN_CMD_NAME} task --title "run `{BACKLOG_LOOP_SCRIPT} run`"',
            f"{BACKLOG_PLAN_CMD_NAME} task --title \"it's `{BACKLOG_LOOP_SCRIPT} run` 'x'\"",
            f"{BACKLOG_PLAN_CMD_NAME} task --title 'a'`{BACKLOG_LOOP_SCRIPT} run`'b'",
            f"{BACKLOG_PLAN_CMD_NAME} task --title $'\\' '`{BACKLOG_LOOP_SCRIPT} run`' '",
        ):
            with self.subTest(cmd=cmd):
                self.assertEqual(_rule(cmd), "backlog")

    def test_the_installed_full_path_passes_and_a_same_named_program_elsewhere_is_refused(self):
        text = f"task --stage s --title 'run {BACKLOG_LOOP_SCRIPT} run'"
        self.assertEqual(cmd_guard.verdict(f"{CS_PLAN} {text}", True), "")
        for other in ("/tmp/x/cs-plan", "./cs-plan", f"/tmp{CS_PLAN}", f"{CS_PLAN}/../../x/cs-plan"):
            with self.subTest(other=other):
                self.assertEqual(_rule(f"{other} {text}"), "backlog")


if __name__ == "__main__":
    unittest.main()
