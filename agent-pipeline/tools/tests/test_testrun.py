import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import redirect_stdout
from datetime import UTC, datetime
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import testrun
from pipeline import gate_record, worktree_base
from pipeline.classify import classify_test_run
from pipeline.configuration import ENV_TEST_WORKERS, GATE_TEST_WORKERS_MIN, TEST_LINE_WARN_SHARE
from tests.support.tmpdirs import tracked_mkdtemp


def box(test_lines, worktrees=False):
    d = tracked_mkdtemp()
    os.makedirs(f"{d}/.work/s")
    with open(f"{d}/.work/s/t1.md", "w") as f:
        f.write("# t\n" + test_lines)
    if worktrees:
        with open(f"{d}/pipeline.json", "w") as f:
            json.dump({"worktrees": True}, f)
    return d


def git_box(test_lines):
    d = box(test_lines)
    subprocess.run(["git", "init", "-q", d], check=True)
    with open(f"{d}/.git/info/exclude", "a") as f:
        f.write(".work/\n")
    subprocess.run(["git", "-C", d, "add", "-A"], check=True)  # a tree with untracked files has no record
    return d


class TestRun(unittest.TestCase):
    def test_line_green_on_identical_tree_is_skipped_with_log_path_and_time(self):
        d = git_box("Test: true\n")
        gate_record.record(d, ["cs-qrun", "--", "true"], 0)
        rec = gate_record._entries(gate_record._log_path(d))[-1]
        calls = []
        v, note = testrun.run("s", "t1", d, runner=lambda *a, **k: calls.append(a) or subprocess.CompletedProcess(a[0], 0, "", ""))
        self.assertEqual(v, "DONE")
        self.assertEqual(calls, [])
        at = datetime.fromtimestamp(rec["ts"], UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        log = os.path.abspath(gate_record._log_path(d))
        self.assertIn(f"skipped true: identical passed tree {rec['tree']}, record {log} passed at {at}", note)

    def test_red_record_or_other_tree_runs_the_line(self):
        d = git_box("Test: true\n")
        gate_record.record(d, ["true"], 1)  # red run: never a skip
        calls = []
        v, _note = testrun.run("s", "t1", d, runner=lambda *a, **k: calls.append(a) or subprocess.CompletedProcess(a[0], 0, "", ""))
        self.assertEqual((v, len(calls)), ("DONE", 1))
        gate_record.record(d, ["true"], 0)
        with open(f"{d}/new.txt", "w") as f:  # tree changed after the green record: run again
            f.write("x")
        calls.clear()
        v, _note = testrun.run("s", "t1", d, runner=lambda *a, **k: calls.append(a) or subprocess.CompletedProcess(a[0], 0, "", ""))
        self.assertEqual((v, len(calls)), ("DONE", 1))

    def test_green_red_and_none(self):
        d = box("Test: `true`\n")
        self.assertEqual(testrun.run("s", "t1", d)[0], "DONE")
        d = box("Test: sh -c 'echo boom; exit 3'\n")
        v, note = testrun.run("s", "t1", d)
        self.assertEqual(v, "FAIL")
        self.assertIn("exited 3", note)
        self.assertIn("boom", note)
        self.assertIn("no Test line", testrun.run("s", "t1", box("nothing\n"))[1])

    def test_gate_finding_fails_before_any_test_line_runs(self):
        calls = []
        v, note = testrun.run("s", "t1", box("Test: true\n"), runner=lambda *a, **k: calls.append(a), scan=lambda cwd, d, stage: ["a.py:aws-key"])
        self.assertEqual(v, "FAIL")
        self.assertEqual(calls, [])
        self.assertIn("a.py:aws-key", note)

    def test_no_gate_finding_runs_the_test_lines(self):
        calls = []
        v, _note = testrun.run(
            "s",
            "t1",
            box("Test: true\n"),
            runner=lambda *a, **k: calls.append(a) or subprocess.CompletedProcess(a[0], 0, "", ""),
            scan=lambda cwd, d, stage: [],
        )
        self.assertEqual((v, len(calls)), ("DONE", 1))

    def test_scanner_error_is_a_note_and_never_blocks(self):
        def failed_scan(cwd, d, stage):
            return ["secret scan error: OSError"]

        calls = []
        v, note = testrun.run(
            "s", "t1", box("Test: true\n"), runner=lambda *a, **k: calls.append(a) or subprocess.CompletedProcess(a[0], 0, "", ""), scan=failed_scan
        )
        self.assertEqual((v, len(calls)), ("DONE", 1))
        self.assertIn("secret scan error: OSError", note)

    def test_scan_raising_is_a_note_and_never_blocks(self):
        def broken(cwd, d, stage):
            raise OSError("no git")

        calls = []
        v, note = testrun.run(
            "s", "t1", box("Test: true\n"), runner=lambda *a, **k: calls.append(a) or subprocess.CompletedProcess(a[0], 0, "", ""), scan=broken
        )
        self.assertEqual((v, len(calls)), ("DONE", 1))
        self.assertIn("gate scan could not run: no git", note)

    def test_small_step_worker_share_is_raised_for_a_test_line(self):
        seen = []
        with mock.patch.dict(os.environ, {ENV_TEST_WORKERS: "1"}), mock.patch("os.cpu_count", return_value=8):
            testrun.run("s", "t1", box("Test: true\n"), runner=lambda c, **k: seen.append(k["env"]) or subprocess.CompletedProcess(c, 0, "", ""))
        self.assertEqual([e[ENV_TEST_WORKERS] for e in seen], [str(GATE_TEST_WORKERS_MIN)])

    def test_never_runs_on_main_checkout_when_worktrees_are_on(self):
        calls = []
        v, _note = testrun.run("s", "t1", box("Test: true\n", worktrees=True), runner=lambda *a, **k: calls.append(a))
        self.assertEqual(v, "BLOCKED")
        self.assertEqual(calls, [])

    def test_runs_in_the_job_worktree(self):
        d = box("Test: pwd\n", worktrees=True)
        wtree = tracked_mkdtemp()
        os.makedirs(f"{d}/.wt/s")
        seen = []
        orig = worktree_base.read_manifest
        worktree_base.read_manifest = lambda *_: {"t1": {"root": wtree}}
        try:
            testrun.run("s", "t1", d, runner=lambda c, **k: seen.append(k["cwd"]) or subprocess.CompletedProcess(c, 0, "", ""))
        finally:
            worktree_base.read_manifest = orig
        self.assertEqual(seen, [wtree])

    def test_missing_command_or_module_is_blocked_not_red(self):
        d = box("Test: nosuchcmd\n")
        self.assertEqual(testrun.run("s", "t1", d)[0], "BLOCKED")  # real runner: OSError (no such file)
        v, note = testrun.run("s", "t1", box("Test: x\n"), runner=lambda *a, **k: subprocess.CompletedProcess(a[0], 127, "", "x: command not found"))
        self.assertEqual(v, "BLOCKED")
        self.assertIn("127", note)
        v, _ = testrun.run(
            "s", "t1", box("Test: x\n"), runner=lambda *a, **k: subprocess.CompletedProcess(a[0], 1, "", "ModuleNotFoundError: No module named x")
        )
        self.assertEqual(v, "BLOCKED")
        v, _ = testrun.run("s", "t1", box("Test: x\n"), runner=lambda *a, **k: subprocess.CompletedProcess(a[0], 126, "", ""))
        self.assertEqual(v, "BLOCKED")

    def test_write_through_a_nested_repo_link_fails_and_never_runs_the_tests(self):
        d = box("Test: true\n", worktrees=True)
        calls = []
        with (
            mock.patch.object(worktree_base, "live_job", return_value={"root": d}),
            mock.patch.object(testrun.linkguard, "check", return_value="FAIL: path outside this task's worktree: x") as chk,
        ):
            v, note = testrun.run("s", "t1", d, runner=lambda *a, **k: calls.append(a))
        self.assertEqual((v, calls), ("FAIL", []))
        self.assertIn("path outside this task's worktree", note)
        self.assertIn("add-repo --stage s --task t1", chk.call_args[0][3])  # the dev is told the exact command
        self.assertEqual(classify_test_run(f"VERDICT: FAIL\n{note}", d, "t1", d)[0], "code")  # a dev rework, not a lead stop

    def test_no_linked_write_runs_the_tests(self):
        d = box("Test: true\n", worktrees=True)
        with (
            mock.patch.object(worktree_base, "live_job", return_value={"root": d}),
            mock.patch.object(testrun.linkguard, "check", return_value=""),
        ):
            self.assertEqual(testrun.run("s", "t1", d)[0], "DONE")

    def test_plain_nonzero_exit_stays_fail(self):
        v, note = testrun.run("s", "t1", box("Test: x\n"), runner=lambda *a, **k: subprocess.CompletedProcess(a[0], 1, "AssertionError", ""))
        self.assertEqual(v, "FAIL")
        self.assertIn("exited 1", note)

    def test_unreadable_brief_is_blocked_not_green(self):
        d = box("Test: true\n")
        os.remove(f"{d}/.work/s/t1.md")
        os.makedirs(f"{d}/.work/s/t1.md")  # a directory: open() fails
        self.addCleanup(shutil.rmtree, d, True)
        self.assertEqual(testrun.run("s", "t1", d)[0], "BLOCKED")

    def test_missing_module_imported_by_the_change_is_red_else_blocked(self):
        d = box("Test: x\n")
        self.addCleanup(shutil.rmtree, d, True)
        subprocess.run(["git", "-C", d, "init", "-q"], check=True)
        with open(f"{d}/mine.py", "w", encoding="utf-8") as f:
            f.write("import nosuchlib\n")

        def err(*a, **k):
            return subprocess.CompletedProcess(a[0], 1, "", "ModuleNotFoundError: No module named 'nosuchlib'")

        self.assertEqual(testrun.run("s", "t1", d, runner=err)[0], "FAIL")  # the dev's own bad import
        with open(f"{d}/mine.py", "w", encoding="utf-8") as f:
            f.write("import os\n")
        self.assertEqual(testrun.run("s", "t1", d, runner=err)[0], "BLOCKED")  # not imported by the change

    def test_timeout_is_blocked(self):
        def slow(*a, **k):
            raise subprocess.TimeoutExpired(a[0], k["timeout"])

        self.assertEqual(testrun.run("s", "t1", box("Test: x\n"), runner=slow)[0], "BLOCKED")

    def test_dev_gate_warnings_are_in_the_done_note_and_never_change_the_verdict(self):
        def ok(*a, **k):
            return subprocess.CompletedProcess(a[0], 0, "", "")

        warn = "dev gate: full gate run 3x in one task"
        with mock.patch.object(testrun.dev_gate_audit, "warn_task", return_value=[warn]):
            v, note = testrun.run("s", "t1", box("Test: true\n"), runner=ok, scan=lambda cwd, d, stage: [])
        self.assertEqual(v, "DONE")
        self.assertIn(warn, note.splitlines())


class SlowLineWarning(unittest.TestCase):
    """A green Test line part that nears GATE_TIMEOUT_S is named, so it is split before the merged-tree run times out on it."""

    def run_with(self, seconds, rc=0):
        """-> (verdict, note) of the line `true && slow-suite` whose second part takes SECONDS on a fake clock."""
        now = [0.0]

        def runner(argv, **_kw):
            if argv[0] == "slow-suite":
                now[0] += seconds
            return subprocess.CompletedProcess(argv, rc if argv[0] == "slow-suite" else 0, "", "")

        with mock.patch.object(testrun, "CLOCK", lambda: now[0]):
            return testrun.run("s", "t1", box("Test: true && slow-suite\n"), runner=runner, scan=lambda cwd, d, stage: [])

    def test_a_green_part_near_the_limit_is_named(self):
        limit = testrun.GATE_TIMEOUT_S
        verdict, note = self.run_with(TEST_LINE_WARN_SHARE * limit)
        warns = [line for line in note.splitlines() if line.startswith("WARN slow Test line")]
        self.assertEqual((verdict, len(warns)), ("DONE", 1), note)
        self.assertIn("`slow-suite`", warns[0])
        self.assertIn(f"{limit:.0f} s gate limit", warns[0])

    def test_a_quick_green_part_and_a_red_one_give_no_warning(self):
        self.assertNotIn("WARN slow", self.run_with(TEST_LINE_WARN_SHARE * testrun.GATE_TIMEOUT_S - 1)[1])
        self.assertNotIn("WARN slow", self.run_with(testrun.GATE_TIMEOUT_S - 1, rc=1)[1])


class TestChainedLine(unittest.TestCase):
    """A `Test:` line runs with no shell: the driver runs each `&&` part as its own command."""

    def _run(self, line, red=()):
        calls = []

        def runner(argv, **_kw):
            calls.append(argv)
            return subprocess.CompletedProcess(argv, 1 if argv[0] in red else 0, "", "")

        verdict, note = testrun.run("s", "t1", box(line), runner=runner, scan=lambda cwd, d, stage: [])
        return verdict, note, calls

    def test_each_and_part_runs_as_its_own_command(self):
        verdict, _note, calls = self._run("Test: `a one && b two`\n")
        self.assertEqual((verdict, calls), ("DONE", [["a", "one"], ["b", "two"]]))

    def test_red_part_stops_the_chain_and_is_named(self):
        verdict, note, calls = self._run("Test: a one && b two\n", red=("a",))
        self.assertEqual((verdict, calls), ("FAIL", [["a", "one"]]))
        self.assertIn("`a one` exited 1", note)

    def test_quoted_and_stays_one_command(self):
        _verdict, _note, calls = self._run("Test: sh -c 'a && b'\n")
        self.assertEqual(calls, [["sh", "-c", "a && b"]])

    def test_escaped_quote_or_operator_does_not_cut_the_line(self):
        for line in (r'cs-qrun -- bash -c "echo \"a && b\""', r"a \&& b"):
            with self.subTest(line=line):
                self.assertEqual(testrun.and_parts(line), [line])
        self.assertEqual(testrun.and_parts("a && b"), ["a", "b"])

    def test_red_part_stops_a_lead_verified_chain(self):
        _verdict, note, calls = self._run("Test: a && b # lead-verified\n", red=("a",))
        self.assertEqual(calls, [["a"]])
        self.assertIn("FAIL lead-verified `a` exited 1", note)


class WorkdirRepo(unittest.TestCase):
    def test_repo_folder_when_worktrees_off(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "pipeline.json").write_text('{"repo": "r"}')
            self.assertEqual(testrun.workdir(d, "s", "t1"), os.path.join(d, "r"))
            Path(d, "pipeline.json").write_text("{}")
            self.assertEqual(testrun.workdir(d, "s", "t1"), d)


class TestRunMain(unittest.TestCase):
    def test_main_prints_verdict_and_note(self):
        d = box("Test: `true`\n")
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(testrun.main(["--stage", "s", "--task", "t1", "--dir", d]), 0)
        self.assertEqual(out.getvalue().splitlines()[0], "VERDICT: DONE")
        self.assertIn("Test line(s) green", out.getvalue())

    def test_command_not_found_exit_is_blocked_not_red(self):
        d = box("Test: sh -c 'exit 127'\n")
        v, note = testrun.run("s", "t1", d)
        self.assertEqual(v, "BLOCKED")
        self.assertIn("missing command", note)


class TestLeadVerified(unittest.TestCase):
    BRIEF = "Test: scripts/dev.sh test a.py\nTest: scripts/dev.sh docs-index  # lead-verified\n"

    def test_marked_test_line_is_lead_not_dev(self):
        self.assertEqual(testrun.test_lines(self.BRIEF), ["scripts/dev.sh test a.py"])
        self.assertEqual(testrun.lead_lines(self.BRIEF), ["scripts/dev.sh docs-index"])

    def test_marker_in_code_span_is_not_a_marker(self):
        text = "Goal: check `lead-verified` lines\nTest: scripts/dev.sh `lead-verified` test a.py\n"
        self.assertEqual(testrun.lead_lines(text), [])
        self.assertEqual(testrun.test_lines(text), ["scripts/dev.sh `lead-verified` test a.py"])

    def test_mid_command_marker_word_is_kept(self):
        text = "Test: scripts/dev.sh lead-verified a.py\n"
        self.assertEqual(testrun.lead_lines(text), ["scripts/dev.sh lead-verified a.py"])

    def test_lead_line_failure_is_fail_note_dev_stays_done(self):
        d = box(self.BRIEF)
        seen = []

        def runner(args, **k):
            seen.append(args)
            code = 1 if args[1] == "docs-index" else 0
            return subprocess.CompletedProcess(args, code, "", "docs check red")

        v, note = testrun.run("s", "t1", d, runner=runner)
        self.assertEqual(v, "DONE")
        self.assertEqual(seen[-1], ["scripts/dev.sh", "docs-index"])
        self.assertIn("FAIL lead-verified `scripts/dev.sh docs-index` exited 1", note)

    def test_only_lead_lines_still_run(self):
        d = box("Test: scripts/dev.sh docs-index  # lead-verified\n")
        seen = []
        v, note = testrun.run("s", "t1", d, runner=lambda a, **k: seen.append(a) or subprocess.CompletedProcess(a, 0, "", ""))
        self.assertEqual(v, "DONE")
        self.assertEqual(len(seen), 1)
        self.assertNotIn("FAIL", note)


class TestEmptyTestGate(unittest.TestCase):
    TEST_FILE = "tests/test_new.py"
    EMPTY = "def test_new():\n    print('no check')\n"
    CHECKED = "def test_new():\n    assert 1 == 1\n"

    def box_with_test(self, body):
        d = box("Test: true\n")
        os.makedirs(os.path.join(d, "tests"))
        with open(os.path.join(d, self.TEST_FILE), "w") as f:
            f.write(body)
        return d

    def run_with_diff(self, d, diff):
        return testrun.run("s", "t1", d, runner=lambda a, **k: subprocess.CompletedProcess(a, 0, "", ""), scan=lambda *_a: [], diff_fn=lambda *_a: diff)

    def test_changed_test_without_assert_is_fail_with_note(self):
        d = self.box_with_test(self.EMPTY)
        v, note = self.run_with_diff(d, diff_adding(self.TEST_FILE))
        self.assertEqual(v, "FAIL")
        self.assertIn(f"FAIL empty test: {self.TEST_FILE}:1 test_new has no assert, raises check or mock assertion", note)

    def test_changed_test_with_assert_is_done(self):
        d = self.box_with_test(self.CHECKED)
        v, note = self.run_with_diff(d, diff_adding(self.TEST_FILE))
        self.assertEqual(v, "DONE")
        self.assertNotIn("empty test", note)

    def test_no_test_file_changed_is_done(self):
        d = self.box_with_test(self.EMPTY)
        v, note = self.run_with_diff(d, diff_adding("docs/note.md"))
        self.assertEqual(v, "DONE")
        self.assertNotIn("empty test", note)

    def test_switch_false_is_done(self):
        d = self.box_with_test(self.EMPTY)
        with open(os.path.join(d, "pipeline.json"), "w") as f:
            json.dump({"empty_test_gate": False}, f)
        v, _note = self.run_with_diff(d, diff_adding(self.TEST_FILE))
        self.assertEqual(v, "DONE")


def pid_gone(pid, deadline_s=5.0):
    """True when process PID has exited within DEADLINE_S (a zombie counts as gone: its parent has not reaped it yet)."""
    end = time.monotonic() + deadline_s
    while True:
        try:
            with open(f"/proc/{pid}/stat") as f:
                state = f.read().rsplit(")", 1)[1].split()[0]
        except FileNotFoundError:
            return True
        if state == "Z":
            return True
        if time.monotonic() >= end:
            return False
        time.sleep(0.05)


class ProcessGroupKill(unittest.TestCase):
    def test_run_group_returns_the_captured_output(self):
        p = testrun._run_group(["sh", "-c", "echo out; echo err >&2"], capture_output=True, text=True, errors="replace")
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "out\n", "err\n"))

    def test_timeout_kills_the_stray_child_not_only_the_direct_child(self):
        d = box("Test: sh -c 'sleep 60 & echo $! > stray.pid'\n")
        with mock.patch.object(testrun, "TIMEOUT_S", 3):
            v, _note = testrun.run("s", "t1", d)
        self.assertEqual(v, "BLOCKED")
        with open(os.path.join(d, "stray.pid")) as f:
            self.assertTrue(pid_gone(int(f.read())))

    def test_normal_exit_kills_a_stray_child(self):
        d = box("Test: sh -c 'sleep 60 >/dev/null 2>&1 & echo $! > stray.pid'\n")
        v, _note = testrun.run("s", "t1", d)
        self.assertEqual(v, "DONE")
        with open(os.path.join(d, "stray.pid")) as f:
            self.assertTrue(pid_gone(int(f.read())))


class HeavySlot(unittest.TestCase):
    def heavy_n_of(self, d):
        """The heavy_n that run() passes to gate_slots.held for the Test lines of box D (held patched, the runner fake)."""
        with mock.patch("pipeline.gate_slots.held", autospec=True) as held:
            v, _note = testrun.run("s", "t1", d, runner=lambda *a, **k: subprocess.CompletedProcess(a[0], 0, "", ""), scan=lambda cwd, d, stage: [])
        self.assertEqual(v, "DONE")
        return held.call_args.kwargs["heavy_n"]

    def test_plain_task_takes_no_heavy_slot(self):
        self.assertIsNone(self.heavy_n_of(box("Test: true\n")))

    def test_heavy_no_line_takes_no_heavy_slot(self):
        self.assertIsNone(self.heavy_n_of(box("Test: true\nHeavy: no\n")))

    def test_heavy_yes_line_takes_one_heavy_slot(self):
        self.assertEqual(self.heavy_n_of(box("Test: true\nHeavy: yes\n")), 1)

    def test_gate_heavy_key_takes_the_heavy_slots_of_the_config(self):
        d = box("Test: true\n")
        with open(f"{d}/pipeline.json", "w") as f:
            json.dump({"gate_heavy": True, "gate_heavy_slots": 2}, f)
        self.assertEqual(self.heavy_n_of(d), 2)


def diff_adding(path):
    """A committed diff that adds one line to PATH."""
    return f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -0,0 +1 @@\n+x = 1\n"


if __name__ == "__main__":
    unittest.main()
