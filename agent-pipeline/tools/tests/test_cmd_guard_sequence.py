"""cmd_guard, commands around a qrun call: plain sequencing passes, and each form that hides or changes the result of the run is refused."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cmd_guard

RUN = "cs-qrun -- scripts/dev.sh test"
RUN_FORMS = (RUN, "python3 -I /opt/tools/qrun.py -- pytest", "/opt/bin/cs-qrun -- pytest", "nice cs-qrun -- pytest", "timeout 5 cs-qrun -- pytest")

HIDES = (  # what follows the run, or stands around it
    "{run} | grep ok",
    "{run} | tee log",
    "{run} 2>&1 | grep ok",
    "{run} | tail -5; ls",
    "{run} | tail -5 | grep ok",
    "{run}\n| grep ok",
    "{run} || true",
    "{run} || echo failed",
    "{run}; ls || true",
    "{run} && ls || true",
    "{run} &",
    "{run} & ls",
    "{run}; tail -f log &",
    "{run}; true",
    "{run}; :",
    "{run}; exit 0",
    "{run}\nexit 0",
    "{run}; /bin/true",
    "{run}; command true",
    "{run}; rc=$?",
    "{run}; echo $?",
    "{run}; test $? -lt 9",
    '{run}; echo "${{PIPESTATUS[0]}}"',
    "{run} > /dev/null; echo ok",
    "{run} > out.txt; echo ok",
    "{run} &> out.txt\necho ok",
    "{run} 2>&1 > out.txt && ls; echo ok",
    "{run} >/dev/null 2>&1; git status --short",
    "{{ {run}; echo a; }} | grep a",
    "{{ {run}; echo a; }} > out.txt",
    "({run}; echo a) > out.txt",
    "(ls; {run}; echo a) > out.txt",
    "for i in 1 2; do ls; {run}; done > /dev/null",
    "if ls; then ls; {run}; fi >/dev/null",
    "{run} 2>/dev/null; ls",
    "{run}; ls $(rm -rf d)",
    "{run}; ls `rm -rf d`",
    "git status; {run} | grep ok",
    "{run}; {run} | grep ok",
    "{run}; git log | head -3",
    "{run}; grep x a | head -3",
    "{run}; git status || true",
    "{run}; git status &",
    "{run}; git diff > out.txt",
    "{run} > out.txt; git status",
    "({run}; git status)",
)
SEQUENCES = (
    "{run}; ls -l",
    "{run} && wc -l a.py",
    "{run}\nls -l",
    "{run}; tail -3 a.log; cat b.txt",
    "{run}; {run}",
    "{run}; wc -l a.py",
    "{run}; echo ---; {run}",
    "git status --short; {run}",
    "cd d && {run}; ls",
    "{run} 2>&1; ls d",
    "{run}; ls d 2>/dev/null",
    "{run} > out.txt",
    "{run} | tail -5",
    "{run}; git status --short",
    "{run} && git diff --stat",
)


class SequenceTest(unittest.TestCase):
    def test_what_hides_or_changes_the_result_is_refused(self):
        for run in RUN_FORMS:
            for form in HIDES:
                cmd = form.format(run=run)
                with self.subTest(cmd):
                    self.assertEqual(cmd_guard.verdict_rule(cmd)[0], "qrun")

    def test_the_same_forms_inside_a_shell_body_are_refused(self):
        for shell in ("bash -c '{}'", "sh -lc '{}'", "env bash -c '{}'", "/bin/bash -c '{}'", "ls; bash -c '{}'"):
            for form in HIDES:
                cmd = shell.format(form.format(run=RUN))
                with self.subTest(cmd):
                    self.assertEqual(cmd_guard.verdict_rule(cmd)[0], "qrun")

    def test_plain_sequencing_passes(self):
        for run in RUN_FORMS:
            for form in SEQUENCES:
                cmd = form.format(run=run)
                with self.subTest(cmd):
                    self.assertEqual(cmd_guard.verdict(cmd), "")

    def test_another_rule_still_judges_what_stands_before_the_run(self):
        self.assertEqual(cmd_guard.verdict_rule(f"cd /w/x && git status; {RUN}")[0], "cd_git")
        self.assertEqual(cmd_guard.verdict_rule(f"sed -n '1w x' f; {RUN}")[0], "sed")
        self.assertIn("env", cmd_guard.verdict(f"X=1 pytest; {RUN}"))

    def test_the_text_still_says_alone_and_names_what_is_refused(self):
        why = cmd_guard.verdict(f"{RUN} | grep ok")
        self.assertIn("alone", why)
        self.assertIn("hides", why)


if __name__ == "__main__":
    unittest.main()
