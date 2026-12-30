"""The retired coverage trials stay gone: `scripts/dev.sh` has no `covx` or `covserial` case or usage word, the docs that list the subcommands do not name them, and `cov` stays. The release history is not checked.

Gate lists: `gates` in pipeline.json, the --ext gate of scripts/dev.sh, `gates_final` and CI name the same dev.sh commands; lockcheck ignores a version-only bump of the project."""

import copy
import os
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.ci_drift import ci_run_lines, drift
from pipeline.configuration import project
from tests.support.ci_drift import make, repo_cfg
from tests.support.tmpdirs import tracked_mkdtemp

REPO_ROOT = Path(__file__).resolve().parents[3]
DEV_SH = REPO_ROOT / "scripts" / "dev.sh"
SCRIPTS_DOC = REPO_ROOT / "docs" / "modules" / "scripts.md"
CI_YML = REPO_ROOT / ".github" / "workflows" / "ci.yml"
RETIRED_WORD = re.compile(r"\b(covx|covserial)\b")
CASE_LINE = re.compile(r"^\s*(\w+)\)\s")
COV_PREFIX = "scripts/dev.sh cov "
DEV_SUB_RE = re.compile(r'dev\.sh"? (\w+)')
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
        check = next(line for line in text.splitlines() if line.lstrip().startswith("check)"))
        self.assertIn(" treeguards ", check)
        listed = re.search(r"^tree_guards=\(([^)]*)\)", text, re.MULTILINE)
        assert listed is not None
        names = listed[1].split()
        self.assertLessEqual({"test_private_imports.py", "test_keep_reason_gate.py", "test_module_shape.py"}, set(names))
        # the doc gates: a docs-only task has no task gates, so the job check and the merge gate are what stops a red doc
        self.assertLessEqual({"test_doc_size.py", "test_no_task_waves.py"}, set(names))
        self.assertIn(" stale ", check)
        self.assertEqual([n for n in names if not (REPO_ROOT / "agent-pipeline" / "tools" / "tests" / n).is_file()], [])


def gate_subcommands(gates):
    """-> [dev.sh subcommand] of the cmd of each gate in GATES."""
    return [sub for g in gates for sub in DEV_SUB_RE.findall(g["cmd"])]


def ext_subcommands(dev_text):
    """-> [dev.sh subcommand] of the `--ext)` line of the gate case in DEV_TEXT."""
    line = next(ln for ln in dev_text.splitlines() if ln.lstrip().startswith("--ext)"))
    return DEV_SUB_RE.findall(line)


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


def list_problems(cfg, dev_text, ci):
    """-> [problem] where gates, the --ext gate and the CI workflow disagree (both directions of gates vs --ext; gates and gates_final vs CI)."""
    gates = gate_subcommands(cfg["gates"])
    ext = ext_subcommands(dev_text)
    out = [f"`scripts/dev.sh {s}` is in gates but not in the --ext gate" for s in sorted(set(gates) - set(ext))]
    out += [f"`scripts/dev.sh {s}` is in the --ext gate but not in gates" for s in sorted(set(ext) - set(gates))]
    out += [f"CI runs no `{c}` of gates or gates_final" for c in ci_missing([g["cmd"] for g in cfg["gates"] + cfg["gates_final"]], ci)]
    return out


class GateListsAgreeTest(unittest.TestCase):
    def test_repo_gate_lists_agree(self):
        self.assertEqual(list_problems(repo_cfg(), DEV_SH.read_text(), CI_YML.read_text()), [])

    def test_lockcheck_and_itest_are_in_the_lists(self):
        cfg = repo_cfg()
        dev = DEV_SH.read_text()
        self.assertIn("lockcheck", gate_subcommands(cfg["gates"]))
        self.assertIn("itest", gate_subcommands(cfg["gates_final"]))
        self.assertIn("lockcheck", ext_subcommands(dev))
        self.assertNotIn("itest", ext_subcommands(dev))

    def test_drift_helper_reports_lockcheck_missing_from_gates(self):
        # The CI drift helper and this check share the CI run lines: dropping the gate turns the CI line into drift.
        cfg = copy.deepcopy(repo_cfg())
        cfg["gates"] = [g for g in cfg["gates"] if g["cmd"] != "scripts/dev.sh lockcheck"]
        d = make(cfg, CI_YML.read_text())
        self.assertEqual(
            drift(d, project(d)), ['CI runs `scripts/dev.sh lockcheck` (ci.yml) but no gate covers it; add ci_drift_ignore entry "scripts/dev.sh lockcheck"']
        )


class RemovedCommandTest(unittest.TestCase):
    def test_removing_a_gates_entry_is_reported(self):
        cfg, dev, ci = repo_cfg(), DEV_SH.read_text(), CI_YML.read_text()
        for gate in cfg["gates"]:
            with self.subTest(gate=gate["cmd"]):
                mutant = copy.deepcopy(cfg)
                mutant["gates"] = [g for g in cfg["gates"] if g["cmd"] != gate["cmd"]]
                sub = gate_subcommands([gate])[0]
                problems = list_problems(mutant, dev, ci)
                self.assertTrue(any(f"`scripts/dev.sh {sub}`" in p for p in problems), problems)

    def test_removing_an_ext_command_is_reported(self):
        cfg, dev, ci = repo_cfg(), DEV_SH.read_text(), CI_YML.read_text()
        for sub in ext_subcommands(dev):
            with self.subTest(sub=sub):
                call = f'"$root/scripts/dev.sh" {sub}'
                self.assertEqual(dev.count(call), 1, call)
                mutant = dev.replace(call, "true", 1)
                problems = list_problems(cfg, mutant, ci)
                self.assertTrue(any(f"`scripts/dev.sh {sub}`" in p for p in problems), problems)

    def test_removing_a_ci_run_line_is_reported(self):
        cfg, dev, ci = repo_cfg(), DEV_SH.read_text(), CI_YML.read_text()
        for cmd in [g["cmd"] for g in cfg["gates"] + cfg["gates_final"]]:
            if cmd.startswith(COV_PREFIX):  # sharded in CI: test_removing_a_coverage_shard_or_combine_line_is_reported
                continue
            with self.subTest(cmd=cmd):
                line = f"- run: {cmd}\n"
                self.assertEqual(ci.count(line), 1, line)
                problems = list_problems(cfg, dev, ci.replace(line, "", 1))
                self.assertIn(f"CI runs no `{cmd}` of gates or gates_final", problems)

    def test_removing_a_coverage_shard_or_combine_line_is_reported(self):
        cfg, dev, ci = repo_cfg(), DEV_SH.read_text(), CI_YML.read_text()
        [cmd] = [g["cmd"] for g in cfg["gates_final"] if g["cmd"].startswith(COV_PREFIX)]
        for flag in ("--shard", "--combine"):
            with self.subTest(flag=flag):
                marker = f"run: {COV_PREFIX}{flag} "
                self.assertEqual(ci.count(marker), 1, marker)
                problems = list_problems(cfg, dev, ci.replace(marker, "run: true ", 1))
                self.assertIn(f"CI runs no `{cmd}` of gates or gates_final", problems)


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
