"""skills/prepare-repo/release-tag.yml: checks of the tag build workflow template.

Most checks are substring and regex matches on the text. The wait-for-release checks parse the
YAML with PyYAML to reach the step's run script.
The helper takes the text as an argument; the template file is read once and never edited.
"""

import re
import unittest
from pathlib import Path

import yaml

TEMPLATE_PATH = Path(__file__).resolve().parents[2] / "skills" / "prepare-repo" / "release-tag.yml"
ALLOWED_SECRETS = {"GITHUB_TOKEN"}
REQUIRED = {
    "tags trigger": "  push:\n    tags:",
    "contents write permission": "permissions:\n  contents: write",
    "release upload": "gh release upload",
    "clobber flag": "--clobber",
    "tag name context": "github.ref_name",
    "build placeholder": "BUILD: replace",
}


def template_problems(text: str) -> list[str]:
    """Return one message per missing requirement or forbidden trigger/secret in the workflow text."""
    problems = [f"missing {name}" for name, needle in REQUIRED.items() if needle not in text]
    if re.search(r"^\s*pull_request\s*:", text, re.MULTILINE) or "pull_request_target" in text:
        problems.append("pull_request trigger is not allowed")
    for name in re.findall(r"secrets\.([A-Za-z0-9_]+)", text):
        if name not in ALLOWED_SECRETS:
            problems.append(f"secret {name} is not allowed")
    return problems


ATTACH_STEP_NAME = "attach files to the release created by the pipeline"


class ReleaseWorkflowWaitTest(unittest.TestCase):
    def setUp(self):
        workflow = yaml.safe_load(TEMPLATE_PATH.read_text(encoding="utf-8"))
        steps = workflow["jobs"]["build"]["steps"]
        self.attach_run = next(step["run"] for step in steps if step.get("name") == ATTACH_STEP_NAME)

    def test_waits_for_release_before_upload(self):
        self.assertIn("gh release view", self.attach_run)
        self.assertIn("sleep 10", self.attach_run)

    def test_wait_is_bounded_to_300_seconds(self):
        self.assertIn("SECONDS + 300", self.attach_run)

    def test_wait_runs_before_upload(self):
        self.assertLess(self.attach_run.index("gh release view"), self.attach_run.index("gh release upload"))


class ReleaseTemplateTest(unittest.TestCase):
    def setUp(self):
        self.text = TEMPLATE_PATH.read_text(encoding="utf-8")

    def test_template_passes_all_checks(self):
        self.assertEqual(template_problems(self.text), [])

    def test_no_pull_request_trigger(self):
        self.assertNotRegex(self.text, r"^\s*pull_request\s*:")

    def test_only_github_token_secret(self):
        self.assertEqual(set(re.findall(r"secrets\.([A-Za-z0-9_]+)", self.text)), ALLOWED_SECRETS)

    def test_helper_reports_missing_permission_line(self):
        without_permission = self.text.replace("permissions:\n  contents: write\n", "")
        problems = template_problems(without_permission)
        self.assertIn("missing contents write permission", problems)

    def test_helper_reports_pull_request_trigger(self):
        with_pr = self.text.replace("  push:\n", "  pull_request:\n  push:\n", 1)
        self.assertIn("pull_request trigger is not allowed", template_problems(with_pr))

    def test_helper_reports_extra_secret(self):
        extra = self.text + "\n# ${{ secrets.OTHER_TOKEN }}\n"
        self.assertIn("secret OTHER_TOKEN is not allowed", template_problems(extra))


if __name__ == "__main__":
    unittest.main()
