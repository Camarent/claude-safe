"""pyproject.toml ruff rules: the clean rules are selected, the baselined rules are listed and not selected, the limits are 15 and 8."""

import copy
import os
import tomllib
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
PYPROJECT = os.path.join(REPO, "pyproject.toml")

CLEAN_RULES = ["ERA001", "PLR0915", "PLR0912", "PLR1714", "RET", "A", "PLW", "PERF", "C901"]
BASELINED_RULES = ["PLR2004", "N", "PLR0911", "PLR0913", "E501"]
MAX_COMPLEXITY = 15
MAX_ARGS = 8


def load_config(path=PYPROJECT):
    with open(path, "rb") as fh:
        return tomllib.load(fh)


def ruff_problems(config):
    """-> the list of rule-config problems in CONFIG (a parsed pyproject); empty means the config is right."""
    ruff = config["tool"]["ruff"]
    select = set(ruff["lint"]["select"])
    baselined = config["tool"]["ruff_baseline"]["rules"]
    problems = []
    for rule in CLEAN_RULES:
        if rule not in select:
            problems.append(f"clean rule {rule} not in select")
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
