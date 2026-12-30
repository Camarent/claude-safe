"""The plan, brief and PR steps on projects that are not in Python: test names, test files, lock files, settings and texts of any language."""

import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import plan_context
from pipeline import (
    acceptance_skips,
    briefs_notes,
    changed_select,
    dev_fix,
    early_plan_recheck,
    lock_files,
    plan_entries,
    plan_marker_select,
    pr_dep_fix,
    prepare_repo,
)
from pipeline.configuration import AGENTS_DIR, DONE_PATH_EXTS, MISSING_ENV_RES, project
from search import leads_docs
from tests.support.tmpdirs import tracked_mkdtemp

PNPM = "lockfileVersion: '9.0'\n\npackages:\n\n  '@babel/core@7.24.0':\n    resolution: {integrity: x}\n\n  foo@1.0.0(bar@2.0.0):\n    resolution: {integrity: y}\n\nsnapshots:\n\n  foo@9.9.9: {}\n"
YARN = '# yarn lockfile v1\n\n"@babel/core@^7.0.0", "@babel/core@^7.1.0":\n  version "7.24.0"\n\nshort@npm:foo@^1.0.0:\n  version "1.0.0"\n'
BERRY = '__metadata:\n  version: 8\n\n"foo@npm:^1.0.0":\n  version: 1.0.0\n  resolution: "foo@npm:1.0.0"\n'
GO_MOD = "module m\n\nrequire github.com/a/one v1.2.3\n\nrequire (\n\tgithub.com/b/two v0.4.0 // indirect\n\tgithub.com/c/three v1.0.0\n)\n\nreplace github.com/c/three => ../three\n"


class Folder(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()

    def write(self, path, text):
        full = Path(self.d, path)
        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(text, encoding="utf-8")


class DoneLineTest(unittest.TestCase):
    def test_a_test_name_of_any_style_is_no_design_detail(self):  # A4
        for name in ("rejects_empty_input", "rejectsEmptyInput"):
            for line in (f"test {name} passes", f"the test named {name} passes", f"the {name} test passes", f"test `{name}` passes"):
                with self.subTest(line):
                    self.assertEqual(plan_entries.done_design_problems("task-1", f"Done: {line}\n", ""), [])

    def test_a_design_detail_is_still_found_and_told_how_to_write_a_test_name(self):
        found = plan_entries.done_design_problems("task-1", "Done: the reader calls parse_rows for the file\n", "")
        self.assertEqual(len(found), 1)
        self.assertIn("test `name`", found[0])
        self.assertEqual(len(plan_entries.done_design_problems("task-1", "Done: the tests cover parse_rows and more\n", "")), 1)


class ChangedPlanTest(unittest.TestCase):
    def test_a_test_file_or_package_named_only_on_the_test_line_touches_the_task(self):  # A9
        for line, path in (
            ("npx vitest run src/a.test.ts", "src/a.test.ts"),
            ("go test ./a/", "a/a_test.go"),
            ("cargo test --test store", "tests/store.rs"),
            ("go test a/a_test.go", "a/a_test.go"),
        ):
            with self.subTest(line):
                text = f"Predicted paths: lib/x\nTest: {line}\n"
                self.assertTrue(early_plan_recheck._touched(text, [path]))
                self.assertFalse(early_plan_recheck._touched(text, ["other/b_test.go", "other/b.test.ts"]))


class SkippedPhaseTest(Folder):
    def test_a_check_of_the_skipped_phase_is_out_of_scope_for_any_runner(self):  # A10
        self.write("scripts/run.mjs", "x")
        self.write("api/api_test.go", "package api\n")
        phases = [acceptance_skips.SkippedPhase("05-new", "", frozenset({"tests/new.test.mjs", "internal/foo/foo_test.go", "tests/newmod.rs"}))]
        for cmd in ("node scripts/run.mjs tests/new.test.mjs", "go test ./internal/foo/", "cargo test --test newmod"):
            self.assertIsNotNone(acceptance_skips._missing_for(cmd, phases, self.d), cmd)
        for cmd in ("go test ./api/", "go test ./...", "go test ./api/ ./internal/foo/", "node scripts/run.mjs"):
            self.assertIsNone(acceptance_skips._missing_for(cmd, phases, self.d), cmd)


class LockFileTest(unittest.TestCase):
    def test_each_lock_file_gives_its_installed_versions(self):  # A11
        self.assertEqual(lock_files.pnpm_lock(PNPM), {"@babel/core": ["7.24.0"], "foo": ["1.0.0"]})
        self.assertEqual(
            lock_files.pnpm_lock("lockfileVersion: 5.4\n\npackages:\n\n  /@babel/core/7.0.0_react@17.0.2:\n    dev: true\n"), {"@babel/core": ["7.0.0"]}
        )
        self.assertEqual(lock_files.yarn_lock(YARN), {"@babel/core": ["7.24.0"], "foo": ["1.0.0"]})
        self.assertEqual(lock_files.yarn_lock(BERRY)["foo"], ["1.0.0"])
        self.assertEqual(lock_files.go_mod(GO_MOD)["github.com/b/two"], ["0.4.0"])
        self.assertIn(lock_files.REPLACED, lock_files.go_mod(GO_MOD)["github.com/c/three"])
        self.assertEqual(lock_files.go_sum("a.b/c v1.0.0 h1:x\na.b/c v1.0.0/go.mod h1:y\na.b/c v0.9.0/go.mod h1:z\n"), {"a.b/c": ["1.0.0"]})
        self.assertEqual(lock_files.cargo_lock('[[package]]\nname = "serde_json"\nversion = "1.0.1"\n'), {"serde_json": ["1.0.1"]})

    def on_base(self, path, text, package):
        with mock.patch.object(pr_dep_fix.pr_base, "git", return_value=mock.Mock(returncode=0, stdout=text)):
            return pr_dep_fix.vulnerable_on_base("/r", "base", path, package, [("< 2.0.0", "2.0.0")])

    def test_an_alert_the_base_has_is_known_and_a_replaced_module_fails_closed(self):
        self.assertTrue(self.on_base("go.mod", GO_MOD, "github.com/a/one"))
        self.assertTrue(self.on_base("web/pnpm-lock.yaml", PNPM, "foo"))
        self.assertFalse(self.on_base("go.mod", GO_MOD, "github.com/c/three"))
        self.assertFalse(self.on_base("go.mod", GO_MOD, "github.com/not/there"))


class BrowserTest(Folder):
    def test_a_playwright_line_without_the_build_is_reported(self):  # A12
        self.write("e2e/a.spec.ts", "import { test } from '@playwright/test';\n")
        for line in ("npx playwright test", "npm run e2e -- e2e/a.spec.ts"):
            self.write("task-1.md", f"Test: {line}\n")
            self.assertEqual(len(plan_marker_select.check_browser_marker(self.d, "task-1", self.d, "npm run build")), 1, line)
            self.write("task-1.md", f"Test: npm run build && {line}\n")
            self.assertEqual(plan_marker_select.check_browser_marker(self.d, "task-1", self.d, "npm run build"), [])


class DevFixTest(unittest.TestCase):
    def fix(self, cmd, files, result=(True, "")):
        with (
            mock.patch.object(dev_fix, "project", return_value={dev_fix.DEV_FIX_CMD_KEY: cmd}),
            mock.patch.object(dev_fix, "changed_files", return_value=files),
            mock.patch.object(dev_fix.worktree_check, "run_check", return_value=result) as ran,
        ):
            return dev_fix.autofix("/a", "/wt"), [c.args[0] for c in ran.call_args_list]

    def test_a_tool_gets_only_the_extensions_the_setting_names(self):  # A14
        self.assertEqual(self.fix("gofmt -w {files:go}", ["README.md", "a.go"]), ("", ["gofmt -w a.go"]))
        self.assertEqual(self.fix("gofmt -w {files:go}", ["README.md"]), ("", []))
        chain = "gofmt -w {files:go} && prettier -w {files:ts,css}"
        self.assertEqual(self.fix(chain, ["a.ts", "b.css"]), ("", ["prettier -w a.ts b.css"]))

    def test_a_red_run_on_every_file_says_how_to_narrow_it(self):
        self.assertIn("{files:<ext>", self.fix("gofmt -w {files}", ["README.md"], (False, "expected 'package'"))[0])


class TextAndSettingTest(Folder):
    def test_the_defaults_name_no_script_or_folder_of_one_project(self):  # B4, B8
        cfg = project(self.d)
        for key in ("docs_links_cmd", "dev_gate_full_cmds", "preflight_solo_rerun", "db_fixture_notice", "affected_source_root"):
            self.assertNotRegex(str(cfg[key]), r"scripts/dev\.sh|agent-pipeline", key)

    def test_the_dev_brief_names_the_source_root_of_the_project(self):  # B4
        self.write("pipeline.json", '{"affected_source_root": "lib"}')
        self.write("task-1.md", "Affected tests: src/a.test.ts\n")
        self.assertIn("--root lib ", briefs_notes.affected_note(os.path.join(self.d, "task-1.md"), briefs_notes.AFFECTED_DEV, self.d))

    def test_an_affected_test_of_another_language_is_kept(self):  # B4
        self.write("src/a.test.ts", "x")
        self.assertEqual(changed_select.affected_file(self.d, "`src/a.test.ts`"), "src/a.test.ts")

    def test_outlines_groups_and_done_paths_know_every_source_language(self):  # A15, B11
        for ext in ("tsx", "jsx", "mjs", "cpp", "h", "go", "rs"):
            self.assertIn(f".{ext}", plan_context.OUTLINE_EXTS)
            self.assertEqual(leads_docs.group_of(f"src/a.{ext}"), "code")
            self.assertIn(ext, DONE_PATH_EXTS)

    def test_a_cmake_repo_gets_ignore_lines_for_its_build(self):  # A16
        self.write("CMakeLists.txt", "project(x)\n")
        self.assertIn("build/", prepare_repo._lang_ignores(self.d))

    def test_a_missing_variable_is_read_from_any_wording(self):  # A17
        for text in ("panic: STORE_DB_URL must be set", "ReferenceError: STORE_DB_URL is not defined", "STORE_DB_URL environment variable is required"):
            self.assertEqual({m[1] for rx in MISSING_ENV_RES for m in rx.finditer(text)}, {"STORE_DB_URL"}, text)

    def test_the_agent_files_name_no_script_of_one_project(self):  # B10
        for name in ("dev", "fixer", "architect"):
            text = Path(AGENTS_DIR, f"{name}.md").read_text(encoding="utf-8")
            self.assertNotRegex(text, r"scripts/dev\.sh|--root agent-pipeline", name)
        self.assertIn("deadcode", Path(AGENTS_DIR, "arch-auditor.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
