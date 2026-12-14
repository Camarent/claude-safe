"""vibe_guard: the job report may be written, and reached with a cd into its stage dir; every refusal kind names the allowed alternative after the retry mark."""

import os
import sys
import unittest

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)

from pipeline import vibe_deny
from pipeline import vibe_guard as vg
from tests.support.tmpdirs import tracked_mkdtemp


def _bash(cmd):
    """-> the pre_tool payload of a shell call running CMD."""
    return {"tool_name": "file_system.bash", "tool_input": {"command": cmd}}


def _write(path):
    """-> the pre_tool payload of a file write to PATH."""
    return {"tool_name": "file_system.write_file", "tool_input": {"path": path}}


class ReportWriteTests(unittest.TestCase):
    def setUp(self):
        self.wt = tracked_mkdtemp(prefix="wt-")
        self.scratch = tracked_mkdtemp(prefix="scratch-")
        self.stage = tracked_mkdtemp(prefix="stage-")
        self.report = os.path.join(self.stage, "reports", "report-a142.md")
        os.makedirs(os.path.dirname(self.report))

    def test_the_report_file_is_writable_outside_the_worktree(self):
        self.assertEqual(vg.check(_write(self.report), self.wt, self.scratch, self.report), "")

    def test_a_sibling_file_in_the_stage_dir_stays_refused(self):
        sibling = os.path.join(self.stage, "TASKS.md")
        self.assertNotEqual(vg.check(_write(sibling), self.wt, self.scratch, self.report), "")

    def test_a_cd_to_the_stage_dir_and_a_redirect_to_the_report_is_allowed(self):
        cmd = f"cd {self.stage} && printf x > {self.report}"
        self.assertEqual(vg.check(_bash(cmd), self.wt, self.scratch, self.report), "")

    def test_a_cd_to_the_stage_dir_without_a_report_is_refused(self):
        cmd = f"cd {self.stage} && printf x > {self.report}"
        self.assertNotEqual(vg.check(_bash(cmd), self.wt, self.scratch), "")

    def test_a_cd_to_the_stage_dir_with_a_redirect_to_a_sibling_is_refused(self):
        cmd = f"cd {self.stage} && printf x > {os.path.join(self.stage, 'TASKS.md')}"
        self.assertNotEqual(vg.check(_bash(cmd), self.wt, self.scratch, self.report), "")

    def test_a_cd_to_the_stage_dir_with_a_relative_redirect_to_a_sibling_is_refused(self):
        why = vg.check(_bash(f"cd {self.stage} && printf x > TASKS.md"), self.wt, self.scratch, self.report)
        self.assertNotEqual(why, "")
        self.assertIn(vibe_deny.RETRY_MARK, why)
        self.assertIn("`printf x >", why.partition(vibe_deny.RETRY_MARK)[2])

    def test_a_cd_to_the_stage_dir_with_a_write_command_to_a_sibling_is_refused(self):
        tails = (
            "tee TASKS.md",
            f"cp {self.wt}/x TASKS.md",
            "rm -f TASKS.md",
            "sed -i s/a/b/ TASKS.md",
            "mv TASKS.md y",
            "gzip TASKS.md",
            "sort -o TASKS.md TASKS.md",
            "tar -xf x.tar",
            "perl -pi -e s/a/b/ TASKS.md",
        )
        for tail in tails:
            with self.subTest(tail=tail):
                why = vg.check(_bash(f"cd {self.stage} && {tail}"), self.wt, self.scratch, self.report)
                self.assertNotEqual(why, "")
                self.assertIn(vibe_deny.RETRY_MARK, why)
                self.assertIn(f"`ls {self.wt}`", why.partition(vibe_deny.RETRY_MARK)[2])

    def test_a_cd_to_the_stage_dir_then_an_interpreter_is_refused(self):
        why = vg.check(_bash(f"cd {self.stage} && python3 -c \"open('TASKS.md','w')\""), self.wt, self.scratch, self.report)
        self.assertNotEqual(why, "")
        self.assertIn(vibe_deny.RETRY_MARK, why)

    def test_a_cd_to_the_stage_dir_then_a_read_is_allowed(self):
        self.assertEqual(vg.check(_bash(f"cd {self.stage} && cat TASKS.md"), self.wt, self.scratch, self.report), "")

    def test_a_relative_write_word_inside_the_worktree_is_allowed(self):
        self.assertEqual(vg.check(_bash("tee out.md"), self.wt, self.scratch, self.report), "")

    def test_a_sed_in_place_refusal_names_the_file_not_the_script(self):
        why = vg.check(_bash("cat a | sed -i s/a/b/ TASKS.md"), self.wt, self.scratch, self.report)
        self.assertIn("`sed TASKS.md`", why)
        self.assertIn(vibe_deny.RETRY_MARK, why)

    def test_a_cd_outside_the_stage_dir_is_refused_even_with_a_report(self):
        self.assertNotEqual(vg.check(_bash(f"cd {os.path.dirname(self.stage)} && ls"), self.wt, self.scratch, self.report), "")


class RefusalHintTests(unittest.TestCase):
    """Each refusal kind ends with its allowed alternative after RETRY_MARK, so the model does not retry in another form."""

    def setUp(self):
        self.wt = tracked_mkdtemp(prefix="wt-")
        self.scratch = tracked_mkdtemp(prefix="scratch-")

    def _refusal(self, cmd):
        why = vg.check(_bash(cmd), self.wt, self.scratch)
        self.assertNotEqual(why, "", cmd)
        return why

    def _assert_alternative(self, why, alternative):
        _, found, example = why.partition(vibe_deny.RETRY_MARK)
        self.assertTrue(found, why)
        self.assertTrue(example.startswith("Example: "), why)
        self.assertIn(alternative, example, why)

    def test_a_recursive_grep_is_refused_with_a_grep_example(self):
        self._assert_alternative(self._refusal("grep -r needle /etc"), "grep -n needle")

    def test_a_cd_out_of_the_worktree_is_refused_with_an_ls_example(self):
        self._assert_alternative(self._refusal("cd /etc && ls"), "ls ")

    def test_a_redirect_outside_the_worktree_is_refused_with_a_printf_example(self):
        self._assert_alternative(self._refusal("printf x > /etc/x"), "printf x >")

    def test_an_unwrapped_test_run_is_refused_with_the_cs_qrun_form(self):
        self._assert_alternative(self._refusal("pytest -q tests"), "cs-qrun -- pytest -q tests")

    def test_a_git_commit_is_refused_with_the_wt_commit_helper(self):
        self._assert_alternative(self._refusal('git commit -m "x"'), "wt.py commit")


if __name__ == "__main__":
    unittest.main()
