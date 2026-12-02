"""prepare_checks.release_problems: the `release` section of pipeline.json is checked and reported, never written."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import prepare_checks
from pipeline.configuration.release import RELEASE_WORKFLOW_DIR

PYPROJECT = '[project]\nname = "mypkg"\nversion = "1.2.3"\n'
PYPROJECT_PATTERN = r'^version = "(?P<version>[^"]+)"'


def _section(**overrides):
    section = {
        "version_files": [{"path": "pyproject.toml", "pattern": PYPROJECT_PATTERN, "count": 1}],
        "tag_pattern": "v{version}",
        "types": {"feat": "minor"},
    }
    section.update(overrides)
    return section


class ReleaseProblemsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = tmp.name

    def write(self, rel, text):
        path = os.path.join(self.repo, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)

    def pipeline(self, **keys):
        self.write("pipeline.json", json.dumps(keys))

    def test_no_pipeline_json_gives_no_problem(self):
        self.assertEqual(prepare_checks.release_problems(self.repo), [])

    def test_no_release_key_gives_no_problem(self):
        self.write("pipeline.json", json.dumps({"gates": ["x"]}))
        self.assertEqual(prepare_checks.release_problems(self.repo), [])

    def test_valid_section_gives_no_problem(self):
        self.write("pyproject.toml", PYPROJECT)
        self.pipeline(release=_section())
        self.assertEqual(prepare_checks.release_problems(self.repo), [])

    def test_missing_version_file_names_the_key(self):
        self.pipeline(release=_section())
        problems = prepare_checks.release_problems(self.repo)
        self.assertEqual(len(problems), 1)
        self.assertIn("version_files", problems[0])
        self.assertIn("pyproject.toml", problems[0])

    def test_count_mismatch_names_the_key(self):
        self.write("pyproject.toml", PYPROJECT)
        self.pipeline(release=_section(version_files=[{"path": "pyproject.toml", "pattern": PYPROJECT_PATTERN, "count": 2}]))
        problems = prepare_checks.release_problems(self.repo)
        self.assertEqual(len(problems), 1)
        self.assertIn("version_files", problems[0])
        self.assertIn("expected count 2", problems[0])

    def test_missing_extra_workflow_names_the_key(self):
        self.write("pyproject.toml", PYPROJECT)
        self.pipeline(release=_section(extra_workflow="build.yml"))
        problems = prepare_checks.release_problems(self.repo)
        self.assertEqual(len(problems), 1)
        self.assertIn("extra_workflow", problems[0])
        self.assertIn(RELEASE_WORKFLOW_DIR, problems[0])

    def test_present_extra_workflow_gives_no_problem(self):
        self.write("pyproject.toml", PYPROJECT)
        self.write(os.path.join(RELEASE_WORKFLOW_DIR, "build.yml"), "name: build\n")
        self.pipeline(release=_section(extra_workflow="build.yml"))
        self.assertEqual(prepare_checks.release_problems(self.repo), [])

    def test_both_release_script_and_release_names_both_keys(self):
        self.write("pyproject.toml", PYPROJECT)
        self.pipeline(release=_section(), release_script="scripts/release/bump.sh")
        problems = prepare_checks.release_problems(self.repo)
        self.assertEqual(len(problems), 1)
        self.assertIn("release_script", problems[0])
        self.assertIn("`release`", problems[0])

    def test_bad_level_names_the_types_key(self):
        self.write("pyproject.toml", PYPROJECT)
        self.pipeline(release=_section(types={"feat": "huge"}))
        problems = prepare_checks.release_problems(self.repo)
        self.assertEqual(len(problems), 1)
        self.assertIn("types", problems[0])
        self.assertIn("huge", problems[0])


if __name__ == "__main__":
    unittest.main()
