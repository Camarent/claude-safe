"""The shared pipeline runs from a tree with no claude-safe files: agent-pipeline copied alone, a small git project beside it, no scripts/, run.sh or pipeline.json of this repo.

A probe runs in a child `python3 -I` with a temp HOME, so nothing it imports or reads comes from this checkout.
The tests of the changed pipeline behaviour then run again from the same kind of copy."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Mapping
from pathlib import Path

from repo_layout import pipeline_src, repo_root

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import worker_pool
from pipeline.configuration import ENV_TEST_WORKERS
from pipeline.configuration.gate_runs import ENV_WORKERS_HELD
from pipeline.util import script_timeout
from tests.support.gitrepo import fresh_repo

RERUN_LIMIT_SHARE = 2 / 3  # of the time limit of a merge or full gate: a hung rerun ends first, and this test reports it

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


def no_fixer(stage, asks, reports, brief=""):
    raise AssertionError("a clean run must not start the fixer")


out["launch_rc"] = fixer_launch.launch(
    ["run", "F", "--dir", str(project)], str(project / "wave.py"), {"HOME": os.environ["HOME"]}, spawn=fake_spawn, make_fixer=lambda work_dir: no_fixer
)
out["launch_spawned"] = spawned
out["child_marker_on"] = FIXER_CHILD_ON
print(json.dumps(out))
"""

# Tests that name a file only claude-safe has (run.sh, entrypoint.sh, scripts/lint-tools.sh, scripts/pipeline_auto.py) cannot run in a bare copy: they stay out.
# So do tests that locate this repo's root, read its docs/ or .ruff-baseline, or run its cs-* commands.
CLAUDE_SAFE_ONLY = re.compile(r"run\.sh|entrypoint\.sh|lint-tools\.sh|pipeline_auto\.py|repo_root|repo_layout|docs/|\.ruff-baseline|cs-wave|cs-qrun|-m pytest")
# A test of the shared pipeline code imports a pipeline module (from pipeline... or import pipeline...).
PIPELINE_IMPORT = re.compile(r"^(from|import) pipeline\b", re.MULTILINE)

# These pass the text rule above but still fail in a bare copy: they reach a claude-safe layout through a helper
# (repo_root/repo_layout-style path walks, pipeline.json or scripts/ lookup above the copy) with no textual marker.
NEEDS_CLAUDE_SAFE = (
    "test_ci_drift.py",
    "test_claude_gh_trap.py",
    "test_configuration_settings_p4.py",
    "test_dev_sh_gate_lists.py",
    "test_dev_sh_sync.py",
    "test_docs_step_links.py",
    "test_finaltest_flaky.py",
    "test_gate_cov_exit.py",
    "test_gate_time_config.py",
    "test_gates_final.py",
    "test_image_pins.py",  # reads the Dockerfiles, which only claude-safe has
    "test_install_check.py",
    "test_backlog_clear_7_gates.py",
    "test_lead_returns.py",
    "test_line_length_gate.py",  # test_real_rules_list_holds_e501 reads the repo-root pyproject.toml and ruff baseline; the copy has neither
    "test_lp_wiring.py",
    "test_ops_preflight.py",
    "test_ptest_merge_only.py",
    "test_public_words_repo.py",
    "test_queue_isolation.py",  # runs every test_backlog_*.py file, among them ones that read run.sh, scripts/ and the Dockerfile
    "test_release_selfcfg.py",
    "test_ruff_baseline_plr0913.py",
    "test_skip_timed_out.py",
    "test_sync_prune.py",
    "test_sync_pycache.py",
    "test_sync_script.py",  # tests scripts/sync-claude-config.sh, which only claude-safe has
    "test_vibe_bakeoff.py",
    "test_wt.py",
)


def changed_behaviour_tests(tests_dir: Path) -> list[str]:
    """Return the test file names of tests_dir that a bare copy can run: every test_*.py whose text names no claude-safe-only file.

    Rule, no list and no git history: this file itself is left out, so the copy does not run it again.
    NEEDS_CLAUDE_SAFE drops the files that only a claude-safe layout can serve."""
    names = []
    for path in sorted(tests_dir.glob("test_*.py")):
        text = path.read_text(encoding="utf-8")
        if path.name == Path(__file__).name or path.name in NEEDS_CLAUDE_SAFE or CLAUDE_SAFE_ONLY.search(text) or not PIPELINE_IMPORT.search(text):
            continue
        names.append(path.name)
    return names


def rerun_env(environ: Mapping[str, str], home: Path, tmpdir: Path) -> dict[str, str]:
    """Return the env of the test run in the bare copy: nothing of ENVIRON but PATH and the test workers this run holds.

    Without the mark ENV_WORKERS_HELD the inner run asks the host's worker pool for workers of its own. In a full suite the outer run holds them, so the
    inner run waits WORKER_WAIT_MAX_S and then runs every file one after the other. A run of this file alone holds one worker, too few for the hundreds of
    files of the rerun: then the inner run does ask the pool."""
    shared = () if environ.get(ENV_TEST_WORKERS) == "1" else (ENV_WORKERS_HELD, ENV_TEST_WORKERS)
    return {
        "PATH": environ.get("PATH", ""),
        **{name: environ[name] for name in shared if name in environ},
        "HOME": str(home),
        "TMPDIR": str(tmpdir),
        "PYTHONDONTWRITEBYTECODE": "1",
        # the temp HOME has no global git identity; the child's commits need one
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@t",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@t",
    }


def scratch_base(tmpdir: str, repo: Path) -> Path:
    """Return the dir that holds the bare copy: tmpdir, unless tmpdir is the repo or sits inside it; then the repo's parent, outside the checkout."""
    base = Path(tmpdir).resolve()
    if base == repo or repo in base.parents:
        return repo.parent
    return base


class ForeignRepoTest(unittest.TestCase):
    def setUp(self):
        self.src = pipeline_src(__file__)
        self.tmp = tempfile.TemporaryDirectory(dir=scratch_base(tempfile.gettempdir(), repo_root(__file__)))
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
        project = Path(fresh_repo(str(self.root / "project"), "main"))
        (project / "a.py").write_text("def existing_fn():\n    return 1\n")
        tasks = project / "tasks"
        tasks.mkdir()
        (tasks / "t-new.md").write_text("Predicted paths: a.py\nGoal: add `new_fn` to a.py\nTest: none\n")
        (tasks / "t-old.md").write_text("Predicted paths: a.py\nGoal: add `existing_fn` to a.py\nTest: none\n")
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
        self.assertEqual(Path(child["cmd"][2]), (project / "wave.py").resolve())

    def test_scratch_copy_is_outside_checkout_when_tmpdir_is_inside(self):
        repo = repo_root(__file__)
        inside = repo / "scratch-tmp"
        base = scratch_base(str(inside), repo)
        self.assertNotEqual(base, repo)
        self.assertNotIn(repo, base.parents)
        self.assertEqual(scratch_base(str(self.root), repo), self.root.resolve())

    def test_changed_behaviour_set_is_derived_from_the_tree(self):
        names = changed_behaviour_tests(Path(__file__).resolve().parent)
        self.assertTrue(names)
        self.assertIn("test_plan_insert.py", names)
        self.assertIn("test_pr_body.py", names)
        self.assertNotIn("test_foreign_repo.py", names)
        self.assertNotIn("test_pipeline_auto.py", names)
        self.assertNotIn("test_shared_wiring.py", names)
        self.assertFalse(set(NEEDS_CLAUDE_SAFE) & set(names))

    def test_needs_claude_safe_names_listed_once(self):
        self.assertEqual(len(NEEDS_CLAUDE_SAFE), len(set(NEEDS_CLAUDE_SAFE)))

    def test_rerun_inside_a_test_run_takes_no_workers_of_its_own(self):
        outer = {"PATH": "/bin", ENV_WORKERS_HELD: "1", ENV_TEST_WORKERS: "3", "PIPELINE_OTHER": "x"}
        env = rerun_env(outer, self.home, self.root)
        pool = self.root / "pool"
        with worker_pool.held(env, worker_pool.Host(base=str(pool))) as extra:
            self.assertEqual(extra, {})
            self.assertFalse(pool.exists(), "the rerun asked the pool for workers the outer run holds")
        self.assertEqual(env[ENV_TEST_WORKERS], "3")
        self.assertNotIn("PIPELINE_OTHER", env)
        self.assertNotIn(ENV_WORKERS_HELD, rerun_env({"PATH": "/bin"}, self.home, self.root))

    def test_rerun_inside_a_run_with_one_worker_asks_the_pool(self):
        env = rerun_env({ENV_WORKERS_HELD: "1", ENV_TEST_WORKERS: "1"}, self.home, self.root)
        self.assertFalse({ENV_WORKERS_HELD, ENV_TEST_WORKERS} & set(env))

    def test_changed_behaviour_tests_pass_in_a_tree_with_no_claude_safe_files(self):
        tools = self.make_copy()
        subprocess.run(["git", "init", "-q", str(tools.parent.parent)], check=True)
        files = changed_behaviour_tests(tools / "tests")
        self.assertEqual([f for f in files if not (tools / "tests" / f).is_file()], [])
        done = subprocess.run(
            [sys.executable, "-I", str(tools / "ptest.py"), *files],
            cwd=tools.parent.parent,
            env=rerun_env(os.environ, self.home, self.root),
            capture_output=True,
            text=True,
            check=False,  # the exit code is asserted below, with the runner output as the message
            timeout=RERUN_LIMIT_SHARE * script_timeout(),  # only ends a hung run: the time of a good one depends on the load and the worker count
        )
        self.assertEqual(done.returncode, 0, (done.stdout + done.stderr)[-4000:])
