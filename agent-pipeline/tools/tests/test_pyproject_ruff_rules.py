"""pyproject.toml ruff rules: the clean rules are selected, the baselined rules are listed and not selected, the limits are 15 and 8."""

import copy
import os
import re
import subprocess
import tomllib
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
PYPROJECT = os.path.join(REPO, "pyproject.toml")

CLEAN_RULES = ["ERA001", "PLR0915", "PLR0912", "PLR1714", "RET", "A", "PLW", "PERF", "C901"]
BASELINED_RULES = ["PLR2004", "N", "PLR0911", "PLR0913", "E501"]
MAX_COMPLEXITY = 15
MAX_ARGS = 8
# the only rules that may stay suppressed, each with the reason in the comment block above its entry in pyproject
KEPT_IGNORE = ["S404", "S603", "S606", "S607"]
KEPT_PER_FILE_IGNORES = {
    "**/test_*.py": ["SIM115"],
    "agent-pipeline/tools/tests/**": ["S101", "S103", "S104", "S105", "S108", "S608"],
    "agent-pipeline/tools/**": ["E402"],
    "scripts/**": ["E402"],
}
PER_FILE_SECTION = "[tool.ruff.lint.per-file-ignores]"
PER_FILE_KEY = re.compile(r'^"([^"]+)"\s*=')


def load_config(path=PYPROJECT):
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def load_text(path=PYPROJECT):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def suppression_problems(config, text):
    """-> the problems with the suppressions in CONFIG (parsed pyproject) and TEXT (its raw lines); empty means right."""
    lint = config["tool"]["ruff"]["lint"]
    problems = [f"ignore rule {rule} is not a kept rule" for rule in lint.get("ignore", []) if rule not in KEPT_IGNORE]
    per_file = lint.get("per-file-ignores", {})
    for key, rules in per_file.items():
        if key not in KEPT_PER_FILE_IGNORES:
            problems.append(f"per-file-ignores entry {key} is not a kept entry")
            continue
        problems += [f"per-file-ignores {key} rule {rule} is not a kept rule" for rule in rules if rule not in KEPT_PER_FILE_IGNORES[key]]
    problems += [f"per-file-ignores entry {key} has no comment for {rule}" for key, rule in undocumented_rules(text)]
    return problems


def undocumented_rules(text):
    """-> (entry, rule) pairs where the comment block directly above the per-file-ignores entry does not name the rule."""
    lines = text.splitlines()
    start = lines.index(PER_FILE_SECTION)
    missing: list[tuple[str, str]] = []
    for i in range(start + 1, len(lines)):
        if lines[i].startswith("["):
            break
        match = PER_FILE_KEY.match(lines[i])
        if not match:
            continue
        block = []
        j = i - 1
        while j > start and lines[j].lstrip().startswith("#"):
            block.append(lines[j])
            j -= 1
        block_text = "\n".join(block)
        missing.extend((match.group(1), rule) for rule in re.findall(r'"([A-Z]\w*)"', lines[i]) if rule not in block_text)
    return missing


def ruff_problems(config):
    """-> the list of rule-config problems in CONFIG (a parsed pyproject); empty means the config is right."""
    ruff = config["tool"]["ruff"]
    select = set(ruff["lint"]["select"])
    baselined = config["tool"]["ruff_baseline"]["rules"]
    problems = [f"clean rule {rule} not in select" for rule in CLEAN_RULES if rule not in select]
    for rule in BASELINED_RULES:
        if rule not in baselined:
            problems.append(f"baselined rule {rule} not in ruff_baseline rules")
        if rule in select:
            problems.append(f"baselined rule {rule} is in select")
    if ruff["lint"]["mccabe"]["max-complexity"] != MAX_COMPLEXITY:
        problems.append("mccabe max-complexity is not 15")
    if ruff["lint"]["pylint"]["max-args"] != MAX_ARGS:
        problems.append("pylint max-args is not 8")
    return problems


class PyprojectRuffRulesTest(unittest.TestCase):
    def test_pyproject_rules_are_right(self):
        self.assertEqual(ruff_problems(load_config()), [])

    def test_each_clean_rule_is_selected(self):
        select = load_config()["tool"]["ruff"]["lint"]["select"]
        for rule in CLEAN_RULES:
            self.assertIn(rule, select)

    def test_baselined_rules_listed_and_not_selected(self):
        config = load_config()
        select = config["tool"]["ruff"]["lint"]["select"]
        self.assertEqual(sorted(config["tool"]["ruff_baseline"]["rules"]), sorted(BASELINED_RULES))
        for rule in BASELINED_RULES:
            self.assertNotIn(rule, select)
            # a prefix entry such as "PLR" or "N" in select would enable the baselined rule
            for entry in select:
                self.assertFalse(rule.startswith(entry), f"select entry {entry} enables baselined rule {rule}")

    def test_limits_are_15_and_8(self):
        lint = load_config()["tool"]["ruff"]["lint"]
        self.assertEqual(lint["mccabe"]["max-complexity"], MAX_COMPLEXITY)
        self.assertEqual(lint["pylint"]["max-args"], MAX_ARGS)

    def test_mutation_without_c901_fails(self):
        # mutation check: C901 taken out of select on a copy must be reported
        config = copy.deepcopy(load_config())
        config["tool"]["ruff"]["lint"]["select"].remove("C901")
        self.assertIn("clean rule C901 not in select", ruff_problems(config))

    def test_ignore_and_per_file_ignores_hold_only_kept_rules(self):
        self.assertEqual(suppression_problems(load_config(), load_text()), [])

    def test_each_per_file_ignores_rule_has_reason_comment_above(self):
        self.assertEqual(undocumented_rules(load_text()), [])

    def test_no_comment_calls_a_suppression_cleanup_candidate(self):
        self.assertNotIn("cleanup candidate", load_text())

    def test_mutated_copy_with_added_rule_is_reported(self):
        # a copy of the config with RET501 added to the tests entry must be reported, not passed
        config = copy.deepcopy(load_config())
        config["tool"]["ruff"]["lint"]["per-file-ignores"]["agent-pipeline/tools/tests/**"].append("RET501")
        problems = suppression_problems(config, load_text())
        self.assertTrue(any("RET501" in problem for problem in problems), problems)

    def test_repo_tools_and_scripts_pass_ruff_with_repo_config(self):
        proc = subprocess.run(
            ["ruff", "check", "--output-format", "concise", "agent-pipeline/tools", "scripts"],
            capture_output=True,
            text=True,
            cwd=REPO,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stdout)
