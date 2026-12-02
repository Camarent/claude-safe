"""skills/prepare-repo/release-tag.yml: plain-text checks of the tag build workflow template.

No YAML parser ships in the image, so the checks are substring and regex matches on the text.
The helper takes the text as an argument; the template file is read once and never edited.
"""

import re
import unittest
from pathlib import Path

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
