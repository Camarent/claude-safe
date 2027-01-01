"""The retired coverage trials stay gone: `scripts/dev.sh` has no `covx` or `covserial` case or usage word, the docs that list the subcommands do not name them, and `cov` stays. The release history is not checked.

One list: the `checks` job of CI and `gates` in pipeline.json run `scripts/dev.sh check`, whose steps stand in check_steps, and no check of their own; lockcheck ignores a version-only bump of the project."""

import importlib.util
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.ci_drift import ci_run_lines
from tests.support.ci_drift import check_steps, repo_cfg
from tests.support.tmpdirs import tracked_mkdtemp

REPO_ROOT = Path(__file__).resolve().parents[3]
DEV_SH = REPO_ROOT / "scripts" / "dev.sh"
SCRIPTS_DOC = REPO_ROOT / "docs" / "modules" / "scripts.md"
CI_YML = REPO_ROOT / ".github" / "workflows" / "ci.yml"
RETIRED_WORD = re.compile(r"\b(covx|covserial)\b")
CASE_LINE = re.compile(r"^\s*(\w+)\)\s")
COV_PREFIX = "scripts/dev.sh cov "
CHECK_CMD = "scripts/dev.sh check"
# what the checks job runs beside the list: setup of the runner, and the coverage that its shards measured
JOB_ONLY = (
    "git config ",
    "scripts/dev.sh sync",
    "sudo apt-get ",
    "mkdir -p ",
    "curl ",
    "echo ",
    "tar -xzf ",
    f"{COV_PREFIX}--combine ",
    'test "${{ needs.cov-shard.result }}"',
)
DEV_SUB_RE = re.compile(r"dev\.sh (\w+)")
VERSION_RE = re.compile(r'^version = "[^"]+"', re.MULTILINE)
LOCK_VERSION_RE = re.compile(r'(name = "claude-safe-pipeline"\nversion = )"[^"]+"')


class RetiredCoverageTrialsTest(unittest.TestCase):
    def test_dev_sh_has_no_retired_case_lines(self):
        cases = {m.group(1) for m in map(CASE_LINE.match, DEV_SH.read_text().splitlines()) if m}
        self.assertNotIn("covx", cases)
        self.assertNotIn("covserial", cases)

    def test_dev_sh_keeps_the_cov_case(self):
        cases = {m.group(1) for m in map(CASE_LINE.match, DEV_SH.read_text().splitlines()) if m}
        self.assertIn("cov", cases)

    def test_dev_sh_usage_header_names_no_retired_word(self):
        header = [line for line in DEV_SH.read_text().splitlines() if line.startswith("#")]
        self.assertEqual([], [line for line in header if RETIRED_WORD.search(line)])

    def test_scripts_doc_names_no_retired_word(self):
        self.assertEqual([], [line for line in SCRIPTS_DOC.read_text().splitlines() if RETIRED_WORD.search(line)])


class TreeGuardsTest(unittest.TestCase):
    """`check` runs in every job worktree and at every merge: the tests that scan the whole tree belong to it, or a merged task leaves them red for the next."""

    def test_check_runs_the_tests_that_scan_the_whole_tree(self):
        text = DEV_SH.read_text(encoding="utf-8")
        steps = check_steps(text)
        self.assertIn("treeguards", steps)
        listed = re.search(r"^tree_guards=\(([^)]*)\)", text, re.MULTILINE)
        assert listed is not None
        names = listed[1].split()
        self.assertLessEqual({"test_private_imports.py", "test_keep_reason_gate.py", "test_module_shape.py"}, set(names))
        # the doc gates: a docs-only task has no task gates, so the job check and the merge gate are what stops a red doc
        self.assertLessEqual({"test_doc_size.py", "test_no_task_waves.py"}, set(names))
        self.assertIn("stale", steps)
        self.assertEqual([n for n in names if not (REPO_ROOT / "agent-pipeline" / "tools" / "tests" / n).is_file()], [])


class NameGuardsTest(unittest.TestCase):
    """Two tasks of one batch changed a settings value and were green in their own gates; CI failed on the tests that pin the whole table."""

    def test_the_check_of_each_commit_runs_the_tests_that_pin_a_table(self):
        text = DEV_SH.read_text(encoding="utf-8")
        listed = re.search(r"^name_guards=\(([^)]*)\)", text, re.MULTILINE)
        assert listed is not None
        names = listed[1].split()
        self.assertLessEqual({"test_output_protected_names.py", "test_configuration_values.py"}, set(names))
        self.assertEqual([n for n in names if not (REPO_ROOT / "agent-pipeline" / "tools" / "tests" / n).is_file()], [])
        self.assertIn("nameguards", check_steps(text))
        self.assertRegex(text, r"(?m)^  quick\) run_steps .*\bnameguards\b")


def job_commands(ci, job="checks"):
    """-> [command line] of every `run:` of JOB in the workflow text CI."""
    import yaml  # not in every python: OneListTest is skipped there

    return [" ".join(line.split()) for step in yaml.safe_load(ci)["jobs"][job]["steps"] if "run" in step for line in step["run"].splitlines() if line.strip()]


def own_checks(ci, dev_text):
    """-> [problem] per command of the checks job in the workflow text CI that is neither `scripts/dev.sh check`, nor setup, nor the coverage of the shards."""
    steps = check_steps(dev_text)
    out = []
    for cmd in job_commands(ci):
        if cmd == CHECK_CMD or cmd.startswith(JOB_ONLY):
            continue
        sub = DEV_SUB_RE.search(cmd)
        known = sub is not None and sub[1] in steps
        out.append(
            f"the checks job runs `{cmd}` itself: "
            + ("check runs it already" if known else "add it to check_steps in scripts/dev.sh, so the local check runs it too")
        )
    return out


def ci_missing(cmds, ci):
    """-> [cmd] of CMDS that no `run:` line of the CI text CI runs."""
    runs = {" ".join(r.split()) for r in ci_run_lines(ci)}
    return [c for c in cmds if " ".join(c.split()) not in runs and not sharded_in_ci(" ".join(c.split()), runs)]


def sharded_in_ci(cmd, runs):
    """-> True when CMD is the coverage gate and RUNS does it split: shard runs that keep their data, and one combine run with CMD's arguments."""
    if not cmd.startswith(COV_PREFIX):
        return False
    combine = re.compile(re.escape(COV_PREFIX) + r"--combine \S+ " + re.escape(cmd[len(COV_PREFIX) :]))
    shards = any(r.startswith(f"{COV_PREFIX}--shard ") and "--data-keep " in r for r in runs)
    return shards and any(combine.fullmatch(r) for r in runs)


def list_problems(cfg, ci):
    """-> [problem] per command of `gates` and `gates_final` in CFG that the workflow text CI does not run."""
    return [f"CI runs no `{c}` of gates or gates_final" for c in ci_missing([g["cmd"] for g in cfg["gates"] + cfg["gates_final"]], ci)]


@unittest.skipUnless(importlib.util.find_spec("yaml"), "this python has no PyYAML: run it with scripts/dev.sh pytest")
class OneListTest(unittest.TestCase):
    def setUp(self):
        self.cfg, self.dev, self.ci = repo_cfg(), DEV_SH.read_text(encoding="utf-8"), CI_YML.read_text(encoding="utf-8")

    def test_ci_and_the_gates_run_the_list_and_no_check_of_their_own(self):
        self.assertIn(CHECK_CMD, job_commands(self.ci))
        self.assertEqual(own_checks(self.ci, self.dev), [])
        self.assertEqual([g["cmd"] for g in self.cfg["gates"]], [CHECK_CMD])
        self.assertEqual(list_problems(self.cfg, self.ci), [])

    def test_every_listed_step_is_a_subcommand(self):
        cases = {m.group(1) for m in map(CASE_LINE.match, self.dev.splitlines()) if m}
        self.assertEqual([s for s in check_steps(self.dev) if s not in cases], [])

    def test_a_workflow_step_the_list_lacks_is_reported(self):
        marker = f"run: {CHECK_CMD}\n"
        self.assertEqual(self.ci.count(marker), 1)
        for cmd, hint in (
            ("scripts/dev.sh newscan", "add it to check_steps"),
            ("npx eslint .", "add it to check_steps"),
            ("scripts/dev.sh ccn", "check runs it already"),
        ):
            with self.subTest(cmd=cmd):
                [problem] = own_checks(self.ci.replace(marker, f"{marker}      - run: {cmd}\n"), self.dev)
                self.assertIn(f"`{cmd}`", problem)
                self.assertIn(hint, problem)

    def test_a_workflow_without_the_check_is_reported(self):
        self.assertIn(f"CI runs no `{CHECK_CMD}` of gates or gates_final", list_problems(self.cfg, self.ci.replace(f"run: {CHECK_CMD}\n", "run: true\n")))

    def test_removing_a_coverage_shard_or_combine_line_is_reported(self):
        [cmd] = [g["cmd"] for g in self.cfg["gates_final"] if g["cmd"].startswith(COV_PREFIX)]
        for flag in ("--shard", "--combine"):
            with self.subTest(flag=flag):
                marker = f"run: {COV_PREFIX}{flag} "
                self.assertEqual(self.ci.count(marker), 1, marker)
                self.assertIn(f"CI runs no `{cmd}` of gates or gates_final", list_problems(self.cfg, self.ci.replace(marker, "run: true ", 1)))


class LockcheckVersionBumpTest(unittest.TestCase):
    def test_version_only_bump_of_project_does_not_turn_lockcheck_red(self):
        # The project is a virtual package (no build system): its version is not in the venv, so a bump in pyproject.toml and uv.lock changes nothing.
        root = tracked_mkdtemp()
        os.makedirs(os.path.join(root, "scripts"))
        shutil.copy(DEV_SH, os.path.join(root, "scripts", "dev.sh"))
        pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
        lock = (REPO_ROOT / "uv.lock").read_text(encoding="utf-8")
        Path(root, "pyproject.toml").write_text(VERSION_RE.sub('version = "99.0.0"', pyproject, count=1), encoding="utf-8")
        Path(root, "uv.lock").write_text(LOCK_VERSION_RE.sub(r'\g<1>"99.0.0"', lock, count=1), encoding="utf-8")
        env = dict(os.environ, DEV_UV_DIR=str(REPO_ROOT / ".uv"))
        res = subprocess.run(["bash", os.path.join(root, "scripts", "dev.sh"), "lockcheck"], cwd=root, env=env, capture_output=True, text=True, check=False)
        self.assertEqual(res.returncode, 0, res.stderr)


if __name__ == "__main__":
    unittest.main()
