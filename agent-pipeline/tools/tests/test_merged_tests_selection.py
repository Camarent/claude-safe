"""A merge runs the Test lines of its own tasks and of the earlier tasks whose files it changed; the final test runs those of every merged task once.
The merges and the final test are the real scripts on a real repo; each Test line appends its name to a log outside the repo."""

import contextlib
import io
import itertools
import json
import os
import shlex
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import merge_wave
import testrun
from audit import final_check
from pipeline import ci_final, graph, merged_tests, phases, pr_mode, pr_release, worktree, worktree_marks, worktree_merge
from pipeline.configuration import BLOCKED, DONE, FAIL, MERGE_CONFLICT_MARK, MERGED_FILES_LOG
from pipeline.tasks import parse_flags
from tests.support.gitrepo import git
from tests.support.tmpdirs import tracked_mkdtemp

STAGE = "s"
T1, T2, T3 = "task-1", "task-2", "task-3"


class Case(unittest.TestCase):
    cfg: dict = {"repo": "main", "branch_work": "dev", "worktrees": True, "gates": [{"name": "g", "cmd": "true"}]}

    def setUp(self):
        ident = {f"GIT_{w}_{k}": v for w in ("AUTHOR", "COMMITTER") for k, v in (("NAME", "t"), ("EMAIL", "t@t"))}
        env = mock.patch.dict(os.environ, ident)
        env.start()
        self.addCleanup(env.stop)
        self.t = tracked_mkdtemp()
        self.main, self.log = Path(self.t, "main"), Path(self.t, "log")
        self.work = Path(self.t, ".work", STAGE)
        self.work.mkdir(parents=True)
        self.configure()
        self.main.mkdir()
        git(self.main, "init", "-q", "-b", "dev")
        self.commit("base")
        script = Path(self.t, "check")  # `check NAME [FILE...]`: log NAME, red when one of the files holds "broken"
        script.write_text(f'#!/bin/sh\necho "$1" >> {self.log}\nshift\n[ $# = 0 ] || ! grep -q broken "$@"\n')
        script.chmod(0o755)
        for n in (1, 2, 3):
            self.brief(f"task-{n}", f"Test: {script} line-{n}\n")
        self.script = script

    def configure(self, **change):
        Path(self.t, "pipeline.local.json").write_text(json.dumps({**self.cfg, **change}))

    def brief(self, task, text):
        (self.work / f"{task}.md").write_text(text)

    def commit(self, name, text="x\n", repo=None):
        Path(repo or self.main, name).write_text(text)
        git(repo or self.main, "add", "-A")
        git(repo or self.main, "commit", "-qm", f"add {name}")

    def job(self, task, *names, text=""):
        root = Path(worktree.create(self.t, STAGE, task)["root"])
        for name in names:
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text((path.read_text() if path.exists() else "") + (text or f"{task}\n"))
        worktree_merge.commit(self.t, STAGE, task, f"feat(x): work of {task}")

    def ran(self):
        """-> the Test lines run since the last call."""
        lines = self.log.read_text().split() if self.log.exists() else []
        self.log.unlink(missing_ok=True)
        return lines

    def merge(self, *tasks, verdict=DONE):
        got, text = merge_wave.run(self.t, STAGE, list(tasks))
        self.assertEqual(got, verdict, text)
        return text

    def final(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            final_check.main(["--dir", self.t, "--stage", STAGE, *args])
        return out.getvalue()


class SelectionTest(Case):
    def merge_two(self):
        """T1 changes a, T2 changes b, each in its own merge."""
        self.job(T1, "a")
        self.merge(T1)
        self.job(T2, "b")
        self.merge(T2)
        self.ran()

    def test_a_task_that_shares_no_file_runs_only_its_own_lines(self):
        self.job(T1, "a")
        self.merge(T1)
        self.job(T2, "b")
        text = self.merge(T2)
        self.assertEqual(self.ran(), ["line-2"])
        self.assertIn("the Test lines of task-2 (1 of 2 merged tasks)", text)

    def test_a_shared_file_brings_the_lines_of_the_earlier_task_in(self):
        self.merge_two()
        self.job(T3, "a", "c")
        self.merge(T3)
        self.assertEqual(self.ran(), ["line-1", "line-3"])

    def test_a_break_of_an_earlier_task_is_red_at_the_merge_that_makes_it(self):
        self.brief(T1, f"Test: {self.script} line-1 a\n")
        self.merge_two()
        self.job(T3, "a", text="broken\n")
        self.assertIn("line-1", self.merge(T3, verdict=FAIL))

    def test_a_deleted_or_renamed_file_counts_under_its_old_name(self):
        self.merge_two()
        root = worktree.create(self.t, STAGE, T3)["root"]
        git(root, "mv", "a", "renamed")
        worktree_merge.commit(self.t, STAGE, T3, "refactor(x): move the file")
        self.merge(T3)
        self.assertEqual(self.ran(), ["line-1", "line-3"])

    def test_a_task_whose_files_are_not_known_runs(self):
        self.job(T1, "a")
        root = worktree.create(self.t, STAGE, T2)["root"]
        Path(root, "b").write_text("b\n")
        worktree_merge.commit(self.t, STAGE, T2, "feat(x): add b")
        self.commit("b", "by hand\n")  # T2 was merged by hand
        worktree_marks.mark_merged(self.t, STAGE, T2)
        self.merge(T1, T2)
        self.ran()
        self.job(T3, "c")
        self.merge(T3)
        self.assertEqual(self.ran(), ["line-2", "line-3"])

    def test_a_record_that_is_missing_or_broken_runs_every_line(self):
        for text in (None, "{", '{"tasks": []}'):
            with self.subTest(text):
                record = self.work / MERGED_FILES_LOG
                self.assertEqual(merged_tests._log(self.t, STAGE), record)
                record.unlink(missing_ok=True)
                if text is not None:
                    record.write_text(text)
                self.assertEqual(merged_tests._read(self.t, STAGE), {"tasks": {}, "green": {}, "full": {}, "commits": {}})
        self.merge_two()
        (self.work / MERGED_FILES_LOG).unlink()
        self.job(T3, "c")
        self.merge(T3)
        self.assertEqual(self.ran(), ["line-1", "line-2", "line-3"])

    def test_a_merge_that_ended_red_is_checked_with_its_fix(self):
        self.job(T1, "a")
        self.merge(T1)
        self.configure(gates=[{"name": "g", "cmd": "false"}])
        self.job(T2, "b")
        self.merge(T2, verdict=FAIL)
        self.assertEqual(self.ran(), [])  # the red gate stopped the merge before its Test lines
        self.configure()
        self.job(T3, "c")
        self.merge(T3)
        self.assertEqual(self.ran(), ["line-2", "line-3"])

    def test_a_commit_made_by_hand_between_two_merges_counts_as_changed(self):
        self.merge_two()
        self.commit("a", "by hand\n")
        self.job(T3, "c")
        self.merge(T3)
        self.assertEqual(self.ran(), ["line-1", "line-3"])

    def test_a_merge_that_stopped_half_way_leaves_the_files_of_the_task_unknown(self):
        self.job(T1, "a")
        with mock.patch.object(worktree_merge, "merge", side_effect=worktree_merge.ConflictError("x")):
            self.merge(T1, verdict=FAIL)
        self.merge(T1)
        self.job(T2, "b")
        self.merge(T2)
        self.assertEqual(self.ran(), ["line-1", "line-2"])

    def test_a_job_worktree_holds_the_merges_made_before_its_branch_started(self):
        self.job(T1, "a")
        self.job(T2, "b")
        old = worktree.create(self.t, STAGE, T2)["root"]
        self.assertFalse(merged_tests.in_checkout(self.t, STAGE, T1, old), "not merged yet")
        self.merge(T1)
        self.assertFalse(merged_tests.in_checkout(self.t, STAGE, T1, old), "its branch started before the merge")
        self.assertTrue(merged_tests.in_checkout(self.t, STAGE, T1, worktree.create(self.t, STAGE, T3)["root"]))
        self.assertFalse(merged_tests.in_checkout(self.t, STAGE, T1, os.path.join(self.t, "gone")))

    def test_a_shared_file_in_a_nested_repo_counts(self):
        inner = self.main / "inner"
        (self.main / ".gitignore").write_text("inner/\n")
        self.commit("ignore")
        inner.mkdir()
        git(inner, "init", "-q", "-b", "dev")
        self.commit("n", repo=inner)
        for task, n in ((T1, 1), (T3, 3)):
            self.brief(task, f"Predicted paths: inner/n\nTest: {self.script} line-{n}\n")
        self.job(T1, "inner/n")
        self.merge(T1)
        self.job(T2, "n")  # the same name in the outer repo is another file
        self.merge(T2)
        self.assertEqual(self.ran(), ["line-2"])
        self.job(T3, "inner/n")
        self.assertTrue(merged_tests.in_checkout(self.t, STAGE, T1, worktree.create(self.t, STAGE, T3)["root"]))
        git(inner, "commit", "-q", "--allow-empty", "-m", "later")
        record = merged_tests._read(self.t, STAGE)
        record["commits"][T1]["inner"] = git(inner, "rev-parse", "HEAD").strip()
        merged_tests._write(self.t, STAGE, record)
        self.assertFalse(merged_tests.in_checkout(self.t, STAGE, T1, worktree.create(self.t, STAGE, T3)["root"]), "the nested repo lacks the merge")
        self.merge(T3)
        self.assertEqual(self.ran(), ["line-1", "line-3"])

    def test_without_a_script_final_test_every_merge_runs_all_lines(self):
        cases: tuple[tuple[str, dict, str], ...] = (("no gates", {"gates": []}, ""), ("no final test", {}, "flags: no-test\n"))
        for case, change, header in cases:
            with self.subTest(case):
                self.configure(**change)
                (self.work / "TASKS.md").write_text(header)
                chosen, _ = merged_tests.selected(self.t, STAGE, {**self.cfg, **change}, str(self.main), [T3])
                self.assertEqual(chosen, [])
                with mock.patch.object(merged_tests, "merged_set", return_value=[T1, T2, T3]):
                    chosen, count = merged_tests.selected(self.t, STAGE, {**self.cfg, **change}, str(self.main), [T3])
                self.assertEqual((chosen, count), ([T1, T2, T3], 3))

    def test_the_report_has_the_seconds_of_every_part(self):
        self.job(T1, "a")
        with mock.patch.object(merge_wave, "CLOCK", side_effect=itertools.count(0, 2)):
            text = self.merge(T1)
        for part in ("settle and refresh", "squash merges", "merged tests", "removal"):
            self.assertRegex(text, rf"(?m)^{part}: 2\.0s$")
        self.assertRegex(text, r"(?m)^whole merge: \d+\.0s$")

    def test_a_red_report_has_the_seconds_of_the_part_that_stopped_it(self):
        self.brief(T1, f"Test: {self.script} line-1 a\n")
        self.job(T1, "a", text="broken\n")
        self.job(T2, "b")
        text = self.merge(T1, T2, verdict=FAIL)
        self.assertRegex(text, r"(?m)^merged tests: \d+\.\ds$")
        self.assertRegex(text, r"(?m)^whole merge: \d+\.\ds$")


SHARED = "test_all.py"


class SharedTestFile(Case):
    """Two tasks that ran side by side, each with its own source file and a new test in SHARED (plan_edges.task_conflict lets them start together)."""

    def setUp(self):
        super().setUp()
        self.configure(affected_test_cmd={"*": f"{self.script} {{files}}"})  # the patterns that make a test file name count
        self.commit(SHARED, "".join(f"line {n}\n" for n in range(20)))
        rows = "".join(f"- {t} work - review: task\n" for t in (T1, T2))
        (self.work / "TASKS.md").write_text(f"# Stage: s\nflags: no-audit no-retro no-index no-push no-clean\nGraph: depends\n\n## Tasks\n{rows}\n## Graph\n")
        for n, task in ((1, T1), (2, T2)):
            self.brief(task, f"Predicted paths: {task}.py, {SHARED}\nTest: {self.script} line-{n} {SHARED}\n")
        self.assertEqual(self.dispatched([]), [T1, T2])
        for task in (T1, T2):
            worktree.create(self.t, STAGE, task)  # both start from the same commit

    def work_of(self, task, *, at):
        """TASK adds its source file and one test line at line AT of SHARED."""
        path = Path(worktree.create(self.t, STAGE, task)["root"], SHARED)
        lines = path.read_text().splitlines(keepends=True)
        path.write_text("".join([*lines[:at], f"test of {task}\n", *lines[at:]]))
        self.job(task, f"{task}.py")

    def dispatched(self, events):
        """-> the steps the driver starts next after EVENTS."""
        (self.work / "orch.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
        off = {name: mock.Mock(return_value=False) for name in ("has_origin", "pr_active", "gh_down", "sweep_active")}
        with mock.patch.multiple(pr_mode, direct_flow=mock.Mock(return_value=True), **off), mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"}):
            got = graph.decide(SimpleNamespace(dir=self.t, stage=STAGE))
        return [d["task"] for d in got.get("dispatches", [])]

    def test_both_tests_land_and_the_lines_of_both_tasks_run(self):
        self.work_of(T1, at=3)
        self.work_of(T2, at=17)
        self.merge(T1)
        self.ran()
        self.merge(T2)
        text = (self.main / SHARED).read_text()
        self.assertIn(f"test of {T1}\n", text)
        self.assertIn(f"test of {T2}\n", text)
        self.assertEqual(self.ran(), ["line-1", "line-2"])

    def test_a_textual_conflict_goes_to_the_conflict_resolve_step(self):
        self.work_of(T1, at=20)
        self.work_of(T2, at=20)
        self.merge(T1)
        report = self.work / "merge.md"
        report.write_text(f"VERDICT: {FAIL}\n{self.merge(T2, verdict=FAIL)}")
        self.assertIn(MERGE_CONFLICT_MARK, report.read_text())
        self.assertNotIn(f"test of {T2}", (self.main / SHARED).read_text())
        events = []
        for i, (task, role, verdict) in enumerate(
            [
                (T1, "dev", DONE),
                (T1, "reviewer", "PASS"),
                ("merge-b1", "script", DONE),
                (T2, "dev", DONE),
                (T2, "reviewer", "PASS"),
                ("merge-b2", "script", FAIL),
            ]
        ):
            members = {"tasks": [T1 if task == "merge-b1" else T2]} if role == "script" else {}
            events.append({"ev": "dispatch", "task": task, "id": f"a{i}", "role": role, "agent": role, "model": None, **members})
            events.append({"ev": "report", "task": task, "id": f"a{i}", "role": role, "verdict": verdict, "file": str(report)})
        self.assertEqual(self.dispatched(events), ["merge-fix-b2"])


class FinalTest(Case):
    def merge_three(self, text=""):
        for task, name in ((T1, "a"), (T2, "b"), (T3, "c")):
            self.job(task, name, text=text)
            self.merge(task)
        self.ran()

    def test_the_final_test_runs_the_lines_of_every_merged_task_once(self):
        self.merge_three()
        out = self.final()
        self.assertTrue(out.startswith("VERDICT: DONE\n4 of 4 commands passed"), out)
        self.assertEqual(self.ran(), ["line-1", "line-2", "line-3"])
        self.assertRegex(out, r"Test lines of 3 merged tasks: \d+\.\ds")

    def test_a_line_already_green_on_this_tree_does_not_run_again(self):
        line = f"{self.script} line-1"
        self.configure(gates=[{"name": "g", "cmd": line}])  # the final gate is the Test line of T1
        self.merge_three()
        out = self.final()
        self.assertTrue(out.startswith("VERDICT: DONE"), out)
        self.assertEqual(self.ran(), ["line-1", "line-2", "line-3"])  # line-1 once: by the gate

    def test_one_report_names_every_red_line(self):
        self.merge_three(text="broken\n")
        for n, name in ((1, "a"), (2, "b")):
            self.brief(f"task-{n}", f"Test: {self.script} line-{n} {name} && {self.script} after-{n}\n")
        out = self.final()
        self.assertTrue(out.startswith("VERDICT: FAIL\n2 of 4 commands passed"), out)
        self.assertEqual(self.ran(), ["line-1", "line-2", "line-3"])  # nothing after a red part of its own line
        for word in ("line-1 a", "line-2 b"):
            self.assertIn(word, out)

    def test_a_red_gate_leaves_the_lines_for_the_run_before_landing(self):
        self.merge_three()
        self.configure(gates=[{"name": "g", "cmd": "false"}])
        out = self.final()
        self.assertIn("gate g: FAILED", out)
        self.assertIn("Test lines of the merged tasks: not run, a gate is red", out)
        self.assertEqual(self.ran(), [])

    def test_gates_only_runs_no_line_and_lines_only_runs_no_gate(self):
        self.configure(gates=[{"name": "g", "cmd": f"{self.script} gate"}])
        self.merge_three()
        self.assertTrue(self.final("--gates-only").startswith("VERDICT: DONE\n1 of 1 commands passed"))
        self.assertEqual(self.ran(), ["gate"])
        self.assertTrue(self.final("--lines-only").startswith("VERDICT: DONE\n3 of 3 commands passed"))
        self.assertEqual(self.ran(), ["line-1", "line-2", "line-3"])

    def test_the_lines_do_not_run_again_until_a_commit_moves_the_stage(self):
        self.merge_three()
        self.final()
        self.ran()
        self.assertIn("nothing changed since they were all green", self.final("--lines-only"))
        self.assertEqual(self.ran(), [])
        self.commit("d")
        self.final("--lines-only")
        self.assertEqual(self.ran(), ["line-1", "line-2", "line-3"])

    def test_a_docs_only_change_still_runs_the_full_set(self):
        self.commit("guide.md", "good\n")
        self.brief(T1, f"Test: {self.script} line-1 guide.md\n")
        self.merge_three()
        self.final()
        self.ran()
        self.commit("guide.md", "broken\n")
        self.assertTrue(self.final("--lines-only").startswith("VERDICT: FAIL"))
        self.assertEqual(self.ran(), ["line-1", "line-2", "line-3"])

    def test_a_commit_made_during_the_run_is_not_taken_as_tested(self):
        self.merge_three()
        real = testrun.run_every_merged_line

        def run(*args):
            self.commit("meanwhile")
            return real(*args)

        with mock.patch.object(testrun, "run_every_merged_line", run):
            self.final("--lines-only")
        self.ran()
        self.final("--lines-only")
        self.assertEqual(self.ran(), ["line-1", "line-2", "line-3"])

    def bump(self):
        cfg = {**self.cfg, "branch_release": "master", "release": {"version_files": [{"path": "VERSION", "pattern": r"(?P<version>\d+\.\d+\.\d+)"}]}}
        note = pr_release.version_bump(self.t, str(self.main), cfg, STAGE, "dev")
        self.assertIn("bump", note)
        self.assertEqual((self.main / "VERSION").read_text(), "1.0.1\n")

    def test_the_version_bump_runs_no_line_and_hides_no_other_commit(self):
        (self.work / "TASKS.md").write_text("release: patch\n")
        self.commit("VERSION", "1.0.0\n")
        git(self.main, "branch", "master")
        self.merge_three()
        for case, names, lines in (("after a green run", (), []), ("with a commit before it", ("d",), ["line-1", "line-2", "line-3"])):
            with self.subTest(case):
                self.final()
                self.ran()
                for name in names:
                    self.commit(name)
                self.bump()
                self.final("--lines-only")
                self.assertEqual(self.ran(), lines)
                git(self.main, "reset", "-q", "--hard", "HEAD~1")

    def test_a_line_that_cannot_run_blocks(self):
        self.merge_three()
        self.brief(T1, "Test: no-such-command-here x\n")
        out = self.final()
        self.assertTrue(out.startswith("VERDICT: BLOCKED"), out)
        self.assertIn("no-such-command-here", out)

    def test_green_ci_does_not_stand_in_for_the_lines(self):
        self.merge_three()
        with mock.patch.object(ci_final, "read", return_value=(DONE, "ci is green")):
            out = self.final("--ci", "x")
        self.assertTrue(out.startswith("VERDICT: DONE\n3 of 3 commands passed"), out)
        self.assertIn("ci is green", out)
        self.assertEqual(self.ran(), ["line-1", "line-2", "line-3"])

    def test_red_or_blocked_ci_runs_no_line(self):
        self.merge_three()
        for word in (FAIL, BLOCKED):
            with self.subTest(word), mock.patch.object(ci_final, "read", return_value=(word, "ci text")):
                self.assertEqual(self.final("--ci", "x"), f"VERDICT: {word}\nci text\n")
        self.assertEqual(self.ran(), [])

    def test_one_merged_task_runs_no_line_again(self):
        self.job(T1, "a")
        self.merge(T1)
        self.assertTrue(self.final().startswith("VERDICT: DONE\n1 of 1 commands passed"))
        self.assertEqual(self.ran(), [])

    def test_an_unreadable_record_of_merged_tasks_blocks(self):
        self.merge_three()
        worktree_marks.merged_log(self.t, STAGE).write_text("{")
        self.assertRegex(self.final(), r"^VERDICT: BLOCKED\n.*unreadable")


class PhasesTest(Case):
    """The real step order of a stage end; its script steps of final_check really run, every other step reports DONE."""

    def drive(self, on_step=lambda _sid: None, pr=False, verdicts=None):
        """-> [(step id, verdict)] of the stage end. ON_STEP(step id) runs before the step, as the merges of a fix round do."""
        a = SimpleNamespace(stage=STAGE, dir=self.t, feature=None)
        flags = {**parse_flags(os.path.join(self.t, "none")), "audit": False, "index": False, "push": False, "release": False, "publish": False}
        evs: list[dict] = []
        out: list[tuple[str, str]] = []
        with mock.patch.object(phases.pr_mode, "pr_active", return_value=pr), mock.patch.object(phases.pr_mode, "gh_down", return_value=False):
            for group in phases.final_phases(a, flags, [{"id": T1}, {"id": T2}, {"id": T3}], evs):
                for st in group:
                    on_step(st["id"])
                    verdict = (verdicts or {}).get(st["id"], DONE)
                    words = shlex.split(st["prompt"]) if st["agent"] == "script" else []
                    if any(w.endswith("final_check.py") for w in words):
                        got = io.StringIO()
                        with contextlib.redirect_stdout(got):
                            final_check.main(words[next(i for i, w in enumerate(words) if w.endswith("final_check.py")) + 1 :])
                        verdict = got.getvalue().split("\n")[0].removeprefix("VERDICT: ")
                    out.append((st["id"], verdict))
                    evs.append({"ev": "dispatch", "task": st["id"], "id": st["id"]})
                    evs.append({"ev": "report", "task": st["id"], "id": st["id"], "verdict": verdict, "file": "/r/x.md"})
        return out

    def merge_two(self):
        self.brief(T1, f"Test: {self.script} line-1 src.txt\n")
        self.commit("src.txt", "good\n")
        for task, name in ((T1, "a"), (T2, "b")):
            self.job(task, name)
            self.merge(task)
        self.ran()

    def break_src(self):
        self.job(T3, "src.txt", text="broken\n")
        self.merge(T3)  # T1 only reads the file, so the merge cannot know
        self.assertEqual(self.ran(), ["line-3"])

    def test_a_break_by_a_task_merged_after_the_final_test_is_red_before_landing_and_gets_a_fix_round(self):
        self.merge_two()

        def on_step(sid):
            if sid == "plan-vs-changes":  # stands for any fix round after the final test
                self.assertEqual(self.ran(), ["line-1", "line-2"])
                self.break_src()
            if sid == "fix-plan-test-lines":
                self.ran()
                self.commit("src.txt", "good again\n")

        steps = self.drive(on_step)
        late = steps[[s for s, _ in steps].index("plan-vs-changes") + 1 :][:3]
        self.assertEqual(late, [("test-lines", FAIL), ("fix-plan-test-lines", DONE), ("test-lines-2", DONE)])
        self.assertEqual(self.ran(), ["line-1", "line-2", "line-3"])

    def test_nothing_runs_twice_when_nothing_moved(self):
        self.merge_two()
        steps = self.drive()
        self.assertIn(("test-lines", DONE), steps)
        self.assertEqual(self.ran(), ["line-1", "line-2"])

    def test_a_fix_round_of_the_pr_is_checked_before_the_pr_is_ready_again(self):
        self.merge_two()

        def on_step(sid):
            if sid == "fix-plan-pr-1":
                self.ran()
                self.break_src()

        ids = self.drive(on_step, pr=True, verdicts={"pr-ready": FAIL})
        at = ids.index(("fix-plan-pr-1", DONE))
        self.assertEqual(ids[at + 1], ("test-lines-pr-1", FAIL))
        self.assertLess(at + 1, [s for s, _ in ids].index("pr-ready-2"))

    def test_a_stage_whose_merges_run_every_line_has_no_such_step(self):
        self.configure(gates=[])
        self.assertNotIn("test-lines", [s for s, _ in self.drive()])


if __name__ == "__main__":
    unittest.main()
