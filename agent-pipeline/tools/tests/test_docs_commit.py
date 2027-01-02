"""A docs-writer session works in the main checkout: the docs edits it leaves uncommitted (a provider run cut at its turn cap, then a fallback run that
reports DONE) are on the branch before its report is read, so the next merge finds a clean checkout."""

import contextlib
import io
import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import claude, driver, provider_vibe, routed_session
from pipeline.configuration import DEV, DOCS_WRITER, MODEL_HAIKU, VIBE_TURN_CAP_MARK
from tests.support.gitrepo import fresh_repo, git
from tests.support.tmpdirs import tracked_mkdtemp

PARTIAL, OWN, FINAL, SCRATCH = "docs/modules/new.md", "docs/own.md", "docs/a.md", "notes.txt"
ROUTE = {"role": "final-docs", "tier": None, "provider": "vibe", "model": "m", "reasoning": "medium", "max_turns": 60, "time_limit": 900}


class DocsLeftoverTest(unittest.TestCase):
    def setUp(self):
        self.repo = fresh_repo(os.path.join(tracked_mkdtemp(), "r"), "stage/s")
        for key, value in (("user.name", "t"), ("user.email", "t@t")):
            git(self.repo, "config", key, value)
        Path(self.repo, ".git", "info", "exclude").write_text(".work/\n", encoding="utf-8")  # as cs-prepare-repo sets it
        self.write(FINAL, "old\n")
        self.write(OWN, "old\n")
        self.write("pipeline.local.json", json.dumps({"docs_dir": "docs"}))
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "base")
        self.write(OWN, "the lead's own edit\n")
        self.c = SimpleNamespace(dir=self.repo, stage="s", w=tracked_mkdtemp(), session=self.session)
        self.status_at_report: list[str] = []

    def write(self, rel, text):
        path = Path(self.repo, rel)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def session(self, _args, cwd, **_kw):
        """The capped provider run leaves PARTIAL; the fallback run commits only its own file and reports DONE."""
        self.assertEqual(cwd, self.repo)
        self.write(PARTIAL, "half a page\n")
        self.write(SCRATCH, "x\n")
        self.write(FINAL, "new\n")
        git(self.repo, "commit", "-qm", "docs(a): new", "--", FINAL)
        return {**claude.usage({"num_turns": 3}), "result": "VERDICT: DONE\n", "fallback": "vibe-failed", "failed_provider": "vibe"}

    def run_step(self, agent):
        def orch(*_a, **_k):
            self.status_at_report = git(self.repo, "status", "--porcelain", "--untracked-files=all").splitlines()
            return {"verdict": "DONE"}

        with (
            mock.patch.object(driver, "orch", orch),
            mock.patch.object(driver, "session_cwd", lambda c, _d: c.dir),
            mock.patch.object(driver, "guard_env", lambda _c, _d: {}),
            contextlib.redirect_stderr(io.StringIO()) as err,
        ):
            driver.run_one(self.c, {"id": "a9", "agent": agent, "role": agent, "model": MODEL_HAIKU, "prompt": "p", "task": "final-docs"})
        return err.getvalue()

    def test_the_leftover_docs_are_committed_before_the_report(self):
        err = self.run_step(DOCS_WRITER)
        self.assertEqual(self.status_at_report, [f"M {OWN}", f"?? {SCRATCH}"])  # the lead's file and a non-docs file are not touched
        self.assertEqual(
            git(self.repo, "show", "--name-only", "--format=%s", "HEAD").split("\n\n"), ["docs: edits that docs step a9 left uncommitted", PARTIAL]
        )
        self.assertIn(f"committed: {PARTIAL}", err)

    def test_another_role_commits_nothing(self):
        self.run_step(DEV)
        self.assertIn(f"?? {PARTIAL}", self.status_at_report)

    def _merge_during_the_session(self, main_text):
        """A squash merge of a branch that rewrites PARTIAL starts during the session; MAIN_TEXT is PARTIAL on the stage branch (None: no such file)."""
        git(self.repo, "checkout", "-q", "-b", "job")
        self.write(PARTIAL, "job\n")
        git(self.repo, "add", PARTIAL)
        git(self.repo, "commit", "-qm", "job", "--", PARTIAL)
        git(self.repo, "checkout", "-q", "stage/s")
        if main_text is not None:
            self.write(PARTIAL, main_text)
            git(self.repo, "add", PARTIAL)
            git(self.repo, "commit", "-qm", "main", "--", PARTIAL)
        head = git(self.repo, "rev-parse", "HEAD")

        def merging(*_a, **_k):
            git(self.repo, "merge", "-q", "--squash", "job", check=False)
            return {**claude.usage({"num_turns": 3}), "result": "VERDICT: DONE\n"}

        self.c.session = merging
        err = self.run_step(DOCS_WRITER)
        self.assertIn(f"NOT committed: {PARTIAL}", err)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), head)

    def test_a_conflict_that_starts_during_the_session_is_not_committed(self):
        self._merge_during_the_session("main\n")
        self.assertIn(f"AA {PARTIAL}", self.status_at_report)

    def test_the_files_of_a_clean_open_merge_are_not_committed(self):
        self._merge_during_the_session(None)
        self.assertIn(f"A  {PARTIAL}", self.status_at_report)

    def test_a_real_vibe_fallback_leaves_a_clean_docs_tree(self):
        """The same through the routed session: vibe ends at its turn cap, claude reruns the step."""
        self.c.session = routed_session.session

        def capped(*_a, **_k):
            self.write(PARTIAL, "half a page\n")
            return {**claude.usage({}), "provider": "vibe", "clean_failure": True, "error": f"{VIBE_TURN_CAP_MARK} (the turn cap of 60 turns)"}

        done = {"num_turns": 3, "result": "VERDICT: DONE\n"}
        with (
            mock.patch.object(routed_session, "_route_row", return_value=ROUTE),
            mock.patch.object(provider_vibe, "run", side_effect=capped) as vibe,
            mock.patch.object(claude, "run_claude", return_value=done) as fallback,
        ):
            self.run_step(DOCS_WRITER)
        self.assertEqual((vibe.call_count, fallback.call_count), (1, 1))
        self.assertEqual(self.status_at_report, [f"M {OWN}"])


if __name__ == "__main__":
    unittest.main()
