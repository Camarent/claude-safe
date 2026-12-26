"""Acceptance step: checklist parsing and plan_check rules, run() in a throwaway git repo with a fake runner, worktree cleanup, step order."""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import acceptance, worktree_setup
from pipeline.configuration import ACCEPTANCE_FILE, DONE, FAIL, METRICS_LOG, PASS_WITH_MANUAL, SCRIPT, WORK_DIR, work_branch
from pipeline.plan_files import acceptance_items
from pipeline.plan_rules_done import acceptance_problems
from pipeline.verdicts import verdict
from tests.support.acceptance import PLAN, make_repo, worktrees
from tests.support.gitrepo import git
from tests.support.project import dry_run, make_project


class RulesTest(unittest.TestCase):
    def test_items_strip_backticks_and_expected_result(self):
        self.assertEqual(acceptance_items(PLAN), [("cmd:", "true"), ("cmd:", "false"), ("eyes:", "looks right")])

    def test_bad_lines(self):
        txt = "## Acceptance checklist\n- do it\n- cmd: cd x\n- cmd: a && b\n- cmd: FOO=1 run\n- cmd:\n- cmd: ls /srv/user/workspace/x\n- cmd: ok\n"
        probs = acceptance_problems(txt, "/srv/user/workspace")
        self.assertEqual(len(probs), 7, probs)  # `ls /srv/...` is both a main-checkout path and path-only

    def test_good_lines(self):
        self.assertEqual(acceptance_problems(PLAN), [])

    def test_checklist_file_neither_in_repo_nor_planned_is_reported(self):
        with tempfile.TemporaryDirectory() as repo:
            os.makedirs(os.path.join(repo, "src"))
            open(os.path.join(repo, "src", "app.py"), "w", encoding="utf-8").close()
            gone = "## Acceptance checklist\n- cmd: python3 -I src/gone.py\n"
            self.assertEqual(len(acceptance_problems(gone, repo)), 1)
            self.assertEqual(acceptance_problems(gone, repo, produced=("src/gone.py",)), [])
            self.assertEqual(acceptance_problems("## Acceptance checklist\n- cmd: python3 -I src/app.py\n", repo), [])
            self.assertEqual(len(acceptance_problems("## Acceptance checklist\n- eyes: src/gone.py shows the banner\n", repo)), 1)

    def test_prose_cmd_is_rejected(self):
        for prose in (
            "the suite passes with no failures",
            "All tests are green.",
            "Output should contain the files",
            "Verify the page loads",
            "Check that the build works",
            "The tests pass",
        ):
            probs = acceptance_problems(f"## Acceptance checklist\n- cmd: {prose}\n")
            self.assertEqual(len(probs), 1, (prose, probs))
            self.assertIn("sentence", probs[0])

    def test_real_commands_are_not_prose(self):
        # the verdict never depends on the host PATH
        with mock.patch.dict(os.environ, {"PATH": ""}):
            empty_path = self._commands()
        normal = self._commands()
        self.assertEqual([cmd for cmd, probs in normal.items() if probs], [])
        self.assertEqual(empty_path, normal)

    def _commands(self):
        """Return {cmd: problems} for each real command line; no assert here, the test body decides."""
        cmds = (
            "ls -la",
            "unknowntool run all",
            "python3 -I tools/check.py --all",
            "Rscript x",
            "Test-Path x",
            "Make Foo",
            "dotnet test the project",
            "npm run test all",
            "echo done",
            "xyzzy has passed",
        )
        return {cmd: acceptance_problems(f"## Acceptance checklist\n- cmd: {cmd}\n") for cmd in cmds}


class RunTest(unittest.TestCase):
    def test_pass_fail_manual_and_cleanup(self):
        d = make_repo(PLAN)
        seen = []

        def runner(cmd, cwd, timeout):
            seen.append((cmd, os.path.exists(cwd)))
            return (0, "ok") if cmd == "true" else (1, "boom\nline2")

        v, text = acceptance.run(d, "f", "f", runner)
        self.assertEqual(v, FAIL)
        self.assertEqual([c for c, _ in seen], ["true", "false"])
        self.assertTrue(all(e for _, e in seen))
        self.assertEqual(len(worktrees(d)), 1)
        self.assertIn("MANUAL", text)
        md = open(os.path.join(d, ".work", "f", ACCEPTANCE_FILE)).read()
        self.assertIn("FAIL exit 1: `false`", md)
        self.assertIn("PASS exit 0: `true`", md)

    def test_runner_exception_still_removes_worktree(self):
        d = make_repo(PLAN)

        def runner(cmd, cwd, timeout):
            raise RuntimeError("x")

        with self.assertRaises(RuntimeError):
            acceptance.run(d, "f", "f", runner)
        self.assertEqual(len(worktrees(d)), 1)

    def test_all_pass_is_done_and_missing_branch_fails(self):
        d = make_repo("## Acceptance checklist\n- cmd: true\n")
        self.assertEqual(acceptance.run(d, "f", "f", lambda c, w, t: (0, ""))[0], DONE)
        self.assertEqual(acceptance.run(d, "f", "nope", lambda c, w, t: (0, ""))[0], FAIL)
        self.assertEqual(len(worktrees(d)), 1)

    def test_passed_with_manual_items_left_for_the_lead(self):
        d = make_repo("## Acceptance checklist\n- cmd: true\n- eyes: looks right\n")
        v, text = acceptance.run(d, "f", "f", lambda c, w, t: (0, ""))
        self.assertEqual(v, PASS_WITH_MANUAL)
        self.assertIn("1 MANUAL item(s) for the lead", text)

    def test_failed_automatic_check_with_manual_items_is_fail(self):
        d = make_repo(PLAN)
        self.assertEqual(acceptance.run(d, "f", "f", lambda c, w, t: (1, "boom"))[0], FAIL)

    def test_reviewed_manual_items_are_done_not_pass_with_manual(self):
        d = make_repo("## Acceptance checklist\n- cmd: true\n- eyes: looks right\n")
        v, _ = acceptance.run(d, "f", "f", lambda c, w, t: (0, ""), reviewer=lambda brief: "MANUAL 1: PASS - ok")
        self.assertEqual(v, DONE)

    def test_missing_manual_line_is_asked_again_once_for_those_items_only(self):
        d = make_repo("## Acceptance checklist\n- cmd: true\n- eyes: first\n- eyes: second\n")
        briefs = []

        def reviewer(brief):
            briefs.append(brief)
            return "MANUAL 1: PASS - ok" if len(briefs) == 1 else ""

        v, _ = acceptance.run(d, "f", "f", lambda c, w, t: (0, ""), reviewer=reviewer)
        self.assertEqual(len(briefs), 2)
        self.assertIn("2. second", briefs[1])
        self.assertNotIn("1. first", briefs[1])
        self.assertEqual(v, FAIL)

    def test_retry_that_fills_the_gap_passes(self):
        d = make_repo("## Acceptance checklist\n- cmd: true\n- eyes: looks right\n")
        replies = iter(["", "MANUAL 1: PASS - ok"])
        calls = []

        def reviewer(brief):
            calls.append(brief)
            return next(replies)

        v, _ = acceptance.run(d, "f", "f", lambda c, w, t: (0, ""), reviewer=reviewer)
        self.assertEqual(len(calls), 2)
        self.assertEqual(v, DONE)

    def test_full_reply_does_not_trigger_a_second_call(self):
        d = make_repo("## Acceptance checklist\n- cmd: true\n- eyes: looks right\n")
        calls = []

        def reviewer(brief):
            calls.append(brief)
            return "MANUAL 1: PASS - ok"

        acceptance.run(d, "f", "f", lambda c, w, t: (0, ""), reviewer=reviewer)
        self.assertEqual(len(calls), 1)

    def test_script_role_accepts_pass_with_manual(self):
        self.assertEqual(verdict(SCRIPT, f"VERDICT: {PASS_WITH_MANUAL}\nall automatic checks passed"), (PASS_WITH_MANUAL, "report line"))
        self.assertEqual(verdict(SCRIPT, "VERDICT: PASS\nx")[0], FAIL)

    def test_seed_build_artifacts_are_copied_into_the_checkout(self):
        d = make_repo("## Acceptance checklist\n- cmd: seeded\n")
        os.makedirs(os.path.join(d, "target"))
        with open(os.path.join(d, "target", "a.bin"), "w") as f:
            f.write("b")
        seen = []

        def runner(cmd, cwd, timeout):
            seen.append(os.path.isfile(os.path.join(cwd, "target", "a.bin")))
            return 0, ""

        with mock.patch.object(acceptance, "project", return_value={"seed_build": ["target/a.bin"]}):
            self.assertEqual(acceptance.run(d, "f", "f", runner)[0], DONE)
        self.assertEqual(seen, [True])

    def test_acceptance_prep_runs_first_and_a_failing_prep_fails(self):
        d = make_repo("## Acceptance checklist\n- cmd: main\n")
        seen = []

        def runner(cmd, cwd, timeout):
            seen.append(cmd)
            return (1, "no build") if cmd == "prep" else (0, "")

        with mock.patch.object(acceptance, "project", return_value={"acceptance_prep": ["prep"]}):
            v, text = acceptance.run(d, "f", "f", runner)
        self.assertEqual(seen, ["prep", "main"])
        self.assertEqual(v, FAIL)
        self.assertIn("FAIL exit 1: `prep`", text)

    def test_worktree_setup_runs_in_the_worktree_before_the_first_prep_command(self):
        d = make_repo("## Acceptance checklist\n- cmd: main\n")
        calls = []

        def setup(a_dir, stage, task, root, cfg, keep=False):
            calls.append(("setup", root))

        def runner(cmd, cwd, timeout):
            calls.append((cmd, cwd))
            return 0, ""

        with (
            mock.patch.object(acceptance, "project", return_value={"acceptance_prep": ["prep"]}),
            mock.patch.object(worktree_setup, "_run_setup", side_effect=setup),
        ):
            self.assertEqual(acceptance.run(d, "f", "f", runner)[0], DONE)
        self.assertEqual([c for c, _ in calls], ["setup", "prep", "main"])
        root = calls[0][1]
        self.assertNotEqual(root, d)
        self.assertEqual([p for _, p in calls[1:]], [root, root])
        self.assertEqual(len(worktrees(d)), 1)

    def test_worktree_setup_failure_fails_the_step_and_still_removes_the_worktree(self):
        d = make_repo("## Acceptance checklist\n- cmd: main\n")
        seen = []

        def setup(a_dir, stage, task, root, cfg, keep=False):
            raise RuntimeError("worktree_setup `false` failed")

        def runner(cmd, cwd, timeout):
            seen.append(cmd)
            return 0, ""

        with mock.patch.object(worktree_setup, "_run_setup", side_effect=setup):
            v, text = acceptance.run(d, "f", "f", runner)
        self.assertEqual(v, FAIL)
        self.assertIn("worktree_setup `false` failed", text)
        self.assertEqual(seen, [])
        self.assertEqual(len(worktrees(d)), 1)

    def test_no_worktree_setup_or_requirements_adds_no_setup_step(self):
        d = make_repo("## Acceptance checklist\n- cmd: main\n")
        seen = []

        def runner(cmd, cwd, timeout):
            seen.append(cmd)
            return 0, ""

        self.assertEqual(acceptance.run(d, "f", "f", runner)[0], DONE)
        self.assertEqual(seen, ["main"])
        self.assertFalse(os.path.exists(os.path.join(d, WORK_DIR, "f", METRICS_LOG)))

    def test_nested_repo_with_the_branch_is_checked_out_and_removed(self):
        d = make_repo("## Acceptance checklist\n- cmd: nested\n")
        sub = os.path.join(d, "workspace", "course")
        os.makedirs(sub)
        git(sub, "init", "-q")
        with open(os.path.join(sub, "c.txt"), "w") as f:
            f.write("c")
        git(sub, "add", "c.txt")
        git(sub, "commit", "-qm", "init")
        git(sub, "branch", work_branch({}, "f"))
        seen = []

        def runner(cmd, cwd, timeout):
            seen.append(os.path.isfile(os.path.join(cwd, "workspace", "course", "c.txt")))
            return 0, ""

        self.assertEqual(acceptance.run(d, "f", "f", runner)[0], DONE)
        self.assertEqual(seen, [True])
        self.assertEqual(len(worktrees(d)), 1)
        self.assertEqual(len(worktrees(sub)), 1)

    def test_nested_repo_without_the_branch_stays_absent(self):
        d = make_repo("## Acceptance checklist\n- cmd: nested\n")
        sub = os.path.join(d, "workspace", "course")
        os.makedirs(sub)
        git(sub, "init", "-q")
        with open(os.path.join(sub, "c.txt"), "w") as f:
            f.write("c")
        git(sub, "add", "c.txt")
        git(sub, "commit", "-qm", "init")
        seen = []
        acceptance.run(d, "f", "f", lambda c, w, t: seen.append(os.path.exists(os.path.join(w, "workspace", "course"))) or (0, ""))
        self.assertEqual(seen, [False])
        self.assertEqual(len(worktrees(sub)), 1)

    def test_private_course_is_linked_for_the_run_when_the_prefix_is_set(self):
        d = make_repo("## Acceptance checklist\n- cmd: nested\n")
        with open(os.path.join(d, "pipeline.json"), "w") as f:
            f.write('{"nested_repo_dir_prefix": "workspace/"}')
        with open(os.path.join(d, ".git", "info", "exclude"), "a") as f:
            f.write("workspace/*\n")  # a link stays only where git ignores it
        sub = os.path.join(d, "workspace", "course")
        os.makedirs(sub)
        git(sub, "init", "-q")
        seen = []
        acceptance.run(d, "f", "f", lambda c, w, t: seen.append(os.path.realpath(os.path.join(w, "workspace", "course"))) or (0, ""))
        self.assertEqual(seen, [os.path.realpath(sub)])
        self.assertTrue(os.path.isdir(sub))  # the main checkout's course stays


class SequenceTest(unittest.TestCase):
    def test_acceptance_sits_between_the_audits_and_the_merge(self):
        d = make_project("no-retro")
        os.makedirs(os.path.join(d, ".work", "s"), exist_ok=True)
        with open(os.path.join(d, ".work", "s", "Plan.md"), "w") as f:
            f.write(PLAN)
        _, steps, _ = dry_run(d)
        roles = [s[1] for s in steps]
        pos = [i for i, s in enumerate(steps) if "acceptance_step.py" in s[3]]
        self.assertEqual(len(pos), 1)
        self.assertGreater(pos[0], roles.index("tester"))
        self.assertGreater(pos[0], roles.index("arch-auditor"))

    def test_no_plan_no_step(self):
        _, steps, _ = dry_run(make_project("no-retro"))
        self.assertFalse(any("acceptance_step.py" in s[3] for s in steps))


if __name__ == "__main__":
    unittest.main()
