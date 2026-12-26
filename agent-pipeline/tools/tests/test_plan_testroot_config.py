"""plan_testroot.check_front_config: a front-end Test: line (vitest or jest) runs from the repo root, which holds no config of its runner, while a folder above the named test file holds one."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import plan_check, plan_check_stage, plan_testroot
from pipeline.configuration import TEST_CONFIG_PREFIX
from pipeline.plan_problem import ERROR, Problem


class FrontConfigTest(unittest.TestCase):
    """A temp repo with no pipeline.json and no claude-safe files: the check reads only the repo tree."""

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.repo = td.name
        self.d = os.path.join(self.repo, ".work", "s")
        os.makedirs(self.d)

    def touch(self, rel, text=""):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    def check(self, test_line):
        with open(os.path.join(self.d, "task-1.md"), "w", encoding="utf-8") as f:
            f.write(f"Predicted paths: a.ts\nTest: {test_line}\n")
        return plan_testroot.check_front_config(self.d, "task-1", self.repo)

    def test_config_only_in_a_folder_above_the_test_file_is_an_error_naming_it(self):
        self.touch("web/vitest.config.ts")
        got = self.check("npx vitest run web/tests/foo.test.ts")
        self.assertEqual(len(got), 1, got)
        self.assertTrue(got[0].startswith("test-config:"), got)
        self.assertIn("`web`", got[0])
        self.assertIn("--config", got[0])
        self.assertIn("run from", got[0])
        problem = Problem.parse(got[0])
        self.assertEqual((problem.kind, problem.level), ("test-config", ERROR))
        self.assertEqual(plan_check.errors_of(got), got)

    def test_cs_qrun_prefix_is_still_checked(self):
        self.touch("web/vitest.config.ts")
        got = self.check("cs-qrun -- npx vitest run web/tests/foo.test.ts")
        self.assertEqual(len(got), 1, got)

    def test_runner_behind_timeout_is_checked(self):  # timeout's flags, their values and the duration are skipped
        self.touch("web/vitest.config.ts")
        for line in ("timeout 300 npx vitest run web/tests/foo.test.ts", "timeout -k 5 300 npx vitest run web/tests/foo.test.ts"):
            with self.subTest(line=line):
                self.assertEqual(len(self.check(line)), 1, line)

    def test_runner_behind_a_wrapper_flag_with_a_value_is_checked(self):  # env -u, npx -p and node -r take a value
        self.touch("web/vitest.config.ts")
        for line in (
            "env -u CI npx vitest run web/tests/foo.test.ts",
            "npx -p @scope/tool vitest run web/tests/foo.test.ts",
            "node -r ts-node/register node_modules/.bin/vitest run web/tests/foo.test.ts",
        ):
            with self.subTest(line=line):
                self.assertEqual(len(self.check(line)), 1, line)

    def test_shell_c_string_with_a_runner_is_checked(self):
        self.touch("web/vitest.config.ts")
        got = self.check("cs-qrun -- bash -c 'npx vitest run web/tests/foo.test.ts'")
        self.assertEqual(len(got), 1, got)

    def test_config_flag_inside_a_shell_c_string_passes(self):
        self.touch("web/vitest.config.ts")
        self.assertEqual(self.check("cs-qrun -- bash -c 'npx vitest run --config web/vitest.config.ts web/tests/foo.test.ts'"), [])

    def test_runner_name_echoed_in_a_shell_c_string_runs_no_runner(self):
        self.touch("web/vitest.config.ts")
        self.assertEqual(self.check("cs-qrun -- bash -c 'echo vitest web/tests/foo.test.ts'"), [])

    def test_cd_inside_a_shell_c_string_passes(self):
        self.touch("web/vitest.config.ts")
        self.assertEqual(self.check("cs-qrun -- bash -c 'cd web && npx vitest run web/tests/foo.test.ts'"), [])

    def test_unclosed_quote_in_a_shell_c_string_gives_no_runner(self):
        self.touch("web/vitest.config.ts")
        self.assertEqual(self.check('cs-qrun -- bash -c "npx vitest \'web/tests/foo.test.ts"'), [])

    def test_jest_config_in_a_folder_above_is_an_error(self):
        self.touch("web/jest.config.js")
        self.assertEqual(len(self.check("npx jest web/tests/foo.test.js")), 1)

    def test_config_of_the_other_runner_is_no_match(self):
        self.touch("web/jest.config.js")
        self.assertEqual(self.check("npx vitest run web/tests/foo.test.ts"), [])

    def test_root_config_passes(self):
        self.touch("web/vitest.config.ts")
        self.touch("vitest.config.ts")
        self.assertEqual(self.check("npx vitest run web/tests/foo.test.ts"), [])

    def test_runner_with_no_config_anywhere_passes(self):
        self.assertEqual(self.check("npx vitest run web/tests/foo.test.ts"), [])

    def test_config_flag_passes(self):
        self.touch("web/vitest.config.ts")
        self.assertEqual(self.check("npx vitest run --config web/vitest.config.ts web/tests/foo.test.ts"), [])
        self.assertEqual(self.check("npx vitest run --config=web/vitest.config.ts web/tests/foo.test.ts"), [])
        self.assertEqual(self.check("npx jest -c web/jest.config.js web/tests/foo.test.ts"), [])

    def test_root_and_dir_flags_pass(self):
        self.touch("web/vitest.config.ts")
        self.assertEqual(self.check("npx vitest run --root web web/tests/foo.test.ts"), [])
        self.assertEqual(self.check("npx vitest run --dir web/tests web/tests/foo.test.ts"), [])

    def test_environment_flag_passes(self):
        self.touch("web/vitest.config.ts")
        self.assertEqual(self.check("VITEST_ROOT=web npx vitest run web/tests/foo.test.ts"), [])

    def test_no_named_test_file_is_no_error(self):
        self.touch("web/vitest.config.ts")
        self.assertEqual(self.check("npx vitest run"), [])

    def test_line_that_runs_no_front_end_runner_is_no_error(self):
        self.touch("web/vitest.config.ts")
        self.assertEqual(self.check("scripts/dev.sh test web/tests/test_x.py"), [])

    def test_package_script_running_the_runner_is_checked(self):
        self.touch("web/vitest.config.ts")
        self.touch("package.json", json.dumps({"scripts": {"test:web": "vitest run"}}))
        got = self.check("npm run test:web -- web/tests/foo.test.ts")
        self.assertEqual(len(got), 1, got)
        self.assertIn("`web`", got[0])

    def test_package_script_without_a_runner_is_no_error(self):
        self.touch("web/vitest.config.ts")
        self.touch("package.json", json.dumps({"scripts": {"lint": "eslint ."}}))
        self.assertEqual(self.check("npm run lint -- web/tests/foo.test.ts"), [])

    def test_flag_inside_a_package_script_passes(self):
        self.touch("web/vitest.config.ts")
        for script in ("vitest run --config web/vitest.config.ts", "vitest run --root web", "vitest run --dir web/tests"):
            self.touch("package.json", json.dumps({"scripts": {"t": script}}))
            self.assertEqual(self.check("npm run t -- web/tests/foo.test.ts"), [], script)

    def test_cd_inside_a_package_script_passes(self):
        self.touch("web/vitest.config.ts")
        self.touch("package.json", json.dumps({"scripts": {"t": "cd web && vitest run"}}))
        self.assertEqual(self.check("npm run t -- web/tests/foo.test.ts"), [])

    def test_part_after_cd_is_not_checked(self):
        self.touch("web/vitest.config.ts")
        self.assertEqual(self.check("cd docs && npx vitest run web/tests/foo.test.ts"), [])

    def test_part_before_cd_is_checked(self):
        self.touch("web/vitest.config.ts")
        self.assertEqual(len(self.check("npx vitest run web/tests/foo.test.ts && cd docs")), 1)

    def test_dev_null_redirect_is_no_path(self):
        self.touch("web/vitest.config.ts")
        self.assertEqual(self.check("npx vitest run > /dev/null"), [])

    def test_absolute_and_outside_paths_are_no_folder_walk(self):
        self.touch("web/vitest.config.ts")
        self.assertEqual(self.check("npx vitest run /abs/a.test.ts"), [])
        self.assertEqual(self.check("npx vitest run ../web/tests/foo.test.ts"), [])

    def test_runner_binary_path_is_checked(self):
        self.touch("web/vitest.config.ts")
        self.assertEqual(len(self.check("node_modules/.bin/vitest run web/tests/foo.test.ts")), 1)

    def test_root_vite_config_is_a_vitest_config(self):
        self.touch("vite.config.ts")
        self.touch("web/vitest.config.ts")
        self.assertEqual(self.check("npx vitest run web/tests/foo.test.ts"), [])

    def test_vite_config_above_the_test_file_is_an_error(self):
        self.touch("web/vite.config.ts")
        got = self.check("npx vitest run web/tests/foo.test.ts")
        self.assertEqual(len(got), 1, got)
        self.assertIn("`web`", got[0])

    def test_runner_name_as_an_argument_runs_no_runner(self):
        self.touch("web/vitest.config.ts")
        self.touch("package.json", json.dumps({"scripts": {"t": "grep -q vitest web/package.json"}}))
        self.assertEqual(self.check("grep -q vitest web/package.json"), [])
        self.assertEqual(self.check("npm run t -- web/tests/foo.test.ts"), [])

    def test_wrapped_runner_is_checked(self):
        self.touch("web/vitest.config.ts")
        for line in (
            "CI=1 vitest run web/tests/foo.test.ts",
            "pnpm exec vitest run web/tests/foo.test.ts",
            "yarn vitest run web/tests/foo.test.ts",
            "npx --yes vitest run web/tests/foo.test.ts",
            "cs-qrun --timeout 60 -- vitest run web/tests/foo.test.ts",
        ):
            with self.subTest(line=line):
                self.assertEqual(len(self.check(line)), 1, line)

    def test_jest_key_in_the_root_package_file_is_a_root_config(self):
        self.touch("package.json", json.dumps({"jest": {"testEnvironment": "jsdom"}}))
        self.touch("web/jest.config.js")
        self.assertEqual(self.check("npx jest web/tests/foo.test.js"), [])

    def test_redirect_target_and_option_value_are_no_test_file(self):
        self.touch("web/vitest.config.ts")
        for line in ("npx vitest run > web/out.log", "npx vitest run --outputFile web/report.json", "npx vitest run 2>web/err.log"):
            with self.subTest(line=line):
                self.assertEqual(self.check(line), [], line)

    def test_check_stage_mounts_the_front_config_check(self):
        self.touch("web/vitest.config.ts")
        os.makedirs(self.d, exist_ok=True)
        with open(os.path.join(self.d, "TASKS.md"), "w", encoding="utf-8") as f:
            f.write("## Tasks\n- [ ] task-1 stage - owner: haiku - review: wave W1, haiku\n")
        with open(os.path.join(self.d, "task-1.md"), "w", encoding="utf-8") as f:
            f.write("# task-1\nPredicted paths: a.ts\nTest: npx vitest run web/tests/foo.test.ts\n")
        probs = plan_check_stage.check_stage(self.d, repo=self.repo)[1]
        self.assertTrue(any(p.startswith(TEST_CONFIG_PREFIX) and " task-1:" in p for p in probs), probs)


if __name__ == "__main__":
    unittest.main()
