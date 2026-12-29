"""No task-wave word in a new plan, a step id or a record: one stage run end to end with fake sessions in a temp repo, then a search of
the files it wrote under the stage folder, the fix-step prompt of that stage, and the agent, practice, command, skill, orchestrator and doc files.
"""

import io
import json
import os
import re
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from orch_harness import PhaseHarness, start_index_patch, stop_index_patch
from pipeline import audit_phases, cli_plan, pr_mode, steps_phase
from tests.isolated import isolate_cwd
from tests.support.tmpdirs import tracked_mkdtemp

CHECKOUT = Path(__file__).resolve().parents[3]  # agent-pipeline/tools/tests -> the checkout root
MAX_CALLS = 200  # bound on `next` calls for one run: a run that never reaches `done` fails instead of looping
FLAGS = "no-index no-push no-clean no-retro"  # the stage run skips the index, push, clean and retro steps
GRAPH_EXCEPTIONS = ("graph_legacy",)  # the only named exception: the old-plan reader and its tests keep the old words
NAME_RE = re.compile(
    r"cs-merge-wave|cs-wave|--(?:close|max)-waves?|--wave-[\w-]+|(?<![\w-])wave\.(?:py|lock)|wave-cost|retro_waves\.py"
)  # exact tool, command, flag, file and metric names that hold the word (cs-wave, --close-wave, wave.lock, wave-cost), removed before a search
WAVE_RE = re.compile(r"(?i:\bwaves?\b|merge-w\d+)|\bW\d+\b")  # a task-wave word, a merge-w<N> id or a Wn token
VERDICT = {"reviewer": "PASS", "tester": "PASS", "web-tester": "PASS", "arch-auditor": "CLEAN", "sec-auditor": "CLEAN", "ux-reviewer": "CLEAN"}
TASKS_BATCH = [
    {"id": "1", "title": "First", "paths": "a/x.py", "test": "echo ok", "done": "ok"},
    {"id": "2", "title": "Second", "paths": "b/y.py", "test": "echo ok", "done": "ok", "depends": "1"},
]


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


def wave_hits(text: str) -> list[str]:
    """-> the task-wave words of TEXT, after the graph_legacy token and the tool and command names are removed; the rest of a line is still searched."""
    for name in GRAPH_EXCEPTIONS:
        text = text.replace(name, " ")
    return WAVE_RE.findall(NAME_RE.sub(" ", text))


def files_under(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.is_file())


class NoTaskWaveRun(PhaseHarness, unittest.TestCase):
    """stage-init, batch, task --before, check, then the driver to done: the files the run writes carry no task-wave word."""

    def setUp(self):
        for name, val in (("has_origin", True), ("pr_active", False), ("gh_down", False), ("direct_flow", True), ("sweep_active", False)):
            pa = mock.patch.object(pr_mode, name, return_value=val)
            pa.start()
            self.addCleanup(pa.stop)
        head = mock.patch.object(steps_phase, "_branch_head", return_value="f00dbeef" + "0" * 32)
        head.start()
        self.addCleanup(head.stop)
        home = tracked_mkdtemp()  # the run starts processes: a scratch HOME, never the real one
        env = mock.patch.dict(os.environ, {"HOME": home})
        env.start()
        self.addCleanup(env.stop)
        self.d = isolate_cwd(self)
        Path(self.d, "pipeline.json").write_text(
            json.dumps({"gate": False, "testrun": False, "qualityrun": False, "small_batch_audit_max_tasks": 0}), encoding="utf-8"
        )
        Path(self.d, "AUDIT.md").write_text("", encoding="utf-8")
        for args in (
            ["init", "-q"],
            ["-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init"],
            ["branch", "job/s/task-1"],
            ["branch", "job/s/task-2"],
            ["branch", "job/s/task-3"],
        ):  # a git repo with a job branch per task: the merge batch finds work to merge
            subprocess.run(["git", "-C", self.d, *args], check=True)
        self.w = Path(self.d, ".work", "s")
        os.makedirs(Path(self.w, "reports"))

    def plan(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = cli_plan.main([*argv, "--dir", self.d])
        self.assertEqual(rc, 0, out.getvalue() + err.getvalue())
        return out.getvalue()

    def build_stage(self):
        self.plan("stage-init", "--stage", "s", "--goal", "g", "--flags", FLAGS)
        batch = Path(self.d, "batch.json")  # outside the stage folder: an input, not a file the run writes
        batch.write_text(json.dumps(TASKS_BATCH), encoding="utf-8")
        self.plan("batch", "--stage", "s", "--file", str(batch))
        self.plan("task", "--stage", "s", "--before", "2", "--title", "Between", "--paths", "c/z.py", "--test", "echo ok", "--done", "ok")
        self.plan("check", "--stage", "s")

    def drive(self):
        """Dispatch and answer every batch until `next` says done; every answer is a fake session, no model runs."""
        for _ in range(MAX_CALLS):
            r = self.go("next")
            if r["action"] == "done":
                return
            self.assertEqual(r["action"], "dispatch", r)
            for d in r["dispatches"]:
                self.answer(d, f"VERDICT: {VERDICT.get(d['agent'], 'DONE')}")
        self.fail("the stage run did not reach done")

    def test_run_writes_no_task_wave_word(self):
        self.build_stage()
        self.drive()
        log = [json.loads(x) for x in Path(self.w, "orch.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
        self.assertGreaterEqual(len([x for x in log if x["ev"] == "dispatch"]), 2)
        self.assertTrue(any(x.get("task") == "merge-b1" for x in log), "the run never reached a merge-b1 step")
        tasks = Path(self.w, "TASKS.md").read_text(encoding="utf-8")
        self.assertIn("task-2", tasks)
        self.assertIn("depends: task-1", tasks)
        written = files_under(self.w)
        self.assertGreater(len(written), 3, "the run wrote too few files to search")
        hits = {str(p): wave_hits(p.read_text(encoding="utf-8", errors="replace")) for p in written}
        self.assertEqual({k: v for k, v in hits.items() if v}, {})

    def test_fix_step_prompt_has_no_task_wave_word(self):
        self.build_stage()
        a = type("A", (), {"dir": self.d, "stage": "s"})()
        step = audit_phases.fix_step(a, [], "fix-1", ["reports/report-x.md"], "the check failed.", "sec", "fix it")
        self.assertEqual(wave_hits(step["prompt"]), [])

    def test_injected_wave_word_is_found(self):
        d = tracked_mkdtemp()
        Path(d, "TASKS.md").write_text("wave 1: task-1\n", encoding="utf-8")
        hits = {str(p): wave_hits(p.read_text(encoding="utf-8")) for p in files_under(Path(d))}
        self.assertTrue(any(hits.values()))

    def test_wave_number_token_is_found(self):
        self.assertEqual(wave_hits("wave-2: task-3"), ["wave"])
        self.assertEqual(wave_hits("see cs-wave and wave-2: task-3"), ["wave"])

    def test_graph_legacy_line_still_searched(self):
        self.assertEqual(wave_hits("graph_legacy reads the wave 1 plan"), ["wave"])


class TaskWaveDocs(unittest.TestCase):
    """The agent files, practices, commands, skills, the orchestrator file, the READMEs and the module and architecture docs (by glob) hold no task-wave word."""

    def doc_files(self):
        pats = ("agent-pipeline/**/*.md", "docs/**/*.md", "README.md", "*/README.md")
        found = {p for pat in pats for p in CHECKOUT.glob(pat) if p.is_file()}
        return sorted(p for p in found if not any(part.startswith(".") or part in GRAPH_EXCEPTIONS for part in p.relative_to(CHECKOUT).parts))

    def test_docs_hold_no_task_wave_word(self):
        docs = self.doc_files()
        self.assertTrue(docs, "the glob found no doc files")
        flagged = {str(p.relative_to(CHECKOUT)): wave_hits(p.read_text(encoding="utf-8", errors="replace")) for p in docs}
        self.assertEqual({k: v for k, v in flagged.items() if v}, {})


if __name__ == "__main__":
    unittest.main()
