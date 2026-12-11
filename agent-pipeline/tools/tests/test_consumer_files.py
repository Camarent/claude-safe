"""Consumer files: what a consumer of ~/.claude needs stays tracked in git."""

import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from pipeline.configuration.pipeline_src import LEGACY_PIPELINE_SRC_DIR, PIPELINE_SRC_DIR
from repo_layout import pipeline_src

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
CLAUDE = str(pipeline_src(__file__))
# Copied from scripts/install-claude-config.sh (CLAUDE_CONFIG_SKIP): these top-level items are not synced.
CLAUDE_CONFIG_SKIP = (".work", "logs", "parked", "projects", "bin-host", "settings.json")
# Dirs the installer syncs whole: each must hold at least one tracked file.
CONSUMER_DIRS = ("agent-pipeline/agents", "agent-pipeline/tools", "agent-pipeline/practices", "agent-pipeline/bin")
AGENTS = (
    "arch-auditor.md",
    "architect.md",
    "docs-writer.md",
    "dev.md",
    "merger.md",
    "ops.md",
    "plan-reviewer.md",
    "publisher.md",
    "researcher.md",
    "reviewer.md",
    "scout.md",
    "sec-auditor.md",
    "tester.md",
    "ux-reviewer.md",
    "web-tester.md",
)
PRACTICES = (
    "audits.md",
    "bash.md",
    "branches.md",
    "code-nav.md",
    "coverage.md",
    "cpp.md",
    "gate-selection.md",
    "js.md",
    "localdev.md",
    "orch-pipeline.md",
    "pipeline-backlog.md",
    "pipeline-dev.md",
    "pipeline-graph.md",
    "plan-base-integrity.md",
    "plan-review.md",
    "planner-context.md",
    "planning.md",
    "python.md",
    "rust-wasm.md",
    "rust.md",
    "score.md",
)
PINNED = (
    *(f"agent-pipeline/agents/{name}" for name in AGENTS),
    *(f"agent-pipeline/practices/{name}" for name in PRACTICES),
    "agent-pipeline/tools/qrun.py",
    "agent-pipeline/tools/public_words_baseline.py",
    "agent-pipeline/settings.json",
)


def tracked_files():
    out = subprocess.run(["git", "ls-files", "-z"], cwd=REPO, check=True, capture_output=True, text=True).stdout
    return [p for p in out.split("\0") if p]


def missing(tracked, required):
    """Required paths that no tracked file is (or sits under)."""
    found = []
    for req in required:
        if not any(p == req or p.startswith(req + "/") for p in tracked):
            found.append(req)
    return found


def git_ignored(claude_dir, names):
    """Names of `names` (top-level items of claude_dir) that git check-ignore reports as ignored.
    Only when claude_dir sits in a repo whose top level is its parent: a scratch dir inside some outer
    repo (TMPDIR under .work/) would otherwise take the outer repo's ignore rules."""
    if not names:
        return set()
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=claude_dir, check=False, capture_output=True, text=True)
    if top.returncode != 0 or os.path.realpath(top.stdout.strip()) != os.path.realpath(os.path.dirname(claude_dir)):
        return set()
    proc = subprocess.run(
        ["git", "check-ignore", "-z", "--stdin"],
        cwd=claude_dir,
        check=False,
        input="\0".join(names) + "\0",
        capture_output=True,
        text=True,
    )
    if proc.returncode not in (0, 1):
        return set()
    return {p for p in proc.stdout.split("\0") if p}


def synced_items(claude_dir, tracked):
    """Top-level items of the pipeline source dir that scripts/install-claude-config.sh syncs.
    Names come from disk and from the index: an item on disk but untracked, or tracked but gone from disk,
    is listed. A disk-only item that git ignores is a local artifact (a lock file), not a synced item, so it is dropped."""
    prefix = LEGACY_PIPELINE_SRC_DIR if os.path.basename(os.path.normpath(claude_dir)) == LEGACY_PIPELINE_SRC_DIR else PIPELINE_SRC_DIR
    disk = set(os.listdir(claude_dir))
    indexed = {p[len(prefix) + 1 :].split("/")[0] for p in tracked if p.startswith(prefix + "/")}
    names = disk | indexed
    ignored = git_ignored(claude_dir, sorted(disk - indexed))
    return [f"{prefix}/{name}" for name in sorted(names) if name not in CLAUDE_CONFIG_SKIP and name not in ignored]


class ConsumerFilesTest(unittest.TestCase):
    def setUp(self):
        self.tracked = tracked_files()

    def test_consumer_dirs_have_tracked_files(self):
        self.assertEqual(missing(self.tracked, CONSUMER_DIRS), [])

    def test_pinned_consumer_files_stay_tracked(self):
        self.assertEqual(missing(self.tracked, PINNED), [])

    def test_every_synced_top_level_item_is_tracked(self):
        self.assertEqual(missing(self.tracked, synced_items(CLAUDE, self.tracked)), [])

    def test_synced_item_on_disk_but_untracked_is_reported(self):
        # Mutation: index without paths.json while the disk lists it must report it missing.
        without = [p for p in self.tracked if p != "agent-pipeline/paths.json"]
        with tempfile.TemporaryDirectory() as tmp:
            open(os.path.join(tmp, "paths.json"), "w").close()
            items = synced_items(tmp, without)
            self.assertEqual(missing(without, items), ["agent-pipeline/paths.json"])

    def test_git_ignored_disk_only_item_is_not_synced(self):
        # Mutation: an ignored disk-only lock file must not be listed; an untracked, non-ignored file still must.
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "init", "-q", tmp], check=True)
            claude = os.path.join(tmp, ".claude")
            os.mkdir(claude)
            with open(os.path.join(tmp, ".gitignore"), "w") as fh:
                fh.write(".claude/*.lock\n")
            open(os.path.join(claude, "scheduled_tasks.lock"), "w").close()
            open(os.path.join(claude, "notes.md"), "w").close()
            items = synced_items(claude, [])
            self.assertNotIn(".claude/scheduled_tasks.lock", items)
            self.assertIn(".claude/notes.md", items)

    def test_check_reports_untracked_pinned_file(self):
        # Mutation: a copy of the tracked list without dev.md must report it missing.
        without_dev = [p for p in self.tracked if p != "agent-pipeline/agents/dev.md"]
        self.assertEqual(missing(without_dev, ["agent-pipeline/agents/dev.md"]), ["agent-pipeline/agents/dev.md"])
