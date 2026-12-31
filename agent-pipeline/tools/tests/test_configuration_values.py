"""Record of every pipeline.configuration name and value, read in a child interpreter and compared to fixtures/configuration_values.json.

The facade names (every submodule in _SUBMODULES, via dir) and every public name of pr_gates are recorded. PROJECT_DEFAULTS is
recorded in full as a facade value. The child runs with a temp HOME and no CS_ variables. Home and checkout paths are replaced by
the tokens <HOME> and <CHECKOUT> (and the root home prefix <ROOT_HOME>/, and the Claude folder prefix <DOT_CLAUDE>/, which the fixture must not hold as a path), so a second checkout folder gives the same record.
A compiled regex is recorded as the sha256 of its pattern text. A change to a configuration name or value fails
here and names it; regenerate the fixture only for a reviewed change of the configuration itself."""

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(TESTS_DIR)
CHECKOUT_DIR = os.path.dirname(os.path.dirname(TOOLS_DIR))
FIXTURE = os.path.join(TESTS_DIR, "fixtures", "configuration_values.json")
EXTRA_MODULE = "pr_gates"  # a configuration submodule that _SUBMODULES does not list
PATHS_INDEX = "paths.json"  # the command index under the agent-pipeline home; cs_names reads it, so a second checkout must carry it
PROJECT_DEFAULTS_NAME = "facade.PROJECT_DEFAULTS"  # the recorded merged defaults: each key the fixture holds is checked, a new key is allowed
VERDICTS_FILE = os.path.join(TOOLS_DIR, "pipeline", "configuration", "verdicts.py")
# verdicts.py assigns only verdict words, verdict word tables, role names and the role table (ROLES, RERUN_FROM, AUDITORS, REPORT_ONLY_AGENTS); __all__ is its re-export list
VERDICTS_ASSIGNABLE = frozenset(
    {
        "PASS", "FAIL", "DONE", "ESCALATE", "BLOCKED", "PASS_WITH_MANUAL", "NEED", "CLEAN", "FIXES", "LANDED", "MISSING",
        "PLAN_ERROR", "SPEC_CONFLICT", "SKIPPED", "NOT_CHECKED", "STEP_OK", "VERDICT_STRICTNESS", "SUCCESS_VERDICTS",
        "DEV", "REVIEWER", "MERGER", "TESTER", "WEB_TESTER", "DOCS_WRITER", "OPS", "SCRIPT", "PUBLISHER", "ARCHITECT", "SCOUT",
        "FIXER", "PLAN_REVIEWER", "FINAL_DOCS", "FIX_PLAN", "UX_REVIEWER", "FRESHNESS_AUDITOR", "EXAMINER",
        "AUDITORS", "REPORT_ONLY_AGENTS", "ROLES", "RERUN_FROM", "__all__",
    }
)  # fmt: skip

# Runs in a child interpreter: argv = home, checkout, tools dir, extra submodule. Prints the record as one JSON object.
CHILD = r"""
import hashlib, importlib, inspect, json, os, re, sys, types
home, checkout, tools, extra_name = sys.argv[1:5]
sys.path.insert(0, tools)
TOKENS = ((home, "<HOME>"), (checkout, "<CHECKOUT>"), ("/" + "root/", "<ROOT_HOME>/"), ("/" + "home/", "<HOME_PREFIX>/"))


def tok(text):
    for raw, token in TOKENS:
        text = text.replace(raw, token)
    return text


def plain(text):
    # strings and keys only: a regex digest is of the pattern as it is
    return tok(text).replace(".claude" + "/", "<DOT_CLAUDE>/")


def enc(v):
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if isinstance(v, str):
        return plain(v)
    if isinstance(v, re.Pattern):
        # the digest, not the text: a pattern may name a root-home layout, which the fixture must not hold
        return {"regex_sha256": hashlib.sha256(tok(v.pattern).encode("utf-8")).hexdigest(), "flags": int(v.flags)}
    if isinstance(v, (list, tuple)):
        return [enc(x) for x in v]
    if isinstance(v, dict):
        return {plain(str(k)): enc(x) for k, x in v.items()}
    if isinstance(v, (set, frozenset)):
        return {"set": sorted((enc(x) for x in v), key=lambda e: json.dumps(e, sort_keys=True))}
    if isinstance(v, type):
        return {"class": v.__name__}
    if isinstance(v, types.ModuleType):
        return {"module": v.__name__}
    if inspect.isroutine(v):
        return {"function": v.__name__}
    if isinstance(v, os.PathLike):
        return {"path": plain(os.fspath(v))}
    return {"object": type(v).__name__}


pkg = importlib.import_module("pipeline.configuration")
names = {"facade." + n: enc(getattr(pkg, n)) for n in dir(pkg) if not n.startswith("_")}
extra = importlib.import_module("pipeline.configuration." + extra_name)
for n in dir(extra):
    if not n.startswith("_"):
        names[extra_name + "." + n] = enc(getattr(extra, n))
print(json.dumps({"names": names}, sort_keys=True))
"""


def snapshot(checkout_dir, tools_dir):
    """Record the configuration names and values of the tools tree at tools_dir (checkout_dir is its checkout root)."""
    home = tempfile.mkdtemp(prefix="cfgvals-home-")
    try:
        env = {"HOME": home, "PATH": os.environ.get("PATH", "")}
        result = subprocess.run(
            [sys.executable, "-I", "-c", CHILD, home, checkout_dir, tools_dir, EXTRA_MODULE],
            env=env,
            cwd=home,
            capture_output=True,
            text=True,
            check=False,
            timeout=300,
        )
    finally:
        shutil.rmtree(home, ignore_errors=True)
    if result.returncode != 0:
        raise AssertionError(f"configuration child failed: {result.stderr[-2000:]}")
    return json.loads(result.stdout)


class ConfigurationValuesTest(unittest.TestCase):
    def test_values_match_fixture(self):
        with open(FIXTURE, encoding="utf-8") as fh:
            expected = json.load(fh)["names"]
        actual = snapshot(CHECKOUT_DIR, TOOLS_DIR)["names"]
        problems = []
        for name, value in expected.items():
            if name not in actual:
                problems.append(f"missing: {name}")
            elif name == PROJECT_DEFAULTS_NAME and isinstance(value, dict):
                problems += [f"changed: {name}[{key}]" for key, item in value.items() if key not in actual[name] or actual[name][key] != item]
            elif value != actual[name]:
                problems.append(f"changed: {name}")
        self.assertFalse(problems, "; ".join(problems))  # a name or key the fixture does not hold is allowed: adding a setting needs no edit here

    def test_second_checkout_gives_same_values(self):
        work = tempfile.mkdtemp(prefix="cfgvals-checkout-")
        try:
            copy_root = os.path.join(work, "checkout")
            copy_tools = os.path.join(copy_root, "agent-pipeline", "tools")
            shutil.copytree(TOOLS_DIR, copy_tools, ignore=shutil.ignore_patterns("__pycache__", "tests"))
            index = os.path.join(TOOLS_DIR, os.pardir, PATHS_INDEX)  # the command index the configuration reads from the agent-pipeline home
            if os.path.exists(index):
                shutil.copy2(index, os.path.join(copy_root, "agent-pipeline", PATHS_INDEX))
            self.assertEqual(snapshot(CHECKOUT_DIR, TOOLS_DIR), snapshot(copy_root, copy_tools))
        finally:
            shutil.rmtree(work, ignore_errors=True)


class VerdictsAssignmentsTest(unittest.TestCase):
    def test_verdicts_assigns_only_verdict_words_and_roles(self):
        with open(VERDICTS_FILE, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        assigned: set[str] = set()
        for node in tree.body:
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, ast.AnnAssign):
                targets = [node.target]
            else:
                continue
            for target in targets:
                assigned.update(n.id for n in ast.walk(target) if isinstance(n, ast.Name))
        self.assertEqual(sorted(assigned - VERDICTS_ASSIGNABLE), [])


class AreaDefaultsTest(unittest.TestCase):
    def test_area_dicts_share_no_key_and_defaults_merges_them_all(self):
        import importlib

        import pipeline.configuration as configuration
        from pipeline.configuration import defaults

        areas: dict = {}
        for sub in configuration._SUBMODULES:
            module = importlib.import_module(f".{sub}", configuration.__name__)
            for name, value in vars(module).items():
                if value is not defaults.PROJECT_DEFAULTS and name.lower().strip("_").endswith("project_defaults") and isinstance(value, dict):
                    areas.setdefault(id(value), (f"{sub}.{name}", value))  # once, however many modules import it
        owner: dict = {}
        clashes = []
        for name, area in areas.values():
            for key in area:
                if key in owner:
                    clashes.append(f"{key}: {owner[key]} and {name}")
                owner[key] = name
        self.assertEqual(clashes, [])
        self.assertEqual(set(defaults.PROJECT_DEFAULTS), set(owner))


if __name__ == "__main__":
    unittest.main()
