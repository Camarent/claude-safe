"""The pipeline source dir resolver, the walk-up repo helper and the anchored moved-item pattern.

Probes that must match are built by concatenation: this file is tracked, so the no-repo-relative-moved-item scan would find them written whole."""

import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from pipeline import plan_ptest
from pipeline.configuration import defaults, literals, planning, planning_affected
from pipeline.configuration.pipeline_src import LEGACY_PIPELINE_SRC_DIR, PIPELINE_SRC_DIR, REPO_REL_MOVED_RE, pipeline_src_dir
from repo_layout import pipeline_src, repo_root

DECOYS = (
    "</root/.claude/tools>",
    "~/.claude/tools",
    "$HOME/.claude/tools",
    "${HOME}/.claude/tools",
    "<x.claude/tools>",
    "<.claude/CLAUDE.md>",
    "<.claude/logs>",
    "<.claude/parked>",
    "<.claude/projects>",
    "<.claude/settings.local.json>",
    "<.claude.json>",
    "<" + LEGACY_PIPELINE_SRC_DIR + "/toolsx>",
)


def _rel(item: str) -> str:
    """Return the legacy-dir path of one moved item, built here so this file holds no written path."""
    return LEGACY_PIPELINE_SRC_DIR + "/" + item


PROBES = (
    "<" + _rel("tools/ptest.py") + ">",
    _rel("agents"),
    "Read " + _rel("paths.json") + " once.",
    "Edit " + _rel("settings.json") + ". Done.",
    "Run " + _rel("commands") + " first.",
    '"' + _rel("bin-host") + '"',
    "(" + _rel("skills") + ")",
    "$root/" + _rel("practices"),
    "`" + _rel("ORCHESTRATOR.md") + "`",
)


class PipelineSrcDirTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_falls_back_to_legacy_dir_without_agent_pipeline(self):
        self.assertEqual(pipeline_src_dir(self.root), self.root / LEGACY_PIPELINE_SRC_DIR)

    def test_picks_agent_pipeline_when_the_root_holds_it(self):
        (self.root / PIPELINE_SRC_DIR).mkdir()
        self.assertEqual(pipeline_src_dir(self.root), self.root / PIPELINE_SRC_DIR)


class RepoRootTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root / "scripts").mkdir()
        (self.root / "scripts" / "dev.sh").write_text("")
        (self.root / "pipeline.json").write_text("{}")

    def test_finds_root_from_nested_path(self):
        nested = self.root / "a" / "b" / "c"
        nested.mkdir(parents=True)
        self.assertEqual(repo_root(nested), self.root)

    def test_pipeline_src_of_this_checkout_holds_tools(self):
        self.assertTrue((pipeline_src(__file__) / "tools").is_dir())


QUOTED_SRC_NAME = '"' + PIPELINE_SRC_DIR  # built here: this file is tracked, so the name is not written whole
PATH_SOURCES = (
    Path(HERE).parent / "pipeline" / "configuration" / "literals.py",
    Path(HERE).parent / "pipeline" / "configuration" / "planning.py",
    Path(HERE).parent / "pipeline" / "configuration" / "defaults.py",
    Path(HERE).parent / "pipeline" / "plan_ptest.py",
)


class PipelineSrcPathsTest(unittest.TestCase):
    def test_path_sources_hold_no_quoted_src_dir_name(self):
        for source in PATH_SOURCES:
            with self.subTest(source=source.name):
                self.assertNotIn(QUOTED_SRC_NAME, source.read_text(encoding="utf-8"))

    def test_path_constants_start_with_src_dir(self):
        prefix = PIPELINE_SRC_DIR + "/"
        constants = (
            literals.RUFF_BASELINE_SCAN,
            literals.NO_LIT_SCAN,
            planning_affected.AFFECTED_SOURCE_ROOT,
            defaults.DOCS_LINKS_FALLBACK,
            plan_ptest.PTEST_DIR,
        )
        for value in constants:
            with self.subTest(value=value):
                self.assertTrue(value.startswith(prefix))
        self.assertIn(prefix + "practices/", planning.HAND_DOC_DIRS)


class MovedItemPatternTest(unittest.TestCase):
    def test_decoys_do_not_match(self):
        for decoy in DECOYS:
            with self.subTest(decoy=decoy):
                self.assertIsNone(REPO_REL_MOVED_RE.search(decoy))

    def test_repo_relative_moved_item_matches(self):
        for probe in PROBES:
            with self.subTest(probe=probe):
                self.assertIsNotNone(REPO_REL_MOVED_RE.search(probe))


if __name__ == "__main__":
    unittest.main()
