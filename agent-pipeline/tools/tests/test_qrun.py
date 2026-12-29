import json
import os
import shlex
import shutil
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import qrun_parts
from pipeline import gate_record as G
from pipeline.configuration import ENV_QRUN_NO_RECORD
from qrun import _test_env, _tested_folder
from tests.support.tmpdirs import tracked_mkdtemp

QRUN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qrun.py")
NODE_OK_OUT = """TAP version 13
ok 1 - a
1..1
# tests 1
# suites 0
# pass 1
# fail 0
# cancelled 0
# skipped 0
# todo 0
# duration_ms 5
"""
NODE_BAD_OUT = """TAP version 13
ok 1 - good
not ok 2 - badone
  ---
  duration_ms: 1.2
  failureType: 'testCodeFailure'
  error: 'Expected values to be strictly equal:\\n\\n1 !== 2\\n'
  code: 'ERR_ASSERTION'
  stack: |-
    TestContext.<anonymous> (a.test.js:1:50)
  ...
1..2
# tests 2
# suites 0
# pass 1
# fail 1
# cancelled 0
# skipped 0
# todo 0
# duration_ms 9
"""
NODE_SKIP_OUT = """TAP version 13
ok 1 - a
ok 2 - s # SKIP
1..2
# tests 2
# suites 0
# pass 1
# fail 0
# cancelled 0
# skipped 1
# todo 0
# duration_ms 4
"""
CARGO_FIX = """running 2 tests
test bad ... FAILED
test ok ... ok

failures:

---- bad stdout ----

thread 'bad' panicked at src/lib.rs:2:18:
assertion `left == right` failed
  left: 1
 right: 2

failures:
    bad

test result: FAILED. 1 passed; 1 failed; 0 ignored; 0 measured; 0 filtered out
"""
RUFF_F811 = """a.py:5:5: F811 Redefinition of unused `f` from line 1
  |
help: Remove definition: `f`
Found 1 error.
[*] 1 fixable with the `--fix` option.
"""


class T(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.log = os.path.join(self.d, "l.log")

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def w(self, name, body):
        p = os.path.join(self.d, name)
        Path(p).write_text(body, encoding="utf-8")
        return p

    def run_q(self, *cmd, ml=40):
        r = subprocess.run(
            [sys.executable, "-I", QRUN, "--log", self.log, "--max-lines", str(ml), "--", *list(cmd)],
            capture_output=True,
            text=True,
            cwd=self.d,
            check=False,
        )
        return r.returncode, r.stdout

    def fake_tool(self, name, out_text, rc, argv=None):
        """Put a NAME first on PATH that prints OUT_TEXT and exits RC. With ARGV, it exits 2 unless its arguments are exactly ARGV."""
        bin_dir = os.path.join(self.d, "bin")
        os.makedirs(bin_dir, exist_ok=True)
        out_file = self.w(f"{name}.out", out_text)
        guard = f'[ "$*" = {shlex.quote(argv)} ] || {{ echo "argv: $*" >&2; exit 2; }}\n' if argv is not None else ""
        exe = Path(bin_dir) / name
        exe.write_text(f"#!/bin/sh\n{guard}cat {shlex.quote(out_file)}\nexit {rc}\n", encoding="utf-8")
        exe.chmod(0o755)
        patcher = mock.patch.dict(os.environ, {"PATH": bin_dir + os.pathsep + os.environ.get("PATH", "")})
        patcher.start()
        self.addCleanup(patcher.stop)

    def fake_node(self, tap, rc):
        """Put a `node` on PATH that prints the TAP text TAP and exits RC: the node --test output qrun parses, no node needed."""
        self.fake_tool("node", tap, rc)

    def test_node_pass(self):
        self.fake_node(NODE_OK_OUT, 0)
        rc, out = self.run_q("node", "--test", "a.test.js")
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("OK node: 1 pass, 0 fail, 0 todo, 0 skipped"), out)
        self.assertEqual(len(out.splitlines()), 1)

    def test_node_fail(self):
        self.fake_node(NODE_BAD_OUT, 1)
        rc, out = self.run_q("node", "--test", "a.test.js")
        self.assertEqual(rc, 1)
        self.assertIn("FAIL exit 1", out)
        self.assertIn("badone", out)
        self.assertIn("1 !== 2", out)
        self.assertIn("a.test.js:1", out)
        self.assertNotIn("node:internal", out)
        self.assertNotIn("good (", out)
        self.assertTrue(out.splitlines()[-1].startswith("node: 1 pass, 1 fail"))

    def test_node_skip(self):
        self.fake_node(NODE_SKIP_OUT, 0)
        rc, out = self.run_q("node", "--test", "a.test.js")
        self.assertEqual(rc, 3)
        self.assertIn("SKIPPED/EMPTY", out)

    def test_node_empty(self):
        self.fake_node("TAP version 13\n1..0\n# tests 0\n# suites 0\n# pass 0\n# fail 0\n# skipped 0\n# todo 0\n", 0)
        rc, out = self.run_q("node", "--test", "a.test.js")
        self.assertEqual(rc, 3)
        self.assertIn("SKIPPED/EMPTY", out)

    def test_cargo_fixture_fail(self):
        f = self.w("fix.txt", CARGO_FIX)
        rc, out = self.run_q("bash", "-c", f"cat {f}; exit 101")
        self.assertEqual(rc, 101)
        self.assertIn("---- bad stdout ----", out)
        self.assertIn("src/lib.rs:2:18", out)
        self.assertIn("left: 1", out)
        self.assertIn("test result: FAILED", out)
        self.assertIn("    bad", out)

    def test_cargo_test_fail_through_cargo(self):  # the cargo invocation path: fake cargo, exact argv checked
        self.fake_tool("cargo", CARGO_FIX, 101, "test --offline")
        rc, out = self.run_q("cargo", "test", "--offline")
        self.assertEqual(rc, 101)
        self.assertIn("---- bad stdout ----", out)
        self.assertIn("src/lib.rs:2:18", out)
        self.assertIn("test result: FAILED", out)

    def test_cargo_test_pass_through_cargo(self):
        self.fake_tool("cargo", "test result: ok. 1 passed; 0 failed; 0 ignored; 0 measured\n", 0, "test --offline")
        rc, out = self.run_q("cargo", "test", "--offline")
        self.assertEqual(rc, 0)
        self.assertIn("OK cargo: 1 passed", out)

    def test_cargo_fixture_pass(self):
        f = self.w("fix.txt", "test result: ok. 3 passed; 0 failed; 0 ignored; 0 measured\n")
        rc, out = self.run_q("cat", f)
        self.assertEqual(rc, 0)
        self.assertIn("OK cargo: 3 passed", out)

    def test_cargo_ignored_not_green(self):
        f = self.w("fix.txt", "test result: ok. 3 passed; 0 failed; 1 ignored; 0 measured\n")
        rc, _out = self.run_q("cat", f)
        self.assertEqual(rc, 3)

    def test_ruff_f811_keeps_location_and_fix(self):
        f = self.w("ruff.txt", RUFF_F811)
        rc, out = self.run_q("bash", "-c", f"cat {f}; exit 1")
        self.assertEqual(rc, 1)
        self.assertIn("a.py:5:5: F811 Redefinition of unused `f` from line 1", out)
        self.assertIn("help: Remove definition: `f`", out)
        self.assertIn("ruff: 1 findings", out)

    def test_ruff_finding_kept_in_long_output(self):
        # mutation check: with 30 noise lines after the finding, the old tail-only excerpt (lines[-15:]) loses it
        f = self.w("ruff.txt", RUFF_F811 + "".join(f"  | noise {n}\n" for n in range(30)))
        rc, out = self.run_q("bash", "-c", f"cat {f}; exit 1")
        self.assertEqual(rc, 1)
        self.assertIn("a.py:5:5: F811 Redefinition of unused `f` from line 1", out)

    def test_other_tool_failure_excerpt_unchanged(self):
        f = self.w("plain.txt", "x\nAssertionError: boom\n")
        rc, out = self.run_q("bash", "-c", f"cat {f}; exit 1")
        self.assertEqual(rc, 1)
        self.assertIn("AssertionError: boom", out)
        self.assertNotIn("ruff:", out)

    def test_bash_fail(self):
        s = self.w("s.sh", 'echo ctx line\necho "FAIL: thing"\necho fine\nexit 1\n')
        rc, out = self.run_q("bash", s)
        self.assertEqual(rc, 1)
        self.assertIn("ctx line\nFAIL: thing", out)
        self.assertNotIn("fine", out)

    def test_unknown_success(self):
        rc, out = self.run_q("bash", "-c", "echo a; echo b; echo c")
        self.assertEqual(rc, 0)
        self.assertEqual(out.splitlines()[1:], ["b", "c"])
        self.assertIn("OK exit 0", out)

    def test_unknown_failure_tail(self):
        rc, out = self.run_q("bash", "-c", "seq 1 100; exit 2")
        self.assertEqual(rc, 2)
        self.assertIn("100", out)
        self.assertNotIn("\n80\n", out)

    def test_noise_limited_and_log_full(self):
        _rc, out = self.run_q("bash", "-c", 'for i in $(seq 1000); do echo "FAIL noise $i"; done; exit 1', ml=20)
        self.assertLessEqual(len(out.splitlines()), 20)
        self.assertIn("more lines in", out)
        self.assertEqual(len(Path(self.log).read_text(encoding="utf-8").splitlines()), 1000)

    def test_ansi_stripped(self):
        _rc, out = self.run_q("bash", "-c", r'printf "\033[31mFAIL x\033[0m\n"; exit 1')
        self.assertNotIn("\x1b", out)

    def test_timeout_kills_a_reparented_grandchild(self):  # review3 fixes (3)
        pidfile = os.path.join(self.d, "pid")
        # the sleeps exist only to be killed by the timeout: nothing waits for them to end
        script = self.w("dd.sh", f"(sleep 300 & echo $! > {pidfile})\necho started\nsleep 300\n")
        with mock.patch.dict(os.environ, {"ORCH_SCRIPT_TIMEOUT": "0.5"}):
            rc, out = self.run_q("bash", script)
        pid = int(Path(pidfile).read_text(encoding="utf-8"))

        def alive():
            try:
                os.kill(pid, 0)
            except OSError:
                return False
            try:  # a killed process nobody reaps (a container without init) stays a zombie: dead
                return "Z" not in Path(f"/proc/{pid}/stat").read_text().split(")")[-1][:3]
            except OSError:
                return False

        deadline = time.monotonic() + 5  # init reaps the killed process a moment after qrun exits: poll to a deadline
        while alive() and time.monotonic() < deadline:
            time.sleep(0.01)
        if alive():
            os.kill(pid, signal.SIGKILL)
        self.assertFalse(alive() and "grandchild survived")
        self.assertEqual(rc, 124)
        self.assertIn("started", out)


class RecordTests(unittest.TestCase):  # qrun writes one gate-run record per run into the git common dir
    def setUp(self):
        self.d = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        subprocess.run(["git", "init", "-q", self.d], check=True)
        self.log = os.path.join(self.d, "l.log")
        self.rec = os.path.join(self.d, ".git", G.RECORD_FILE)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(ENV_QRUN_NO_RECORD, None)

    def run_q(self, *cmd):
        r = subprocess.run(
            [sys.executable, "-I", QRUN, "--log", self.log, "--", *list(cmd)],
            capture_output=True,
            text=True,
            cwd=self.d,
            check=False,
        )
        return r.returncode

    def records(self):
        if not os.path.exists(self.rec):
            return []
        return [json.loads(line) for line in Path(self.rec).read_text(encoding="utf-8").splitlines()]

    def test_green_run_records_rc0_and_pre_run_tree(self):  # C1
        before = G.tree_hash(self.d)
        rc = self.run_q("bash", "-c", "echo x > new.txt")  # the run writes a file: the record keeps the tree before it
        self.assertEqual(rc, 0)
        recs = self.records()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["rc"], 0)
        self.assertEqual(recs[0]["tree"], before)
        self.assertNotEqual(G.tree_hash(self.d), before)

    def test_red_run_records_nonzero_rc(self):  # C2
        rc = self.run_q("bash", "-c", "exit 3")
        self.assertEqual(rc, 3)
        recs = self.records()
        self.assertEqual(len(recs), 1)
        self.assertEqual(recs[0]["rc"], 3)

    def test_no_record_env_writes_nothing(self):  # C3
        os.environ[ENV_QRUN_NO_RECORD] = "1"
        rc = self.run_q("true")
        self.assertEqual(rc, 0)
        self.assertEqual(self.records(), [])

    def test_broken_record_path_keeps_exit_code(self):  # C4: a directory at the record path makes the append fail
        os.makedirs(self.rec)
        rc = self.run_q("bash", "-c", "exit 5")
        self.assertEqual(rc, 5)


class TestedFolderTests(unittest.TestCase):  # _tested_folder: the folder whose git tree a command word tests
    def setUp(self):
        self.repo = tracked_mkdtemp()
        self.addCleanup(shutil.rmtree, self.repo, ignore_errors=True)
        subprocess.run(["git", "init", "-q", self.repo], check=True)
        os.makedirs(os.path.join(self.repo, "tools"))
        self.tools = os.path.join(self.repo, "tools")

    def test_dash_named_tracked_file_selects_its_folder(self):  # C2: `-x` must reach git ls-files as a path, not an option
        with open(os.path.join(self.tools, "-x"), "w", encoding="utf-8") as fh:
            fh.write("")
        subprocess.run(["git", "-C", self.repo, "add", "--", "tools/-x"], check=True)
        self.assertEqual(_tested_folder("tools/-x", self.repo), self.tools)

    def test_tracked_link_selects_its_folder_untracked_link_selects_cwd(self):  # C3: decoy pair of interpreter links
        with open(os.path.join(self.tools, "run.py"), "w", encoding="utf-8") as fh:
            fh.write("")
        os.symlink("run.py", os.path.join(self.tools, "py-tracked"))
        os.symlink("run.py", os.path.join(self.tools, "py-local"))
        subprocess.run(["git", "-C", self.repo, "add", "--", "tools/run.py", "tools/py-tracked"], check=True)
        self.assertEqual(_tested_folder("tools/py-tracked", self.repo), self.tools)
        self.assertEqual(_tested_folder("tools/py-local", self.repo), self.repo)


class QrunSummaryTests(unittest.TestCase):  # the summary and excerpt parsers that moved to qrun_parts keep their results
    def test_summary_of_a_pytest_run_is_unchanged(self):
        lines = ["collected 3 items", "FAILED tests/test_x.py::test_a - AssertionError", "=== 1 failed, 2 passed in 0.12s ===", "E   assert 1 == 2"]
        self.assertEqual(qrun_parts.summary(lines), ("pytest: 1 failed, 2 passed", 3, 0))

    def test_ruff_summary_counts_the_closing_line_unchanged(self):
        self.assertEqual(qrun_parts._ruff_summary(["Found 3 errors.", "x"]), ("ruff: 3 findings", 3, 0))

    def test_generic_excerpts_keep_the_failure_lines_unchanged(self):
        self.assertEqual(qrun_parts.generic_excerpts(["a", "ok", "FAIL here", "b"]), ["ok", "FAIL here"])


class JobWorktreeRootTests(unittest.TestCase):  # _test_env: a job worktree `.wt/<stage>/<task>/<repo>` is the root of a relative test_env value
    def test_job_worktree_repo_folder_is_the_root_not_its_parent(self):
        t = os.path.realpath(tracked_mkdtemp())
        with open(f"{t}/pipeline.json", "w") as f:
            json.dump({"repo": "kit", "test_env": {"SAMPLE_JOB_ROOT": "."}}, f)
        wt = f"{t}/.wt/s/task-alpha/kit/sub"
        os.makedirs(wt)
        old = os.getcwd()
        self.addCleanup(os.chdir, old)
        with mock.patch.dict(os.environ):
            os.environ.pop("SAMPLE_JOB_ROOT", None)
            os.chdir(wt)
            self.assertEqual(_test_env()["SAMPLE_JOB_ROOT"], f"{t}/.wt/s/task-alpha/kit")


if __name__ == "__main__":
    unittest.main()
