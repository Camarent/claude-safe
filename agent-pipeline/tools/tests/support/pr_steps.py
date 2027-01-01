"""Shared PR-step test fixtures: fake `gh` on PATH, bare scratch origin, flow helpers for the pr steps."""

import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from pipeline import cli_orch
from tests.support.gitrepo import git

FAKE_GH = """#!/bin/sh
echo "$@" >> "$GH_LOG"
case "$1 $2" in
  "auth status") exit 0 ;;
  "pr list") if [ -f "$GH_LOG.pr" ]; then echo '[{"number": 7, "url": "u"}]'; else echo '[]'; fi ;;
  "pr create") touch "$GH_LOG.pr"; echo "https://example/pull/7" ;;
  "pr ready") [ -f "$GH_LOG.readyfail" ] && { echo "cannot" >&2; exit 1; }; exit 0 ;;
  "pr update-branch") grep -q CONFLICTING "$GH_LOG.mergeable" 2>/dev/null && { echo "cannot update: merge conflict" >&2; exit 1; }; exit 0 ;;
  "pr edit") [ -f "$GH_LOG.editfail" ] && { echo "no edit" >&2; exit 1; }; exit 0 ;;
  "pr view")
    case "$*" in
      *headRefOid*) echo '{"headRefOid": "sha-ok"}' ;;
      *isDraft*) cat "$GH_LOG.draft" 2>/dev/null || echo '{"isDraft": false}' ;;
      *mergeable*) cat "$GH_LOG.mergeable" 2>/dev/null || echo '{"mergeable": "MERGEABLE"}' ;;
      *number*) echo '{"number": 7}' ;;
      *baseRefName*) echo '{"baseRefName": "master"}' ;;
      *createdAt*) echo '{"createdAt": "2026-01-01T00:00:00Z"}' ;;
      *) cat "$GH_LOG.state" 2>/dev/null || exit 1 ;;
    esac ;;
  "pr merge") [ -f "$GH_LOG.mergefail" ] && { echo "denied" >&2; exit 1; }; exit 0 ;;
  "pr checks") echo "pr checks must not be called" >&2; exit 1 ;;
  "run list") cat "$GH_LOG.runs" 2>/dev/null || echo '[{"name": "ci", "status": "completed", "conclusion": "success"}]' ;;
  "repo view") echo '{"nameWithOwner": "o/r"}' ;;
  "api "*) case "$*" in *alerts*) echo '[]' ;; *pulls/*/comments*) echo '[]' ;; *) echo '{"check_runs": []}' ;; esac ;;
esac
"""


class Base(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1", "ORCH_NO_INDEX": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, ignore_errors=True)
        self.d = os.path.join(self.root, "w")
        self.origin = os.path.join(self.root, "origin.git")
        os.makedirs(self.d)
        git(self.d, "init", "-q", "-b", "master")
        git(self.d, "commit", "-q", "--allow-empty", "-m", "seed")
        bin_ = os.path.join(self.root, "bin")
        os.makedirs(bin_)
        gh = os.path.join(bin_, "gh")
        Path(gh).write_text(FAKE_GH, encoding="utf-8")
        os.chmod(gh, 0o755)
        self.log = os.path.join(self.root, "gh.log")
        os.environ["PATH"] = bin_ + os.pathsep + os.environ["PATH"]
        os.environ["GH_LOG"] = self.log
        Path(self.d, "pipeline.local.json").write_text('{"worktrees": false, "qualityrun": false, "testrun": false}', encoding="utf-8")

    def add_origin(self):
        subprocess.run(["git", "init", "-q", "--bare", "-b", "master", self.origin], check=True)
        git(self.d, "remote", "add", "origin", self.origin)
        git(self.d, "push", "-q", "origin", "master")

    def commit_on_stage(self):
        git(self.d, "switch", "-q", "-c", "stage/x")
        git(self.d, "commit", "-q", "--allow-empty", "-m", "work")

    def calls(self):
        return Path(self.log).read_text().splitlines() if os.path.exists(self.log) else []


TASKS = """| task | what | owner | price | review |
|---|---|---|---|---|
| task-1 | a | dev | 1 | task |

## Graph
Graph: depends
flags: no-test no-audit no-retro no-index
"""


class FlowTest(Base):
    def go(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            cli_orch.main([args[0], "--stage", "s", "--dir", self.d, *args[1:]])
        return json.loads(out.getvalue())

    def setUp(self):
        super().setUp()
        os.makedirs(f"{self.d}/.work/s/reports")
        Path(f"{self.d}/.work/s/TASKS.md").write_text(TASKS, encoding="utf-8")
        git(self.d, "add", "-A")
        git(self.d, "commit", "-q", "-m", "files")

    def dispatched(self):
        lines = Path(f"{self.d}/.work/s/orch.jsonl").read_text().splitlines()
        return [e["task"] for e in map(json.loads, lines) if e["ev"] == "dispatch"]

    def sequence(self):
        self.before = self.dispatched() if os.path.exists(f"{self.d}/.work/s/orch.jsonl") else []
        for _ in range(30):
            r = self.go("next")
            if r["action"] != "dispatch":
                return self.dispatched()[len(self.before) :], r
            for d in r["dispatches"]:
                verdict = {"dev": "DONE", "reviewer": "PASS"}.get(d["agent"], "DONE")
                Path(f"{self.d}/.work/s/reports/report-{d['id']}.md").write_text(f"VERDICT: {verdict}\n", encoding="utf-8")
                self.go("report", "--id", d["id"])
        raise AssertionError("no end")

    def test_pushed_repo_steps_in_order_then_release_message_and_cleanup(self):
        self.add_origin()
        seen = self.sequence()[0]
        self.assertEqual([x for x in seen if x.startswith("pr-")], ["pr-push-b1", "pr-ready"])
        self.assertGreater(seen.index("pr-push-b1"), seen.index("task-1"))
        # the squash merge is a script step now: no lead pause, cleanup follows it before push and republish
        self.assertLess(seen.index("pr-ready"), seen.index("master-merged"))
        self.assertLess(seen.index("master-merged"), seen.index("branch-cleanup"))

    def test_no_origin_has_no_pr_steps_and_local_squash_message(self):
        seen, r = self.sequence()
        self.assertFalse([x for x in seen if x.startswith("pr-")])
        self.assertIn("master-merged", seen)  # the landed script step, not a lead ask
        self.assertNotIn("already squashed", r["message"])
        self.assertFalse([x for x in self.calls() if x.startswith("pr ")])

    def test_pr_false_disables_pr_steps(self):
        self.add_origin()
        Path(self.d, "pipeline.local.json").write_text('{"worktrees": false, "pr": false, "qualityrun": false, "testrun": false}', encoding="utf-8")
        seen, r = self.sequence()
        self.assertFalse([x for x in seen if x.startswith("pr-")])
        self.assertIn("master-merged", seen)  # the landed script step, not a lead ask
        self.assertNotIn("already squashed", r["message"])
