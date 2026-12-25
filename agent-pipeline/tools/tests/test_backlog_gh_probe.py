"""The gh login probe of the backlog loop: refuses only an explicit gh login failure on a GitHub origin, passes the batch token to the probe and never into an argv."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pipeline import pr_mode  # needs the sys.path insert above
from pipeline.backlog_gh import gh_login_refusal
from pipeline.configuration.backlog_loop import BACKLOG_GH_REFUSAL

FAKE_GH_TOKEN = "fake-gh-token-0123"  # a synthetic value, not a credential
GITHUB_ORIGIN = "https://github.com/owner/name.git"
OTHER_ORIGIN = "https://gitlab.example.com/owner/name.git"


class FakeGit:
    """Stands in for the git runner: answers `remote get-url` with the origin, or fails when there is none."""

    def __init__(self, origin: str | None):
        self.origin = origin

    def __call__(self, _repo, *args):
        if args[:2] == ("remote", "get-url"):
            if self.origin is None:
                return subprocess.CompletedProcess(args, 2, "", "error: No such remote 'origin'\n")
            return subprocess.CompletedProcess(args, 0, f"{self.origin}\n", "")
        return None


class FakeGhProbe:
    """Stands in for the process runner of pr_mode: records each gh call and returns RESULT (None = the probe could not run)."""

    def __init__(self):
        self.result: subprocess.CompletedProcess | None = None
        self.calls: list[tuple] = []

    def __call__(self, args, cwd, env=None):
        self.calls.append((args, cwd, env))
        return self.result


class GhLoginRefusalTest(unittest.TestCase):
    def setUp(self):
        self.tmp_path = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.repo = str(self.tmp_path / "work")
        # clear=True: an ambient GH_TOKEN or PATH of the developer or CI never reaches the probe
        self.enterContext(mock.patch.dict(os.environ, {"PATH": "/usr/bin"}, clear=True))
        # the pass cache is process state: a fresh one per test so a pass in one test cannot hide a probe in another
        self.enterContext(mock.patch.object(pr_mode, "_GH_OK", set()))
        self.enterContext(mock.patch.object(pr_mode.shutil, "which", return_value="/usr/bin/gh"))
        self.probe = FakeGhProbe()
        self.enterContext(mock.patch.object(pr_mode, "_run", self.probe))

    def use_origin(self, origin: str | None) -> None:
        self.enterContext(mock.patch.object(pr_mode, "_git", FakeGit(origin)))

    def gh_returns(self, returncode: int) -> None:
        self.probe.result = subprocess.CompletedProcess(["gh", "auth", "status"], returncode, "", "")

    def test_no_origin_gives_no_refusal_and_runs_no_probe(self):
        self.use_origin(None)

        refusal = gh_login_refusal(self.repo, {"GH_TOKEN": FAKE_GH_TOKEN})

        self.assertEqual(refusal, "")
        self.assertEqual(self.probe.calls, [])

    def test_non_github_origin_gives_no_refusal_and_runs_no_probe(self):
        self.use_origin(OTHER_ORIGIN)

        refusal = gh_login_refusal(self.repo, {"GH_TOKEN": FAKE_GH_TOKEN})

        self.assertEqual(refusal, "")
        self.assertEqual(self.probe.calls, [])

    def test_non_github_origin_is_not_gh_down_even_when_gh_auth_fails(self):
        # the PR verbs skip a non-GitHub origin, so no lead-must-merge notice (gh_down) applies there
        self.use_origin(OTHER_ORIGIN)
        self.gh_returns(1)

        self.assertFalse(pr_mode.gh_down(SimpleNamespace(dir=self.repo, dry_run=False)))
        self.assertEqual(self.probe.calls, [])

    def test_explicit_login_failure_on_github_origin_gives_the_refusal(self):
        self.use_origin(GITHUB_ORIGIN)
        self.gh_returns(1)

        refusal = gh_login_refusal(self.repo, {"GH_TOKEN": FAKE_GH_TOKEN})

        self.assertEqual(refusal, BACKLOG_GH_REFUSAL)

    def test_login_pass_on_github_origin_gives_no_refusal(self):
        self.use_origin(GITHUB_ORIGIN)
        self.gh_returns(0)

        refusal = gh_login_refusal(self.repo, {"GH_TOKEN": FAKE_GH_TOKEN})

        self.assertEqual(refusal, "")

    def test_pr_false_on_github_origin_gives_no_refusal_and_runs_no_probe(self):
        self.use_origin(GITHUB_ORIGIN)
        self.gh_returns(1)
        self.enterContext(mock.patch.object(pr_mode, "project", return_value={"pr": False}))

        refusal = gh_login_refusal(self.repo, {"GH_TOKEN": FAKE_GH_TOKEN})

        self.assertEqual(refusal, "")
        self.assertEqual(self.probe.calls, [])

    def test_probe_that_cannot_run_gives_no_refusal(self):
        self.use_origin(GITHUB_ORIGIN)
        self.probe.result = None

        refusal = gh_login_refusal(self.repo, {"GH_TOKEN": FAKE_GH_TOKEN})

        self.assertEqual(refusal, "")

    def test_token_reaches_the_probe_env_and_no_argv(self):
        self.use_origin(GITHUB_ORIGIN)
        self.gh_returns(0)

        gh_login_refusal(self.repo, {"GH_TOKEN": FAKE_GH_TOKEN})

        self.assertEqual(len(self.probe.calls), 1)
        args, cwd, env = self.probe.calls[0]
        self.assertEqual(env, {"GH_TOKEN": FAKE_GH_TOKEN})
        self.assertEqual(args, ["gh", "auth", "status"])
        self.assertNotIn(FAKE_GH_TOKEN, " ".join(args))
        self.assertNotIn(FAKE_GH_TOKEN, cwd)

    def test_refusal_text_names_gh_the_token_and_the_secrets_file_and_holds_no_token(self):
        self.assertLessEqual(len(BACKLOG_GH_REFUSAL), 200)
        for name in ("gh", "GH_TOKEN", "~/.config/secrets.env"):
            self.assertIn(name, BACKLOG_GH_REFUSAL)
        self.assertNotIn(FAKE_GH_TOKEN, BACKLOG_GH_REFUSAL)


if __name__ == "__main__":
    unittest.main()
