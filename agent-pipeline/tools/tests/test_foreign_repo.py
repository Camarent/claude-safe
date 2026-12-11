"""The shared pipeline runs from a tree with no claude-safe files: agent-pipeline copied alone, a small git project beside it, no scripts/, run.sh or pipeline.json of this repo.

A probe runs in a child `python3 -I` with a temp HOME, so nothing it imports or reads comes from this checkout.
The tests of the changed pipeline behaviour then run again from the same kind of copy."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from repo_layout import pipeline_src

# The probe runs in a child interpreter from the copied tree. It imports every pipeline module, then runs the later-clear entry points:
# plan check of a task (a new name and an existing name), gate mode of a gate command, and the fixer launch of a run with a fake child spawn.
PROBE = r"""
import contextlib, importlib, io, json, os, sys
from pathlib import Path

tools, project = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(tools))
out = {}

failed = []
mods = sorted(
    ".".join(p.relative_to(tools).with_suffix("").parts).removesuffix(".__init__")
    for p in (tools / "pipeline").rglob("*.py")
    if "__pycache__" not in p.parts
)
for mod in mods:
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            importlib.import_module(mod)
    except BaseException as exc:  # a broken import is the finding; report it, do not stop
        failed.append(f"{mod}: {type(exc).__name__}: {exc}")
out["imported"] = len(mods)
out["import_failures"] = failed

from pipeline import fixer_launch, gate_mode, plan_check_task
from pipeline.configuration import ENV_FIXER_CHILD, FIXER_CHILD_ON

os.chdir(project)
out["new_name_problems"] = plan_check_task.check_exists("tasks", "t-new", str(project))
out["existing_name_problems"] = plan_check_task.check_exists("tasks", "t-old", str(project))
out["gate_mode"] = gate_mode.mode_of("scripts/dev.sh gate --ext")
out["header_modes"] = sorted(gate_mode.header_modes("# modes: --ext --pytest"))


class FakeProc:
    def wait(self):
        return 0


spawned = []


def fake_spawn(cmd, cwd, env):
    spawned.append({"cmd": cmd, "cwd": cwd, "marker": env.get(ENV_FIXER_CHILD)})
    return FakeProc()


def no_fixer(stage, asks, reports):
    raise AssertionError("a clean run must not start the fixer")


out["launch_rc"] = fixer_launch.launch(
    ["run", "F", "--dir", str(project)], str(project / "wave.py"), {"HOME": os.environ["HOME"]}, spawn=fake_spawn, make_fixer=lambda work_dir: no_fixer
)
out["launch_spawned"] = spawned
out["child_marker_on"] = FIXER_CHILD_ON
print(json.dumps(out))
"""

# The test files of the pipeline behaviour that later-clear added or changed. Add the test file of a new shared behaviour here.
# Tests of claude-safe's own files stay out, because another repo has none of them: run.sh, entrypoint.sh, scripts/lint-tools.sh,
# scripts/pipeline_auto.py (test_pipeline_auto) and the wiring guard over claude-safe's scripts/ (test_shared_wiring).
CHANGED_BEHAVIOUR_TESTS = [
    "test_agent_rules_text",
    "test_agent_shared_project",
    "test_ask_detail_lines",
    "test_audit_sec_alerts",
    "test_brief_report_prose",
    "test_child_leak",
    "test_ci_poll",
    "test_cmd_guard_busyloop",
    "test_context_fallback",
    "test_fixer_hook",
    "test_fixer_launch",
    "test_gate_not_started",
    "test_gate_paths_own_id",
    "test_gate_source_guards",
    "test_gate_veto_marker",
    "test_launch_form",
    "test_local_model_fallback_gaps",
    "test_output_protected_names",
    "test_phase_context_haiku",
    "test_phase_context_local_down",
    "test_pipeline_auto_fixer",
    "test_pipeline_moved",
    "test_plan_amend",
    "test_plan_context_phase",
    "test_plan_entry_paths",
    "test_plan_insert",
    "test_plan_no_stress",
    "test_plan_prereq",
    "test_plan_report_claims",
    "test_plan_start_gate",
    "test_plan_testroot_config",
    "test_plan_ui_e2e",
    "test_plan_ui_flag_check",
    "test_plan_wave_chain",
    "test_pr_body",
    "test_pr_ci_log_tail",
    "test_pr_findings",
    "test_pr_findings_audit",
    "test_pr_gates_repeat",
    "test_pr_ready_findings",
    "test_pr_ready_head",
    "test_pr_ready_parallel",
    "test_pr_steps",
    "test_ptest_home_unchanged",
    "test_retry_task_edit",
    "test_session_end_event",
    "test_split_vibe_confine",
    "test_testrun_operators",
    "test_vibe_blocked_report",
    "test_vibe_guard",
    "test_vibe_redirect_var",
    "test_vibe_refusal_repeat",
    "test_vibe_report_only",
    "test_wave_blocked_copy",
    "test_wave_preflight",
    "test_web_check_skip",
]


class ForeignRepoTest(unittest.TestCase):
    def setUp(self):
        self.src = pipeline_src(__file__)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.home = self.root / "home"
        self.home.mkdir()

    def make_copy(self):
        """Copy agent-pipeline alone into the temp dir; no scripts/, run.sh or pipeline.json of the repo comes along."""
        dest = self.root / "shared"
        shutil.copytree(self.src, dest / "agent-pipeline", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        return dest / "agent-pipeline" / "tools"

    def make_project(self):
        """A small git project beside the copy: one task that asks for a new name, one that asks for an existing name."""
        project = self.root / "project"
        project.mkdir()
        (project / "a.py").write_text("def existing_fn():\n    return 1\n")
        tasks = project / "tasks"
        tasks.mkdir()
        (tasks / "t-new.md").write_text("Predicted paths: a.py\nGoal: add `new_fn` to a.py\nTest: none\n")
        (tasks / "t-old.md").write_text("Predicted paths: a.py\nGoal: add `existing_fn` to a.py\nTest: none\n")
        subprocess.run(["git", "init", "-q", str(project)], check=True)
        return project

    def run_probe(self, tools, project):
        env = {"PATH": os.environ.get("PATH", ""), "HOME": str(self.home), "PYTHONDONTWRITEBYTECODE": "1"}
        done = subprocess.run(
            [sys.executable, "-I", "-c", PROBE, str(tools), str(project)],
            cwd=project,
            env=env,
            capture_output=True,
            text=True,
            check=False,  # the exit code is asserted below, with stderr as the message
            timeout=120,
        )
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        return json.loads(done.stdout.strip().splitlines()[-1])

    def test_copy_has_no_repo_files(self):
        tools = self.make_copy()
        copy = tools.parent.parent
        self.assertTrue(tools.is_dir())
        for name in ("pipeline.json", "run.sh", "scripts"):
            self.assertFalse((copy / name).exists(), name)
        self.assertNotEqual(self.src.resolve(), copy.resolve())

    def test_pipeline_runs_from_tree_with_no_claude_safe_files(self):
        tools = self.make_copy()
        project = self.make_project()
        out = self.run_probe(tools, project)
        self.assertEqual(out["import_failures"], [])
        self.assertGreater(out["imported"], 100)
        self.assertEqual(out["new_name_problems"], [])
        self.assertTrue(out["existing_name_problems"], "a name that already exists must be flagged")
        self.assertEqual(out["gate_mode"], "--ext")
        self.assertEqual(out["header_modes"], ["--ext", "--pytest"])
        self.assertEqual(out["launch_rc"], 0)
        self.assertEqual(len(out["launch_spawned"]), 1)
        child = out["launch_spawned"][0]
        self.assertEqual(child["marker"], out["child_marker_on"])
        self.assertEqual(child["cwd"], str(project))
        self.assertEqual(Path(child["cmd"][1]), (project / "wave.py").resolve())

    def test_changed_behaviour_tests_pass_in_a_tree_with_no_claude_safe_files(self):
        tools = self.make_copy()
        subprocess.run(["git", "init", "-q", str(tools.parent.parent)], check=True)
        files = [f"{name}.py" for name in CHANGED_BEHAVIOUR_TESTS]
        self.assertEqual([f for f in files if not (tools / "tests" / f).is_file()], [])
        env = {"PATH": os.environ.get("PATH", ""), "HOME": str(self.home), "TMPDIR": str(self.root), "CI": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        done = subprocess.run(
            [sys.executable, "-I", str(tools / "ptest.py"), *files],
            cwd=tools.parent.parent,
            env=env,
            capture_output=True,
            text=True,
            check=False,  # the exit code is asserted below, with the runner output as the message
            timeout=600,
        )
        self.assertEqual(done.returncode, 0, (done.stdout + done.stderr)[-4000:])
