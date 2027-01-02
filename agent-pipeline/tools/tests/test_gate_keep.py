"""gate_keep.plan: a check stands on an earlier pass only when nothing that the record knows has changed, and a check inside another one does not run beside it."""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import qrun
from pipeline import gate_keep, gate_record
from pipeline.configuration import (
    ENV_GATE_KIND,
    ENV_GATE_RUN,
    ENV_QRUN_NO_RECORD,
    GATE_KEPT_MAX_AGE_S,
    GATE_KIND_FULL,
    GATE_KIND_MERGE,
    GATE_KIND_MUTATION,
    GATE_KIND_TASK,
    ConfigError,
)
from pipeline.configuration.project import GATE_CONTAINS_KEY, gate_parts, project
from tests.support.gate_record import gate_pass, gate_run, make_repo
from tests.support.gitrepo import git

UNIT, FULL = "make unit", "make full"


def check(name, cmd, *contains, **more):
    return {"name": name, "cmd": cmd, **({GATE_CONTAINS_KEY: list(contains)} if contains else {}), **more}


class Case(unittest.TestCase):
    """A repo with one committed file; `green` records a pass there, `kept` says which checks then need no run."""

    cfg: dict = {"gates": [check("unit", UNIT)]}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.repo = make_repo(str(self.tmp / "repo"), {"a.txt": "1", "b.txt": "1"})
        self.log = Path(self.repo, ".git", gate_record.RECORD_FILE)

    def green(self, *cmds, **kw):
        """A gate run that finished green."""
        return gate_pass(self.repo, *(cmds or (UNIT,)), **kw)

    def red(self, cmd=UNIT, rc=1, **kw):
        gate_run(self.repo, cmd, rc, **kw)

    def kept(self, cfg=None, repo=None, **kw):
        cfg = cfg or self.cfg
        return list(gate_keep.plan(cfg, [*cfg["gates"], *cfg.get("gates_merge", [])], repo or self.repo, **kw).kept)

    def write(self, name, text, repo=None):
        Path(repo or self.repo, name).write_text(text, encoding="utf-8")

    def qrun(self, *argv, folder="", **env):
        """Run `cs-qrun ARGV` for real in FOLDER of the repo, with the variables ENV -> its exit code."""
        names = (ENV_QRUN_NO_RECORD, ENV_GATE_KIND, ENV_GATE_RUN)
        here = os.getcwd()
        with mock.patch("builtins.print"), mock.patch.dict(os.environ):
            for name in names:
                os.environ.pop(name, None)
            os.environ.update(env)
            os.chdir(Path(self.repo, folder))
            try:
                return qrun.main(list(argv))
            finally:
                os.chdir(here)

    def edit_record(self, **change):
        """Change the fields of the last record; None takes the field out."""
        *before, last = self.log.read_text(encoding="utf-8").splitlines()
        row = {k: v for k, v in {**json.loads(last), **change}.items() if v is not None}
        self.log.write_text("\n".join([*before, json.dumps(row)]) + "\n", encoding="utf-8")


class KeyTest(Case):
    def test_a_pass_on_this_tree_is_kept(self):
        self.green()
        self.assertEqual(self.kept(), [UNIT])

    def test_the_tree_counts_and_not_the_commit(self):
        self.green()
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "same files, new commit")
        self.assertEqual(self.kept(), [UNIT])
        self.write("a.txt", "2")
        git(self.repo, "commit", "-qam", "other files")
        self.assertEqual(self.kept(), [])

    def test_another_command_under_the_same_name_runs(self):
        self.green()
        self.assertEqual(self.kept({"gates": [check("unit", UNIT + " --all")]}), [])

    def test_another_test_env_runs(self):
        self.green(env={"A": "1"})
        self.assertEqual(self.kept({**self.cfg, "test_env": {"A": "1"}}), [UNIT])
        self.assertEqual(self.kept({**self.cfg, "test_env": {"A": "2"}}), [])
        self.assertEqual(self.kept(), [])

    def test_another_path_runs_when_the_caller_asks_for_one(self):
        with mock.patch.dict(os.environ, {"PATH": os.environ["PATH"] + ":/other"}):
            self.green()
            there = os.environ["PATH"]
        self.assertEqual(self.kept(path=there), [UNIT])
        self.assertEqual(self.kept(path=os.environ["PATH"]), [])
        self.assertEqual(self.kept(), [UNIT])

    def test_a_pass_in_another_checkout_counts_only_where_the_caller_takes_any(self):
        other = str(self.tmp / "other")
        git(self.repo, "worktree", "add", "-q", "--detach", other)
        self.green()
        self.assertEqual(self.kept(repo=other), [UNIT])
        self.assertEqual(self.kept(repo=other, here=True), [])
        self.assertEqual(self.kept(here=True), [UNIT])

    def test_a_record_without_path_or_place_counts_only_where_they_are_not_asked_for(self):
        self.green()
        self.edit_record(path=None, place=None)
        self.assertEqual(self.kept(), [UNIT])
        self.assertEqual(self.kept(here=True), [])
        self.assertEqual(self.kept(path=os.environ["PATH"]), [])

    def test_a_checkout_that_git_cannot_name_matches_no_record(self):
        self.green()
        self.edit_record(place=None)
        with mock.patch.object(gate_record, "_place", return_value=None):
            self.assertEqual(self.kept(here=True), [])


class GateStepTest(Case):
    """Only a run that a gate step of the driver made, in the top folder, is a pass for a gate."""

    SCRIPT = "sh t.sh"

    def setUp(self):
        super().setUp()
        Path(self.repo, "web").mkdir()
        self.write("t.sh", 'exit "${CODE:-1}"\n')
        self.write("web/t.sh", "exit 0\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "a red check at the top, a green one of the same name below it")
        self.cfg = {"gates": [check("unit", self.SCRIPT)]}

    def begin(self, *cmds, kind=GATE_KIND_TASK, folder=""):
        """A gate run of CMDS at its start, in FOLDER of the repo."""
        cfg = {"gates": [check(c, c) for c in cmds]}
        return gate_keep.begin(cfg, gate_keep.without_contained(cfg, cfg["gates"]), str(Path(self.repo, folder)), kind, os.environ)

    def gate_env(self, run):
        return {k: run.env[k] for k in (ENV_GATE_KIND, ENV_GATE_RUN)}

    def test_a_run_below_the_top_folder_is_no_pass(self):
        for step in (False, True):
            with self.subTest(step=step):
                run = self.begin(self.SCRIPT, folder="web")
                env = self.gate_env(run) if step else {}
                self.assertEqual(self.qrun("sh", "-c", self.SCRIPT, folder="web", **env), 0)
                run.finish([(self.SCRIPT, 0)])
                self.assertEqual(self.kept(), [])
        self.assertEqual({r["prefix"] for r in gate_record.records(self.repo)}, {"web/"})
        self.green(self.SCRIPT)
        self.assertEqual(self.kept(), [self.SCRIPT])
        self.assertEqual(self.kept(repo=str(Path(self.repo, "web"))), [], "the gate itself would run below the top folder")

    def test_a_run_of_a_session_with_a_variable_before_the_launcher_is_no_pass(self):
        self.assertEqual(self.qrun("sh", "-c", self.SCRIPT, CODE="0"), 0)
        self.assertEqual(self.kept(), [])

    def test_a_command_inside_a_gate_run_is_no_pass_of_its_own(self):
        """A check, or the done_when of a phase, may call `cs-qrun` itself with a variable before it."""
        inner = f"CODE=0 {sys.executable} {qrun.__file__} -- {self.SCRIPT}"
        run = self.begin(inner, kind=GATE_KIND_FULL)
        self.assertEqual(self.qrun("sh", "-c", inner, **self.gate_env(run)), 0)
        run.finish([(inner, 0)])
        self.assertEqual([(r["rc"], bool(r["step"])) for r in gate_record.records(self.repo)], [(0, False), (0, True)])
        self.assertEqual(self.kept(), [])
        self.assertEqual(self.kept({"gates": [check("unit", inner)]}), [inner])

    def test_each_gate_run_has_an_id_of_its_own(self):
        self.assertNotEqual(self.begin(self.SCRIPT).env[ENV_GATE_RUN], self.begin(self.SCRIPT).env[ENV_GATE_RUN])

    def test_the_kinds_of_the_gate_steps_count_and_no_other(self):
        for kind, found in ((GATE_KIND_TASK, 1), (GATE_KIND_MERGE, 1), (GATE_KIND_FULL, 1), (GATE_KIND_MUTATION, 0), (None, 0)):
            with self.subTest(kind):
                self.log.unlink(missing_ok=True)
                self.green(self.SCRIPT, kind=kind)
                self.assertEqual(len(self.kept()), found)

    def test_a_record_without_one_of_the_fields_is_no_pass(self):
        for field in ("kind", "step", "prefix"):
            with self.subTest(field):
                self.log.unlink(missing_ok=True)
                self.green(self.SCRIPT)
                self.assertEqual(self.kept(), [self.SCRIPT])
                self.edit_record(**{field: None})
                self.assertEqual(self.kept(), [])

    def test_single_passes_stand_for_no_gate(self):
        gate_run(self.repo, self.SCRIPT)
        self.assertEqual(self.kept(), [])

    def test_a_red_run_of_a_session_takes_the_pass_back(self):
        self.green(self.SCRIPT)
        self.assertEqual(self.qrun("sh", "-c", self.SCRIPT), 1)
        self.assertEqual(self.kept(), [])


class AgeTest(Case):
    def test_a_pass_counts_up_to_the_limit_and_not_from_the_future(self):
        now = time.time()
        for age, found in ((GATE_KEPT_MAX_AGE_S - 60, True), (GATE_KEPT_MAX_AGE_S + 60, False), (-3600, False)):
            with self.subTest(age):
                self.log.unlink(missing_ok=True)
                self.green(now=now - age)
                self.assertEqual(self.kept(), [UNIT] if found else [])

    def test_an_old_pass_does_not_hide_a_younger_one_before_it_in_the_log(self):
        self.green()
        self.green(now=time.time() - GATE_KEPT_MAX_AGE_S - 60)
        self.assertEqual(self.kept(), [UNIT])


class OnlyAPassTest(Case):
    def test_a_red_killed_or_timed_out_run_is_no_pass(self):
        for rc in (1, 3, 124, 126, 127, 137, -9, None):
            with self.subTest(rc):
                self.log.unlink(missing_ok=True)
                self.red(rc=rc)
                self.assertEqual(self.kept(), [])

    def test_a_later_red_takes_the_pass_back_and_a_still_later_pass_counts(self):
        self.green()
        self.red()
        self.assertEqual(self.kept(), [])
        self.green()
        self.assertEqual(self.kept(), [UNIT])

    def test_a_red_beside_the_gate_run_takes_it_back_though_the_run_ended_later(self):
        gate = gate_keep.begin(self.cfg, gate_keep.without_contained(self.cfg, self.cfg["gates"]), self.repo, GATE_KIND_TASK, os.environ)
        step = gate.env[ENV_GATE_RUN]
        for run, found in (("another run", []), (step, [UNIT])):  # its own red before the green rerun is a flake
            with self.subTest(run):
                self.red(run=run)
                gate_run(self.repo, UNIT, run=step)
                gate.finish([(UNIT, 0)])
                self.assertEqual(self.kept(), found)
                self.log.unlink()

    def test_a_red_beside_the_gate_run_counts_though_the_clock_was_set_back(self):
        for anew in (False, True):  # the log was deleted while the gate run went on
            for red, found in ((False, [UNIT]), (True, [])):
                with self.subTest(anew=anew, red=red):
                    self.log.unlink(missing_ok=True)
                    for _ in range(3):
                        gate_run(self.repo, "make other", run="old")
                    gate = gate_keep.begin(self.cfg, gate_keep.without_contained(self.cfg, self.cfg["gates"]), self.repo, GATE_KIND_TASK, os.environ)
                    if anew:
                        self.log.unlink()
                    if red:
                        self.red(run="another run", now=time.time() - 3600)
                    gate_run(self.repo, UNIT, run=gate.env[ENV_GATE_RUN])
                    gate.finish([(UNIT, 0)])
                    self.assertEqual(self.kept(), found)

    def test_a_run_beside_an_edit_is_no_pass(self):
        before = gate_record.tree_hash(self.repo)
        self.write("a.txt", "2")
        self.green(tree=before)
        self.write("a.txt", "1")
        self.assertEqual(gate_record.tree_hash(self.repo), before)
        self.assertEqual(self.kept(), [])

    def test_a_run_that_left_a_file_is_no_pass(self):
        before = gate_record.tree_hash(self.repo)
        self.write("new.txt", "x")
        self.green(tree=before)
        os.remove(Path(self.repo, "new.txt"))
        self.assertEqual(self.kept(), [])

    def test_a_run_whose_tests_were_skipped_is_recorded_as_the_caller_sees_it(self):
        with mock.patch.object(qrun, "_report_ok", return_value=(["SKIPPED"], 3)):
            self.assertEqual(self.qrun("sh", "-c", "true", **{ENV_GATE_KIND: GATE_KIND_TASK, ENV_GATE_RUN: "x"}), 3)
        self.assertEqual([r["rc"] for r in gate_record.records(self.repo)], [3])
        self.assertEqual(self.kept({"gates": [check("unit", "true")]}), [])


class DirtyTreeTest(Case):
    def test_nothing_is_kept_in_a_checkout_with_changes(self):
        self.write("a.txt", "2")
        self.green()  # the pass is on the very files, but they are not committed
        self.assertEqual(self.kept(), [])
        git(self.repo, "commit", "-qam", "the same files, committed")
        self.assertEqual(self.kept(), [UNIT])
        self.write("new.txt", "x")
        self.assertEqual(self.kept(), [])

    def test_changes_in_a_nested_repo_count(self):
        self.write(".gitignore", "inner/\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "ignore")
        inner = make_repo(os.path.join(self.repo, "inner"), {"c.txt": "1"})
        self.green()
        self.assertEqual(self.kept(), [UNIT])
        self.write("c.txt", "2", inner)
        self.green()
        self.assertEqual(self.kept(), [])


class SubmoduleTest(Case):
    """A registered submodule in a folder that the search for nested repos passes over, with one of its own in it."""

    PLACE = "vendor/lib"

    def setUp(self):
        super().setUp()
        allow = mock.patch.dict(os.environ, {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "protocol.file.allow", "GIT_CONFIG_VALUE_0": "always"})
        allow.start()
        self.addCleanup(allow.stop)
        low = make_repo(str(self.tmp / "low"), {"w.txt": "1"})
        deep = make_repo(str(self.tmp / "deep"), {"d.txt": "1"})
        git(deep, "submodule", "add", "-q", low, "low")
        git(deep, "config", "-f", ".gitmodules", "submodule.low.ignore", "all")  # a plain `git status` shows nothing of it
        git(deep, "add", ".gitmodules")
        git(deep, "commit", "-qm", "low")
        lib = make_repo(str(self.tmp / "lib"), {"l.txt": "1"})
        git(lib, "submodule", "add", "-q", deep, "deep")
        git(lib, "commit", "-qm", "deep")
        git(self.repo, "submodule", "add", "-q", lib, self.PLACE)
        git(self.repo, "submodule", "update", "-q", "--init", "--recursive")
        git(self.repo, "commit", "-qm", "lib")

    def test_a_pass_counts_only_from_and_in_a_clean_submodule(self):
        self.green()
        self.assertEqual(self.kept(), [UNIT])
        for name in (f"{self.PLACE}/l.txt", f"{self.PLACE}/deep/d.txt", f"{self.PLACE}/deep/low/w.txt", f"{self.PLACE}/new.txt"):
            with self.subTest(name):
                self.log.unlink(missing_ok=True)
                file = Path(self.repo, name)
                old = file.read_text(encoding="utf-8") if file.exists() else None
                self.write(name, "2")
                self.green()
                self.assertFalse(self.log.exists(), "no record of a run beside the change")
                if old is None:
                    file.unlink()
                else:
                    self.write(name, old)
                self.assertEqual(self.kept(), [])
                self.green()
                self.write(name, "2")
                self.assertEqual(self.kept(), [])
                git(Path(self.repo, self.PLACE), "submodule", "foreach", "-q", "--recursive", "git checkout -q .")
                git(Path(self.repo, self.PLACE), "checkout", "-q", ".")
                git(Path(self.repo, self.PLACE), "clean", "-qf")
                self.assertEqual(self.kept(), [UNIT])

    def test_another_commit_of_it_is_no_clean_checkout(self):
        git(self.repo, "config", "-f", ".gitmodules", f"submodule.{self.PLACE}.ignore", "all")
        git(self.repo, "add", ".gitmodules")
        git(self.repo, "commit", "-qm", "git status shows nothing of it")
        self.green()
        self.assertEqual(self.kept(), [UNIT])
        lib = Path(self.repo, self.PLACE)
        git(lib, "commit", "-q", "--allow-empty", "-m", "another commit")
        self.assertIsNone(gate_record.tree_hash(self.repo), "a Test line takes no pass either")
        self.assertEqual(self.kept(), [])
        new = subprocess.run(["git", "-C", str(lib), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        git(self.repo, "update-index", "--cacheinfo", f"160000,{new},{self.PLACE}")
        self.green()
        self.assertEqual(self.kept(), [], "the index names the new commit, but it is not committed")
        git(self.repo, "commit", "-qm", "the new commit")
        self.assertEqual(self.kept(), [UNIT])

    def test_a_submodule_whose_git_folder_is_empty_gives_no_name(self):
        """Git then answers for the checkout around it."""
        dot = Path(self.repo, self.PLACE, ".git")
        dot.unlink()
        dot.mkdir()
        self.assertIsNone(gate_record.tree_hash(self.repo))

    def test_a_pass_without_an_inner_submodule_is_none_with_it(self):
        lib = Path(self.repo, self.PLACE)
        git(lib, "submodule", "deinit", "-q", "-f", "deep")
        self.green()
        self.assertEqual(self.kept(), [UNIT])
        git(self.repo, "submodule", "update", "-q", "--init", "--recursive")
        self.assertEqual(self.kept(), [])

    def test_a_submodule_that_is_not_checked_out_hinders_nothing(self):
        git(self.repo, "submodule", "deinit", "-q", "-f", self.PLACE)
        self.green()
        self.assertEqual(self.kept(), [UNIT])


class UnreadableRecordTest(Case):
    def test_a_line_that_is_no_record_takes_back_every_older_pass(self):
        for junk in (b'{"cmd": ["sh"\n', b"\xff\xfe\n", b"null\n", b'{"cmd": ["sh"'):
            with self.subTest(junk):
                self.green()
                self.assertEqual(self.kept(), [UNIT])
                with open(self.log, "ab") as f:
                    f.write(junk)
                self.assertEqual(self.kept(), [])

    def test_a_red_after_a_cut_off_line_is_read(self):
        self.green()
        with open(self.log, "ab") as f:
            f.write(b'{"cmd": ["sh"')
        self.red()
        self.assertEqual([r["rc"] for r in gate_record.records(self.repo)], [0, 1])
        self.assertEqual(self.kept(), [])

    def test_a_record_with_a_broken_time_runs_the_check(self):
        for change in ({"ts": "yesterday"}, {"ts": None}):
            with self.subTest(change):
                self.log.unlink(missing_ok=True)
                self.green()
                self.edit_record(**change)
                self.assertEqual(self.kept(), [])

    def test_no_log_and_no_repo_run_the_check(self):
        self.assertEqual(self.kept(), [])
        self.assertEqual(self.kept(repo=str(self.tmp)), [])


class PlanTest(Case):
    cfg: dict = {"gates": [check("unit", UNIT), check("full", FULL)]}

    def test_all_checks_are_kept_or_none(self):
        for passed in (UNIT, FULL):
            with self.subTest(passed):
                self.log.unlink(missing_ok=True)
                self.green(passed)
                self.assertEqual(self.kept(), [])
                self.assertEqual(gate_keep.plan(self.cfg, self.cfg["gates"], self.repo).run, [UNIT, FULL])
        self.green(UNIT, FULL)
        self.assertEqual(self.kept(), [UNIT, FULL])
        self.green(UNIT)
        self.assertEqual(self.kept(), [UNIT, FULL], "a newer run of one check does not hide it")

    def test_the_finished_run_has_the_same_commands_in_the_same_order_or_begins_with_them(self):
        more = "make more"
        for done, found in (
            ([UNIT, FULL], True),
            ([UNIT, FULL, more], True),  # nothing of `more` was there yet when these two passed
            ([FULL, UNIT], False),
            ([UNIT], False),
            ([more, UNIT, FULL], False),
            ([UNIT, more, FULL], False),
            ([[UNIT, FULL]], False),  # at the same time, not one after the other
            ([UNIT, [FULL, more]], False),
        ):
            with self.subTest(done):
                self.log.unlink(missing_ok=True)
                self.assertTrue(self.green(*done))
                self.assertEqual(self.kept(), [UNIT, FULL] if found else [])

    def test_a_run_with_a_rerun_stands_for_its_whole_list_alone(self):
        more = "make more"
        long = {"gates": [*self.cfg["gates"], check("more", more)]}
        gate = gate_keep.begin(long, gate_keep.without_contained(long, long["gates"]), self.repo, GATE_KIND_TASK, os.environ)
        for cmd, rc in ((UNIT, 1), (FULL, 0), (more, 0), (UNIT, 0), (FULL, 0), (more, 0)):  # these passes may need what `more` wrote
            gate_run(self.repo, cmd, rc, run=gate.env[ENV_GATE_RUN])
        gate.finish([(UNIT, 0), (FULL, 0), (more, 0)])
        self.assertEqual(self.kept(long), [UNIT, FULL, more])
        self.assertEqual(self.kept(), [])

    def test_a_group_is_the_same_in_any_order(self):
        cfg = {"gates": [check("unit", UNIT, parallel="g"), check("full", FULL, parallel="g")]}
        self.green([FULL, UNIT])
        self.assertEqual(self.kept(cfg), [UNIT, FULL])
        self.assertEqual(self.kept(), [])

    def finish(self, runs, results=((UNIT, 0), (FULL, 0))):
        """A gate run of both checks that left the command records RUNS and gave RESULTS -> what is kept after it."""
        self.log.unlink(missing_ok=True)
        gate = gate_keep.begin(self.cfg, gate_keep.without_contained(self.cfg, self.cfg["gates"]), self.repo, GATE_KIND_TASK, os.environ)
        for cmd, rc in runs:
            gate_run(self.repo, cmd, rc, run=gate.env[ENV_GATE_RUN])
        gate.finish(results)
        return self.kept()

    def test_only_a_run_that_ended_green_in_order_is_finished(self):
        both = [(UNIT, 0), (FULL, 0)]
        self.assertEqual(self.finish(both), [UNIT, FULL])
        self.assertEqual(self.finish([(UNIT, 1), (FULL, 0), *both]), [UNIT, FULL], "a flake, and the rerun of all from it on")
        for name, runs, results in (
            ("red", [(UNIT, 0), (FULL, 1)], [(UNIT, 0), (FULL, 1)]),
            ("the rerun of the second one was killed", [(UNIT, 1), (FULL, 0), (UNIT, 0)], [(UNIT, 0), (FULL, 137)]),
            ("the same, and the caller did not see it", [(UNIT, 1), (FULL, 0), (UNIT, 0)], both),
            ("partial", [(UNIT, 0)], [(UNIT, 0)]),
            ("the step saw a red that the log does not show", both, [(UNIT, 0), (FULL, 1)]),
            ("the step has no result of one", both, [(UNIT, 0)]),
            ("no record of one", [(UNIT, 0)], both),
            ("the last record of one is red", [*both, (FULL, 1)], both),
            ("nothing ran", [], []),
        ):
            with self.subTest(name):
                self.assertEqual(self.finish(runs, results), [])

    def test_a_pass_of_another_run_or_of_other_files_finishes_no_run(self):
        for name, change in (("another run", {"run": "another"}), ("other files", {"tree": "0" * 40, "rc": 0})):
            with self.subTest(name):
                self.log.unlink(missing_ok=True)
                gate = gate_keep.begin(self.cfg, gate_keep.without_contained(self.cfg, self.cfg["gates"]), self.repo, GATE_KIND_TASK, os.environ)
                own = {"run": gate.env[ENV_GATE_RUN]}
                gate_run(self.repo, UNIT, **own)
                gate_run(self.repo, FULL, **{**own, **change})
                if name == "other files":  # the files were others for the whole of that command, so it did not see a change
                    rows = [json.loads(line) for line in self.log.read_text().splitlines()]
                    self.log.write_text("".join(json.dumps({**r, "moved": False}) + "\n" for r in rows))
                gate.finish([(UNIT, 0), (FULL, 0)])
                self.assertEqual(self.kept(), [])

    def test_a_run_whose_files_changed_is_not_finished(self):
        before = gate_record.tree_hash(self.repo)
        for when in ("before the last command", "after it"):
            with self.subTest(when):
                self.log.unlink(missing_ok=True)
                gate = gate_keep.begin(self.cfg, gate_keep.without_contained(self.cfg, self.cfg["gates"]), self.repo, GATE_KIND_TASK, os.environ)
                run = gate.env[ENV_GATE_RUN]
                gate_run(self.repo, UNIT, run=run)
                if when.startswith("before"):
                    self.write("a.txt", "2")
                gate_run(self.repo, FULL, run=run, tree=before)
                self.write("a.txt", "1" if when.startswith("before") else "2")
                gate.finish([(UNIT, 0), (FULL, 0)])
                self.write("a.txt", "1")
                self.assertEqual(self.kept(), [])

    def test_an_error_while_it_is_written_stops_nothing(self):
        with mock.patch.object(gate_record, "append_jsonl", side_effect=OSError("disk full")):
            gate = gate_keep.begin(self.cfg, gate_keep.without_contained(self.cfg, self.cfg["gates"]), self.repo, GATE_KIND_TASK, os.environ)
            with mock.patch.object(gate_record, "_seconds_in_order", return_value={}):
                gate.finish([(UNIT, 0), (FULL, 0)])
        self.assertEqual(self.kept(), [])

    def test_a_command_listed_twice_runs(self):
        self.green()
        self.assertEqual(self.kept({"gates": [check("one", UNIT), check("two", UNIT)]}), [])

    def test_gate_reuse_off_keeps_nothing(self):
        self.green(UNIT, FULL)
        self.assertEqual(self.kept({**self.cfg, "gate_reuse": False}), [])

    def test_the_lines_and_marks_say_why_a_check_did_not_run(self):
        self.green(FULL, timing=(12.5, None))
        cfg = {"gates": [check("unit", UNIT)], "gates_merge": [check("full", FULL, "unit")]}
        plan = gate_keep.plan(cfg, [*cfg["gates"], *cfg["gates_merge"]], self.repo)
        self.assertEqual((plan.run, list(plan.kept), plan.contained), ([], [FULL], {UNIT: "full"}))
        lines = plan.lines(self.repo)
        self.assertEqual(len(lines), 3)
        self.assertRegex(lines[0], r"^all 2 checks kept from the gate run at \d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ; none ran now$")
        self.assertRegex(lines[1], r"^gate full: skipped, identical passed tree \w{40}, record .* passed at \d{4}-")
        self.assertEqual(lines[2], "gate unit: not run on its own, `full` contains it")
        marks = plan.marks()
        self.assertEqual((marks[FULL]["why"], marks[FULL]["kept_seconds"]), ("kept", 12.5))
        self.assertAlmostEqual(marks[FULL]["kept_at"], time.time(), delta=600)
        self.assertEqual(marks[UNIT], {"why": "contained", "by": "full"})

    def test_all_run_gives_no_line(self):
        self.assertEqual(gate_keep.plan(self.cfg, self.cfg["gates"], self.repo).lines(self.repo), [])


class ContainsTest(Case):
    cfg: dict = {"gates": [check("unit", UNIT)], "gates_merge": [check("mid", "make mid", "unit"), check("full", FULL, "mid")]}

    def test_a_contained_check_does_not_run_beside_the_one_that_contains_it(self):
        plan = gate_keep.plan(self.cfg, [*self.cfg["gates"], *self.cfg["gates_merge"]], self.repo)
        self.assertEqual((plan.run, plan.contained), ([FULL], {UNIT: "full", "make mid": "full"}))

    def test_the_containing_check_runs_where_the_first_part_of_it_stood(self):
        gates = [check("lint", "l"), check("build", "b"), check("test", "t"), check("gen", "g"), check("all", "a", "gen", "build")]
        plan = gate_keep.plan({"gates": gates}, gates, self.repo)
        self.assertEqual((plan.run, plan.contained), (["l", "a", "t"], {"b": "all", "g": "all"}))

    def test_it_runs_where_the_other_one_is_not_part_of_the_run(self):
        plan = gate_keep.plan(self.cfg, self.cfg["gates"], self.repo)
        self.assertEqual((plan.run, plan.contained), ([UNIT], {}))

    def test_a_pass_of_the_whole_is_no_pass_of_the_part(self):
        self.green(FULL)
        self.assertEqual(list(gate_keep.plan(self.cfg, self.cfg["gates"], self.repo).kept), [])

    def test_a_later_red_of_a_part_takes_the_pass_of_the_whole_back(self):
        self.green(FULL)
        self.assertEqual(self.kept(), [FULL])
        self.red(UNIT)
        self.assertEqual(self.kept(), [])

    def test_a_name_that_is_no_check_and_a_circle_are_refused(self):
        for gates, words in (
            ([check("a", "x", "b")], "`contains` names b, which is no check"),
            ([check("a", "x", "a")], "the check `a` contains itself"),
            ([check("a", "x", "b"), check("b", "y", "a")], "contains itself"),
        ):
            with self.subTest(words), self.assertRaises(ConfigError) as caught:
                gate_parts(gates)
            self.assertIn(words, str(caught.exception))

    def test_the_project_file_may_state_it_and_a_wrong_name_is_an_error(self):
        file = self.tmp / "ws" / "pipeline.json"
        file.parent.mkdir()
        self.addCleanup(shutil.rmtree, file.parent, True)
        checks = {"task": [check("unit", UNIT)], "merge": [check("full", FULL, "unit")]}
        file.write_text(json.dumps({"checks": checks}), encoding="utf-8")
        self.assertEqual(project(str(file.parent))["gates_merge"], checks["merge"])
        checks["merge"][0][GATE_CONTAINS_KEY] = ["units"]
        file.write_text(json.dumps({"checks": checks}), encoding="utf-8")
        with self.assertRaisesRegex(ConfigError, "units, which is no check"):
            project(str(file.parent))


if __name__ == "__main__":
    unittest.main()
