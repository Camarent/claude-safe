"""plan_affected_set: a Predicted path with a markup suffix lists each tracked test file that names it and holds a snapshot marker."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import affected, gitx, plan_affected_set
from pipeline.configuration.pipeline_src import PIPELINE_SRC_DIR
from tests.support.project import set_source_root
from tests.support.tmpdirs import tracked_mkdtemp

MARKUP = "web/templates/tile.html"
PY = "agent-pipeline/tools/pipeline/plan_widget.py"
IMPORTER = "from pipeline import plan_widget\n"
SNAPSHOT_TILE = "test('tile', () => {\n  expect(render('tile.html')).toMatchSnapshot();\n});\n"
SNAPSHOT_NAV = "test('nav', () => {\n  expect(render('nav.html')).toMatchSnapshot();\n});\n"
NAMES_TILE_NO_MARKER = "test('tile text', () => {\n  expect(render('tile.html')).toBe('<p>');\n});\n"
CHECK_TILE = "test('tile', () => {\n  expect(render('tile.html')).checkMarkup();\n});\n"
PLAIN = "def test_plain():\n    assert True\n"
TILE_SPEC = f"{PIPELINE_SRC_DIR}/tools/tests/tile.spec.js"
NAV_SPEC = f"{PIPELINE_SRC_DIR}/tools/tests/nav.spec.js"
WEB_SPEC = "web/tests/tile.spec.js"
OTHER_SPEC = "other/tests/tile.spec.js"
FLAT_RUNNER = {"affected_test_cmd": "scripts/dev.sh test {files}"}
# the script sits at its real depth in the vendored layout: its source root is agent-pipeline/tools
AFFECTED_SCRIPT = Path(__file__).resolve().parents[1] / "pipeline" / "affected.py"
SCRIPT_REL = Path(PIPELINE_SRC_DIR, "tools", "pipeline", "affected.py")


def git(repo, *args) -> None:
    """Run git ARGS in REPO; a failed git call stops the test."""
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True)


def write(repo, rel, text) -> None:
    """Write TEXT to REPO/REL, creating its folders."""
    full = Path(repo, rel)
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(text, encoding="utf-8")


class MarkupSnapshotTest(unittest.TestCase):
    def setUp(self):
        self.repo = tracked_mkdtemp()
        set_source_root(self.repo)
        git(self.repo, "init", "-q")
        write(self.repo, TILE_SPEC, SNAPSHOT_TILE)
        write(self.repo, NAV_SPEC, SNAPSHOT_NAV)
        write(self.repo, f"{PIPELINE_SRC_DIR}/tools/tests/tile.test.js", NAMES_TILE_NO_MARKER)
        self.track()

    def track(self):
        git(self.repo, "add", "-A")

    def test_markup_path_lists_the_snapshot_test_that_names_it(self):
        self.assertEqual(plan_affected_set.expected_tests(self.repo, [MARKUP]), [TILE_SPEC])

    def test_decoys_are_not_listed(self):
        listed = plan_affected_set.expected_tests(self.repo, [MARKUP])
        self.assertNotIn(NAV_SPEC, listed)
        self.assertNotIn(f"{PIPELINE_SRC_DIR}/tools/tests/tile.test.js", listed)

    def test_task_without_markup_path_gets_the_same_list_as_before(self):
        write(self.repo, f"{PIPELINE_SRC_DIR}/tools/tests/test_widget.py", IMPORTER + PLAIN)
        self.track()
        self.assertEqual(plan_affected_set.expected_tests(self.repo, [PY]), ["test_widget.py"])

    def test_project_markers_replace_the_default_markers(self):
        write(self.repo, f"{PIPELINE_SRC_DIR}/tools/tests/test_tile_check.js", CHECK_TILE)
        self.track()
        Path(self.repo, "pipeline.json").write_text(json.dumps({"snapshot_markers": ["checkMarkup"]}), encoding="utf-8")
        self.assertEqual(plan_affected_set.expected_tests(self.repo, [MARKUP]), [f"{PIPELINE_SRC_DIR}/tools/tests/test_tile_check.js"])


class WebSnapshotTest(unittest.TestCase):
    """A repo with no pipeline folder: the snapshot test sits in a web tests folder, found by the whole-repo default."""

    def setUp(self):
        self.repo = tracked_mkdtemp()
        set_source_root(self.repo)
        git(self.repo, "init", "-q")
        write(self.repo, MARKUP, "<p>tile</p>\n")
        write(self.repo, WEB_SPEC, SNAPSHOT_TILE)
        self.track()

    def track(self):
        git(self.repo, "add", "-A")

    def test_markup_path_lists_the_web_spec_outside_the_pipeline_tests(self):
        self.assertEqual(plan_affected_set.expected_tests(self.repo, [MARKUP]), [WEB_SPEC])

    def test_untracked_spec_is_not_listed(self):
        write(self.repo, "web/tests/untracked.spec.js", SNAPSHOT_TILE)
        self.assertEqual(plan_affected_set.expected_tests(self.repo, [MARKUP]), [WEB_SPEC])

    def test_tracked_spec_not_naming_the_template_is_not_listed(self):
        write(self.repo, "web/tests/nav.spec.js", SNAPSHOT_NAV)
        self.track()
        self.assertEqual(plan_affected_set.expected_tests(self.repo, [MARKUP]), [WEB_SPEC])

    def test_tracked_non_test_file_naming_the_template_is_not_listed(self):
        write(self.repo, "web/src/render.js", SNAPSHOT_TILE)
        self.track()
        self.assertEqual(plan_affected_set.expected_tests(self.repo, [MARKUP]), [WEB_SPEC])

    def test_affected_markup_roots_setting_limits_the_search(self):
        write(self.repo, OTHER_SPEC, SNAPSHOT_TILE)
        self.track()
        Path(self.repo, "pipeline.json").write_text(json.dumps({"affected_markup_roots": ["web"]}), encoding="utf-8")
        self.assertEqual(plan_affected_set.expected_tests(self.repo, [MARKUP]), [WEB_SPEC])


class FailedListingTest(unittest.TestCase):
    """A failed `git ls-files` is reported with git's message; a folder that is no work tree stays quiet."""

    def test_outside_repo_root_is_reported(self):
        repo = tracked_mkdtemp()
        git(repo, "init", "-q")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            listed = affected.tracked_tests(repo, ["web", "../shared"], gitx.run)
        self.assertEqual(listed, [])
        self.assertIn("git ls-files failed", err.getvalue())
        self.assertIn("../shared", err.getvalue())

    def test_folder_that_is_no_work_tree_is_quiet(self):
        folder = tracked_mkdtemp()
        ceiling = {"GIT_CEILING_DIRECTORIES": os.path.dirname(os.path.realpath(folder))}
        with mock.patch.dict(os.environ, ceiling), contextlib.redirect_stderr(io.StringIO()) as err:
            listed = affected.tracked_tests(folder, ["."], gitx.run)
        self.assertEqual(listed, [])
        self.assertEqual(err.getvalue(), "")


class InjectedRunnerTest(unittest.TestCase):
    """tracked_tests takes its git runner as a parameter: the listing is what the injected runner returns."""

    def test_tracked_tests_lists_what_the_injected_runner_returns(self):
        calls = []

        def fake_run(repo, *args):
            calls.append((repo, args))
            stdout = "web/tests/tile.spec.js\0web/tests/readme.md\0"
            return subprocess.CompletedProcess(args, 0, stdout=stdout, stderr="")

        listed = affected.tracked_tests("/fake/repo", ["web"], fake_run)
        self.assertEqual(listed, ["web/tests/tile.spec.js"])
        self.assertEqual(calls, [("/fake/repo", ("ls-files", "-z", "--", "web"))])


class FlatRunnerMarkupTest(unittest.TestCase):
    """A flat runner (affected_test_cmd runs ptest) reads only the flat tests folder: a markup spec outside it is neither expected nor accepted."""

    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.d = tracked_mkdtemp()
        git(self.repo, "init", "-q")
        write(self.repo, MARKUP, "<p>tile</p>\n")
        write(self.repo, WEB_SPEC, SNAPSHOT_TILE)
        write(self.repo, TILE_SPEC, SNAPSHOT_TILE)
        Path(self.repo, "pipeline.json").write_text(json.dumps(FLAT_RUNNER), encoding="utf-8")
        set_source_root(self.repo)
        git(self.repo, "add", "-A")

    def test_flat_runner_expects_only_the_flat_folder_spec(self):
        self.assertEqual(plan_affected_set.expected_tests(self.repo, [MARKUP]), [TILE_SPEC])

    def test_expected_list_passes_the_check(self):
        expected = ",".join(plan_affected_set.expected_tests(self.repo, [MARKUP]))
        Path(self.d, "task-1.md").write_text(f"Predicted paths: {MARKUP}\nAffected tests: {expected}\n", encoding="utf-8")
        self.assertEqual(plan_affected_set.check_affected_set(self.d, "task-1", self.repo), [])


class StandaloneScriptTest(unittest.TestCase):
    """affected.py run as a script in a repo with no pipeline package finds the same web spec."""

    def make_repo(self, config=None):
        repo = tracked_mkdtemp()
        git(repo, "init", "-q")
        write(repo, MARKUP, "<p>tile</p>\n")
        write(repo, WEB_SPEC, SNAPSHOT_TILE)
        if config is not None:
            Path(repo, "pipeline.json").write_text(json.dumps(config), encoding="utf-8")
        # The CLI resolves its tree from its own location and imports the pipeline package: copy the package at its real depth in the fixture repo.
        shutil.copytree(AFFECTED_SCRIPT.parent, Path(repo, SCRIPT_REL).parent, ignore=shutil.ignore_patterns("__pycache__"))
        return repo

    def run_script(self, repo):
        done = subprocess.run(
            [sys.executable, "-I", os.path.join(repo, SCRIPT_REL), "--root", os.path.join(repo, PIPELINE_SRC_DIR, "tools"), MARKUP],
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout.strip()

    def test_script_run_lists_the_web_spec_without_the_pipeline_package(self):
        repo = self.make_repo()
        git(repo, "add", "-A")
        self.assertEqual(self.run_script(repo), WEB_SPEC)

    def test_script_run_honours_the_affected_markup_roots_setting(self):
        repo = self.make_repo({"affected_markup_roots": ["web"]})
        write(repo, OTHER_SPEC, SNAPSHOT_TILE)
        git(repo, "add", "-A")
        self.assertEqual(self.run_script(repo), WEB_SPEC)

    def test_script_run_drops_the_web_spec_for_a_flat_runner(self):
        repo = self.make_repo(FLAT_RUNNER)
        git(repo, "add", "-A")
        self.assertEqual(self.run_script(repo), "")

    def test_script_run_survives_a_config_that_is_not_an_object(self):
        repo = self.make_repo([MARKUP])
        git(repo, "add", "-A")
        self.assertEqual(self.run_script(repo), WEB_SPEC)


class NonObjectConfigTest(unittest.TestCase):
    """A project config that is valid JSON but not an object is read as holding no key: no crash, the default applies."""

    def setUp(self):
        self.repo = tracked_mkdtemp()
        set_source_root(self.repo)

    def test_flat_runner_is_false_for_an_array_config(self):
        Path(self.repo, "pipeline.json").write_text(json.dumps([FLAT_RUNNER]), encoding="utf-8")
        self.assertFalse(affected._flat_runner(self.repo))

    def test_project_list_returns_the_default_for_an_array_config(self):
        Path(self.repo, "pipeline.json").write_text(json.dumps(["other"]), encoding="utf-8")
        self.assertEqual(affected._project_list(self.repo, affected.AFFECTED_MARKUP_ROOTS_KEY, ("web",)), ("web",))

    def test_object_config_holding_the_key_still_wins_over_an_array_local_config(self):
        Path(self.repo, "pipeline.local.json").write_text(json.dumps(["web"]), encoding="utf-8")
        Path(self.repo, "pipeline.json").write_text(json.dumps({affected.AFFECTED_MARKUP_ROOTS_KEY: ["other"]}), encoding="utf-8")
        self.assertEqual(affected._project_list(self.repo, affected.AFFECTED_MARKUP_ROOTS_KEY, ("web",)), ("other",))


if __name__ == "__main__":
    unittest.main()
