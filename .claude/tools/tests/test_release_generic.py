import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.support.release_generic import GenericCase


class DueFromTitle(GenericCase):
    def test_feat_title_bumps_minor_and_commits_the_version(self):
        self.assertEqual(self.bump(), "minor bump v0.1.5 -> v0.2.0 (VERSION)")
        self.assertEqual(self.r("VERSION"), "0.2.0\n")
        self.assertEqual(self.out("log", "-1", "--format=%s"), "chore(release): v0.2.0")

    def test_fix_title_bumps_patch(self):
        self.set_title("fix: handle empty input")
        self.assertEqual(self.bump(), "patch bump v0.1.5 -> v0.1.6 (VERSION)")
        self.assertEqual(self.r("VERSION"), "0.1.6\n")

    def test_breaking_title_bumps_major(self):
        self.set_title("feat!: drop the old flag")
        self.assertEqual(self.bump(), "major bump v0.1.5 -> v1.0.0 (VERSION)")
        self.assertEqual(self.r("VERSION"), "1.0.0\n")

    def test_docs_title_is_not_release_worthy_and_commits_nothing(self):
        self.set_title("docs: fix the readme")
        head = self.rev("stage/s")
        self.assertEqual(self.bump(), "no release due: docs is not release-worthy")
        self.assertEqual(self.rev("stage/s"), head)

    def test_docs_title_creates_no_tag(self):
        self.set_title("docs: explain a tool")
        self.land()
        self.assertEqual(self.release(), "no release due: docs is not release-worthy")
        self.assertEqual(self.out("tag", "-l"), "")


class ExplicitLevel(GenericCase):
    def test_tasks_release_line_raises_a_fix_to_major(self):
        self.set_title("fix: x", "release: major\n")
        self.assertEqual(self.bump(), "major bump v0.1.5 -> v1.0.0 (VERSION)")

    def test_tasks_release_line_cannot_lower_a_feat(self):
        self.set_title("feat: x", "release: patch\n")
        self.assertEqual(self.bump(), "minor bump v0.1.5 -> v0.2.0 (VERSION)")


class TagPattern(GenericCase):
    def test_custom_tag_pattern_tags_the_landed_commit(self):
        self.cfg["release"]["tag_pattern"] = "rel-{version}"
        self.land()
        note = self.release()
        self.assertEqual(note, f"tagged rel-0.1.5 on {self.rev('master')[:8]} (local-only repo, no release)")
        self.assertEqual(self.rev("rel-0.1.5^{commit}"), self.rev("master"))


class ScriptWins(GenericCase):
    def test_release_script_and_release_section_use_the_script(self):
        # docs title: generic mode would release nothing, so a bump here proves the script path ran
        self.set_title("docs: x")
        self.w(
            "hook.sh",
            '#!/usr/bin/env bash\ncase "$1" in\n  current) if [ -n "${2:-}" ]; then git show "$2:VERSION"; else cat VERSION; fi ;;\n  set) sed -i "s/$2/$3/" VERSION; echo VERSION ;;\nesac\n',
        )
        self.cfg["release_script"] = "hook.sh"
        self.assertEqual(self.bump(), "patch bump v0.1.5 -> v0.1.6 (VERSION)")
        self.assertEqual(self.r("VERSION"), "0.1.6\n")
