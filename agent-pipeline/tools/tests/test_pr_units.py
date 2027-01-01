"""pr_steps.py helpers and pipeline.pr_mode with a fake command runner (no git remote, no gh, no network)."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock as mock
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pr_steps
from pipeline import gitx, pr_base, pr_checkruns, pr_checks, pr_land, pr_mode, pr_ops


def setUpModule():
    """git calls of pr_ops go through gitx; the fakes below stand in for pr_base.run, so route gitx.run there (as ["git", ...])."""
    patcher = mock.patch.object(gitx, "run", lambda repo, *a, timeout=60: pr_base.run(["git", *a], repo, timeout))
    patcher.start()
    unittest.addModuleCleanup(patcher.stop)


def tearDownModule():
    unittest.doModuleCleanups()  # runs the patcher stop from setUpModule (pytest does not run module cleanups itself)


def R(rc=0, out="", err=""):
    return SimpleNamespace(returncode=rc, stdout=out, stderr=err)


def fake(table):
    """Runner: the first table key that is a prefix of the space-joined command wins; default R(0)."""

    def run(args, cwd=None, timeout=120):
        line = " ".join(args)
        for k, v in table.items():
            if line.startswith(k):
                if isinstance(v, Exception):
                    raise v
                return v
        return R(0)

    return run


class PrStepsHelpers(unittest.TestCase):
    def test_run_maps_timeout_and_oserror_to_blocked(self):
        with (
            mock.patch.object(subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 1)),
            self.assertRaisesRegex(pr_base.BlockedError, "timed out after 5s"),
        ):
            pr_base.run(["git", "a", "b", "c", "d"], ".", 5)
        with (
            mock.patch.object(subprocess, "run", side_effect=FileNotFoundError("no gh")),
            self.assertRaisesRegex(pr_base.BlockedError, "^gh: .*no gh"),
        ):
            pr_base.run(["gh", "x"], ".")

    def test_pushed_failure_quotes_the_error(self):
        with (
            mock.patch.object(pr_base, "run", fake({"git": R(1, "", "rejected")})),
            self.assertRaisesRegex(pr_base.BlockedError, "push of b failed: rejected"),
        ):
            pr_ops._pushed(".", "b")
        with mock.patch.object(pr_base, "run", fake({})):
            pr_ops._pushed(".", "b")

    def test_pushed_long_error_keeps_head_and_tail(self):
        err = "HEAD" + "x" * 196 + "-" * 5000 + "y" * 596 + "TAIL"
        with mock.patch.object(pr_base, "run", fake({"git": R(1, "", err)})), self.assertRaises(pr_base.BlockedError) as cm:
            pr_ops._pushed(".", "b")
        msg = str(cm.exception)
        self.assertIn(err[:200], msg)
        self.assertIn(err[-600:], msg)
        self.assertNotIn("-" * 100, msg)

    def test_red_entry_shows_fail_line_before_the_last_lines(self):
        # Warnings come last in the log; the FAIL line sits far above the last-N window.
        out = "\n".join(["FAILED tests/test_x.py::test_y"] + ["step ok"] * 10 + ["no such table: coverage_schema"] * 30)
        entry = pr_checks._red_entry("make test", out, out, 3)
        self.assertIn("FAILED tests/test_x.py::test_y", entry)
        self.assertNotIn("no such table", entry)

    def test_open_pr_variants(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, ignore_errors=True)
        cfg = {"branch_release": "master"}
        with (
            mock.patch.object(pr_base, "run", fake({"gh pr list": R(1, "", "denied")})),
            self.assertRaisesRegex(pr_base.BlockedError, "gh pr list failed: denied"),
        ):
            pr_ops._open_pr(d, ".", cfg, "s", "br")
        with mock.patch.object(pr_base, "run", fake({"gh pr list": R(0, json.dumps([{"number": 7, "url": "u"}]))})):
            self.assertEqual(pr_ops._open_pr(d, ".", cfg, "s", "br"), "PR #7 reused")
        with mock.patch.object(pr_base, "run", fake({"gh pr list": R(0, "garbage"), "git rev-list": R(0, "0\n")})):
            self.assertIn("no commit beyond the release branch", pr_ops._open_pr(d, ".", cfg, "s", "br"))
        os.makedirs(f"{d}/.work/s")
        with open(f"{d}/.work/s/TASKS.md", "w") as f:
            f.write("\n# Stage S title\npr-title: feat(s): stage s title\nrest\n")
        calls = []
        base = fake(
            {
                "gh pr list": R(0, "[]"),
                "git rev-list": R(0, "3\n"),
                "git diff": R(1),  # the branch has content the release branch lacks
                "git cherry": R(0, "+abc\n"),
                "gh pr create": R(0, "x\nhttps://pr/1\n"),
            }
        )

        def spy(args, cwd=None, timeout=120):
            calls.append(args)
            return base(args, cwd, timeout)

        with mock.patch.object(pr_base, "run", spy):
            self.assertEqual(pr_ops._open_pr(d, ".", cfg, "s", "br"), "PR opened: https://pr/1")
        self.assertEqual(calls[-1][calls[-1].index("--title") + 1], "feat(s): stage s title")
        with (
            mock.patch.object(
                pr_base,
                "run",
                fake({"gh pr list": R(0, "[]"), "git rev-list": R(1), "git diff": R(1), "git cherry": R(0, "+abc\n"), "gh pr create": R(1, "", "nope")}),
            ),
            self.assertRaisesRegex(pr_base.BlockedError, "gh pr create failed: nope"),
        ):
            pr_ops._open_pr(d, ".", cfg, "s", "br")
        with mock.patch.object(
            pr_base, "run", fake({"gh pr list": R(0, "[]"), "git rev-list": R(1), "git diff": R(1), "git cherry": R(0, "+abc\n"), "gh pr create": R(0, "")})
        ):
            self.assertEqual(pr_ops._open_pr(d, ".", cfg, "s", "br"), "PR opened: br")

    def test_view_and_failing_tolerate_bad_json(self):
        with mock.patch.object(pr_base, "run", fake({"gh pr view": R(0, '{"state": "MERGED"}')})):
            self.assertEqual(pr_base.view(".", "b", "state"), "MERGED")
        for out in (R(1, "{}"), R(0, "nope"), R(0, "[1]")):
            with mock.patch.object(pr_base, "run", fake({"gh pr view": out})):
                self.assertIsNone(pr_base.view(".", "b", "state"))
        runs = json.dumps(
            [
                {"name": "a", "status": "completed", "conclusion": "failure"},
                {"name": "b", "status": "completed", "conclusion": "success"},
                {"name": "c", "status": "completed", "conclusion": "cancelled"},
            ]
        )
        head = {"gh pr view": R(0, '{"headRefOid": "sha"}'), "gh repo view": R(0, '{"nameWithOwner": "o/r"}'), "gh api": R(0, '{"check_runs": []}')}
        with mock.patch.object(pr_base, "run", fake({**head, "gh run list": R(0, runs)})):
            self.assertEqual(pr_checks.failing(".", {}, "b"), ["a", "c"])
        for out in ('[{"x": 1}]', "[5]"):
            with mock.patch.object(pr_base, "run", fake({**head, "gh run list": R(0, out)})):
                self.assertEqual(pr_checks.failing(".", {}, "b"), [])
        for out in (R(0, "nope"), R(0, "{}"), R(1, "")):  # a failed or unreadable run list is an error, never "no failures"
            with (
                mock.patch.object(pr_base, "run", fake({**head, "gh run list": out})),
                self.assertRaises(pr_checkruns.CiReadError),
            ):
                pr_checks.failing(".", {}, "b")

    def test_landed(self):
        with mock.patch.object(pr_base, "view", return_value="MERGED"):
            self.assertEqual(pr_base.landed(".", "m", "b"), "")
        with mock.patch.object(pr_base, "view", return_value="OPEN"), mock.patch.object(pr_base, "git", side_effect=lambda r, *a, **k: R(1)):
            self.assertIn("has work that is not in m", pr_base.landed(".", "m", "b"))

        def same(r, *a, **k):
            return R(0) if a[0] in ("rev-parse", "diff") else R(1)

        with mock.patch.object(pr_base, "git", side_effect=same):
            self.assertEqual(pr_base.landed(".", "m", "b", pr=False), "")

        def cherry(r, *a, **k):
            return R(1) if a[0] == "diff" else (R(0, "- abc\n") if a[0] == "cherry" else R(0))

        with mock.patch.object(pr_base, "git", side_effect=cherry):
            self.assertEqual(pr_base.landed(".", "m", "b", pr=False), "")

        def cherry_plus(r, *a, **k):
            return R(1) if a[0] == "diff" else (R(0, "+ abc\n") if a[0] == "cherry" else R(0))

        with mock.patch.object(pr_base, "git", side_effect=cherry_plus):
            self.assertNotEqual(pr_base.landed(".", "m", "b", pr=False), "")

    def test_ready_outcomes(self):
        cfg = {"pr_checks_timeout": 5}
        head = {
            "gh pr view b --json headRefOid": R(0, '{"headRefOid": "sha"}'),
            "gh repo view": R(0, '{"nameWithOwner": "o/r"}'),
            "gh api": R(0, '{"check_runs": []}'),
        }
        green = json.dumps([{"name": "ci", "status": "completed", "conclusion": "success"}])
        ok = {"gh pr ready": R(0), "gh run list": R(0, green), **head}
        with mock.patch.object(pr_base, "run", fake(ok)):
            self.assertEqual(pr_ops._ready(".", cfg, "b"), "marked ready")  # the CI wait is pr_ready's, see test_pr_ready_parallel
        with (
            mock.patch.object(pr_base, "run", fake({**ok, "gh pr ready": R(1, "", "x")})),
            mock.patch.object(pr_base, "view", side_effect=lambda r, b, f: "sha" if f == "headRefOid" else False),
        ):
            self.assertEqual(pr_ops._ready(".", cfg, "b"), "already ready")
        with (
            mock.patch.object(pr_base, "run", fake({**ok, "gh pr ready": R(1, "", "cannot")})),
            mock.patch.object(pr_base, "view", return_value=True),
            self.assertRaisesRegex(pr_base.BlockedError, "still a draft: cannot"),
        ):
            pr_ops._ready(".", cfg, "b")
        bare = tempfile.mkdtemp()  # no .github/workflows here: an empty run list means no checks configured, not a wait
        self.addCleanup(shutil.rmtree, bare, ignore_errors=True)
        with mock.patch.object(pr_base, "run", fake({**ok, "gh run list": R(0, "[]")})):
            self.assertEqual(pr_ops._ready(bare, cfg, "b"), "marked ready")
        # the red CI and the pending checks are judged in pr_ready, after the gates: test_pr_ready_findings, test_pr_ready_parallel

    def test_lockcheck_drift_puts_warning_in_pr_ready_note(self):
        repo = tempfile.mkdtemp()  # a repo with the dev script: pr-ready runs its lockcheck here
        self.addCleanup(shutil.rmtree, repo, ignore_errors=True)
        os.makedirs(os.path.join(repo, "scripts"))
        open(os.path.join(repo, "scripts", "dev.sh"), "w").close()
        cfg = {"ci_available": False}  # CI off: _ready returns the note without a CI wait
        with mock.patch.object(pr_base, "run", fake({"gh pr ready": R(0), "scripts/dev.sh lockcheck": R(1)})):
            drift = pr_ops._ready(repo, cfg, "b")
        self.assertIn("; warning: venv differs from uv.lock", drift)
        with mock.patch.object(pr_base, "run", fake({"gh pr ready": R(0), "scripts/dev.sh lockcheck": R(0)})):
            self.assertNotIn("warning", pr_ops._ready(repo, cfg, "b"))

    def test_main_prints_verdict(self):
        out = io.StringIO()
        with mock.patch.object(pr_steps, "run", return_value=("DONE", "ok")), contextlib.redirect_stdout(out):
            self.assertEqual(pr_steps.main(["open", "--stage", "s", "--name", "n"]), 0)
        self.assertEqual(out.getvalue(), "VERDICT: DONE\nok\n")


class PrstepsUnits(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, ignore_errors=True)
        self.cfg({})
        self.a = SimpleNamespace(dir=self.d, stage="s")

    def cfg(self, c):
        with open(f"{self.d}/pipeline.local.json", "w") as f:
            json.dump(c, f)

    def test_run_swallows_missing_binary_and_timeout(self):
        with mock.patch.object(pr_mode.subprocess, "run", side_effect=FileNotFoundError), mock.patch.object(pr_mode.gitx, "run", side_effect=FileNotFoundError):
            self.assertIsNone(pr_mode._run(["gh"], self.d))
            self.assertFalse(pr_mode.is_git(self.a))
            self.assertFalse(pr_mode.has_origin(self.a))
        with mock.patch.object(pr_mode.subprocess, "run", side_effect=subprocess.TimeoutExpired("x", 1)):
            self.assertIsNone(pr_mode._run(["gh"], self.d))
        with mock.patch.object(pr_mode.gitx, "run", side_effect=subprocess.TimeoutExpired("x", 1)):
            self.assertFalse(pr_mode.is_git(self.a))

    def test_active_flags(self):
        with mock.patch.object(pr_mode, "_run", return_value=R(0)), mock.patch.object(pr_mode, "_git", return_value=R(0)):
            self.assertTrue(pr_mode.pr_active(self.a))
            self.assertTrue(pr_mode.sweep_active(self.a))
            self.assertTrue(pr_mode.cleanup_active(self.a))
            self.assertTrue(pr_mode.local_merge_active(self.a))
            self.assertFalse(pr_mode.pr_active(SimpleNamespace(dir=self.d, stage="s", dry_run=True)))
            self.assertFalse(pr_mode.cleanup_active(SimpleNamespace(dir=self.d, stage="s", dry_run=True)))
            self.cfg({"pr": False, "deps_sweep": False})
            self.assertFalse(pr_mode.pr_active(self.a))
            self.assertFalse(pr_mode.sweep_active(self.a))
            self.cfg({"branch_work": "dev"})
            self.assertFalse(pr_mode.pr_active(self.a))
            self.assertFalse(pr_mode.cleanup_active(self.a))
        with mock.patch.object(pr_mode, "_run", side_effect=lambda args, cwd: R(1) if args[0] == "gh" else R(0)):
            self.cfg({})
            self.assertFalse(pr_mode.pr_active(self.a))
            self.assertFalse(pr_mode.sweep_active(self.a))

    def test_sweep_before_branch(self):
        with mock.patch.object(pr_mode, "sweep_active", return_value=False):
            self.assertEqual(pr_ops.sweep_before_branch(self.a), "")
        out = io.StringIO()
        with (
            mock.patch.object(pr_mode, "sweep_active", return_value=True),
            mock.patch.object(pr_ops, "run", return_value=("DONE", "swept 2")) as run,
            contextlib.redirect_stdout(out),
        ):
            self.assertEqual(pr_ops.sweep_before_branch(self.a), "")
        run.assert_called_once_with("sweep", self.d, "s", "s")
        self.assertIn("== deps-sweep DONE\nswept 2", out.getvalue())

    def test_cmd_sweep_cmd_branch(self):
        self.assertIn(f"pr_steps.py push --dir {os.path.abspath(self.d)} --stage s --name feat", pr_mode.cmd(self.a, "feat", "push"))
        self.assertIn("pr_steps.py sweep", pr_mode.sweep_cmd(SimpleNamespace(dir=self.d, stage="s", feature="f1")))
        self.assertIn("--name f1", pr_mode.sweep_cmd(SimpleNamespace(dir=self.d, stage="s", feature="f1")))
        self.assertTrue(pr_mode.branch(self.a, "feat").endswith("feat") or "feat" in pr_mode.branch(self.a, "feat"))


class GateHelperPins(unittest.TestCase):
    def test_tail_keeps_last_lines(self):
        self.assertEqual(pr_checks._tail("l1\nl2\nl3\nl4\n", 2), "l3\nl4")

    def test_tail_zero_is_empty(self):
        self.assertEqual(pr_checks._tail("l1\nl2\nl3\nl4\n", 0), "")

    def test_red_entry_with_tails(self):
        self.assertEqual(
            pr_checks._red_entry("make x", "a1\na2\na3", "b1\nb2", 1),
            "`make x`\n  first run, last 1 lines:\na3\n  retry, last 1 lines:\nb2",
        )

    def test_red_entry_command_only(self):
        self.assertEqual(pr_checks._red_entry("make x", "a1", "b1", 0), "`make x`")

    def test_green_needs_finished_passing_checks(self):
        self.assertTrue(pr_land._green([{"status": "COMPLETED", "conclusion": "SUCCESS"}]))
        self.assertFalse(pr_land._green([]))

    def test_red_flags_failing_conclusion(self):
        self.assertTrue(pr_land.rollup_red([{"conclusion": "FAILURE"}]))
        self.assertFalse(pr_land.rollup_red([{"state": "SUCCESS"}]))

    def test_squash_forbidden_when_repo_says_so(self):
        done = subprocess.CompletedProcess(args=[], returncode=0, stdout='{"squashMergeAllowed": false}', stderr="")
        with mock.patch.object(pr_base, "run", autospec=True, return_value=done):
            self.assertTrue(pr_checks._squash_forbidden("/repo"))

    def test_squash_allowed_or_unknown_is_not_forbidden(self):
        allowed = subprocess.CompletedProcess(args=[], returncode=0, stdout='{"squashMergeAllowed": true}', stderr="")
        failed = subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="gh: error")
        with mock.patch.object(pr_base, "run", autospec=True, return_value=allowed):
            self.assertFalse(pr_checks._squash_forbidden("/repo"))
        with mock.patch.object(pr_base, "run", autospec=True, return_value=failed):
            self.assertFalse(pr_checks._squash_forbidden("/repo"))

    def test_merge_args_pin_the_head(self):
        self.assertEqual(
            pr_ops._merge_args("stage/x", "T", "B", "abc"),
            ["gh", "pr", "merge", "stage/x", "--squash", "--delete-branch", "--subject", "T", "--body", "B", "--match-head-commit", "abc"],
        )


if __name__ == "__main__":
    unittest.main()
