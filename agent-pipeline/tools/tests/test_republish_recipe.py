"""The `publish` block: each target the plan names is published, by its own command or in one publisher session for the artifacts; nothing else is."""

import argparse
import os
import shlex
import signal
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ops_steps
from pipeline import publish_run
from pipeline.configuration import PUBLISH_KEY, SCRATCH_DIR, WORK_DIR, ConfigError, publish_entries
from pipeline.configuration.publish import named_targets, publish_words
from pipeline.phases_publish import publish_steps

URL = "https://claude.ai/artifact/course-a-page"
OTHER = "https://claude.ai/artifact/other"
PAGE = {"cwd": "site", "build": "make build OUT={out}", "artifact": URL, "page": "dist/index.html", "files": {"app.js": "dist/app.js"}}
SITE = {"build": "make site", "run": "rsync -a dist/ web:/srv/", "url": "https://example.org/"}


class FolderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="synthetic-publish-")
        self.addCleanup(tmp.cleanup)
        self.d = tmp.name
        self.out_dir = os.path.join(os.path.abspath(self.d), WORK_DIR, "s1", SCRATCH_DIR)

    def steps(self, entries, words, live=False):
        c = types.SimpleNamespace(
            a=argparse.Namespace(dir=self.d, stage="s1"),
            flags={"index": False, "ui": live, "live": live},
            stage="s1",
            cfg={PUBLISH_KEY: publish_entries({PUBLISH_KEY: entries})},
            pub=bool(entries),
            pub_words=set(words),
        )
        return [s for batch in publish_steps(c) for s in batch]


class ArtifactTest(FolderTest):
    def prompt(self, entries, words=("page",)):
        (step,) = self.steps(entries, words)
        self.assertEqual((step["id"], step["agent"]), ("republish", "publisher"))
        return step["prompt"]

    def test_the_brief_has_build_cwd_page_and_files(self):
        text = self.prompt({"page": PAGE})
        for part in ("make build OUT=", os.path.join(os.path.abspath(self.d), "site"), "`dist/index.html`", "`app.js` from `dist/app.js`", self.out_dir, URL):
            self.assertIn(part, text)
        self.assertNotIn("{out}", text)
        for rule in ("never create a new artifact", "omit the icon", "VERDICT: DONE|FAIL"):
            self.assertIn(rule, text)

    def test_out_placeholder_in_page_and_files_is_the_scratch_dir(self):
        text = self.prompt({"page": {"artifact": URL, "build": "make", "page": "{out}/a/index.html", "files": {"app.js": "{out}/a/app.js"}}})
        self.assertIn(f"`{self.out_dir}/a/index.html`", text)
        self.assertIn(f"`app.js` from `{self.out_dir}/a/app.js`", text)

    def test_only_the_named_targets_are_in_it_by_name_or_address(self):
        both = {"page": PAGE, "other": {**PAGE, "artifact": OTHER, "build": "echo other"}}
        self.assertNotIn("echo other", self.prompt(both))
        self.assertNotIn("make build", self.prompt(both, [OTHER]))
        self.assertIn("echo other", self.prompt(both, ["page", OTHER]))

    def test_defaults_are_the_project_folder_and_no_files(self):
        text = self.prompt({"page": {"artifact": URL, "build": "make", "page": "index.html"}})
        self.assertIn(f"run `make` in `{os.path.normpath(os.path.abspath(self.d))}`", text)
        self.assertNotIn("plus these files", text)


class StepTest(FolderTest):
    def test_a_run_target_is_a_script_step_and_no_session(self):
        (step,) = self.steps({"site": SITE, "page": PAGE}, ["site"])
        self.assertEqual((step["id"], step["agent"]), ("publish-run", "script"))
        self.assertIn("ops_steps.py publish --ids site --dir", step["prompt"])

    def test_both_kinds_give_both_steps(self):
        self.assertEqual([s["id"] for s in self.steps({"site": SITE, "page": PAGE}, ["site", URL])], ["publish-run", "republish"])

    def test_a_word_that_names_no_target_reaches_the_script_which_fails(self):
        (step,) = self.steps({"page": PAGE}, [f"{URL}-v2"])
        self.assertEqual(step["id"], "publish-run")
        self.assertIn(shlex.quote(f"{URL}-v2"), step["prompt"])

    def test_without_a_publish_block_nothing_is_published(self):
        self.assertEqual(self.steps({}, [URL]), [])

    def test_the_live_check_opens_the_addresses_of_the_named_targets(self):
        steps = self.steps({"site": SITE, "page": PAGE, "pkg": {"run": "npm publish"}}, ["site", "pkg"], live=True)
        self.assertEqual([s["id"] for s in steps], ["publish-run", "live-check", "live-check-stop"])
        self.assertIn("https://example.org/", steps[1]["prompt"])
        self.assertNotIn(URL, steps[1]["prompt"])
        self.assertEqual([s["id"] for s in self.steps({"pkg": {"run": "npm publish"}}, ["pkg"], live=True)], ["publish-run"])


class RunTest(FolderTest):
    def publish(self, entries, *names, stage="s1"):
        with mock.patch.object(publish_run, "project", return_value={PUBLISH_KEY: publish_entries({PUBLISH_KEY: entries})}):
            return publish_run.publish(self.d, stage, list(names))

    def test_it_builds_then_publishes_in_the_folder_of_the_target(self):
        Path(self.d, "sub").mkdir()
        ok, lines = self.publish({"site": {"cwd": "sub", "build": "sh -c 'echo built > \"$0\"/f' {out}", "run": "cp {out}/f live"}}, "site")
        self.assertEqual((ok, lines), (True, ["site: published"]))
        self.assertEqual(Path(self.d, "sub", "live").read_text(encoding="utf-8"), "built\n")

    def test_a_failed_build_publishes_nothing_and_stops_the_rest(self):
        targets = {"one": {"run": "true"}, "two": {"build": "sh -c 'echo why; exit 3'", "run": "touch live"}, "three": {"run": "touch live"}}
        ok, lines = self.publish(targets, "one", "two", "three")
        self.assertFalse(ok)
        self.assertEqual((lines[0], lines[-1]), ("one: published", "three: not tried"))
        self.assertIn("exited 3:\nwhy", lines[1])
        self.assertFalse(Path(self.d, "live").exists())

    def test_a_retry_leaves_out_what_this_stage_published_and_runs_what_failed(self):
        targets = {"one": {"run": "sh -c 'echo x >> one'"}, "two": {"run": "sh -c 'echo x >> two; test -e ready'"}}
        self.assertFalse(self.publish(targets, "one", "two")[0])
        Path(self.d, "ready").touch()
        self.assertEqual(self.publish(targets, "one", "two"), (True, ["one: published by an earlier try of this stage, not run again", "two: published"]))
        self.assertEqual([Path(self.d, name).read_text(encoding="utf-8") for name in ("one", "two")], ["x\n", "x\nx\n"])
        self.assertTrue(self.publish(targets, "one", stage="s2")[0])  # another stage has a new result
        self.assertEqual(Path(self.d, "one").read_text(encoding="utf-8"), "x\nx\n")

    def test_a_command_past_its_limit_is_stopped_with_what_it_started(self):
        run = "sh -c 'sleep 60 >/dev/null 2>&1 & echo $! > child; wait'"  # the child holds no pipe of the run, so only a kill ends it
        with mock.patch.object(publish_run, "tool_setting", return_value=1):
            ok, lines = self.publish({"site": {"run": run}}, "site")
        self.assertFalse(ok)
        self.assertIn("ran past 1 s and was stopped", lines[0])
        child = int(Path(self.d, "child").read_text(encoding="utf-8"))
        for _ in range(50):  # a killed process stays listed until its new parent reads its exit
            state = subprocess.run(["ps", "-o", "stat=", "-p", str(child)], capture_output=True, text=True, check=False).stdout.strip()
            if not state or state.startswith("Z"):
                return
            time.sleep(0.1)
        os.kill(child, signal.SIGKILL)
        self.fail("the background child still runs")

    def test_a_missing_program_and_an_unknown_name_fail(self):
        self.assertIn("could not start", self.publish({"site": {"run": "no-such-program-here"}}, "site")[1][0])
        self.assertEqual(self.publish({"page": PAGE}, "page")[0], False)

    def test_the_command_reads_the_block_and_the_env_of_the_project(self):
        Path(self.d, "pipeline.json").write_text(
            '{"env": {"SITE_MODE": "test"}, "publish": {"site": {"run": "sh -c \'echo $SITE_MODE > live\'"}}}', encoding="utf-8"
        )
        self.assertEqual(ops_steps.main(["publish", "--dir", self.d, "--stage", "s1", "--ids", "site"]), 0)
        self.assertEqual(Path(self.d, "live").read_text(encoding="utf-8"), "test\n")


class BlockTest(unittest.TestCase):
    def test_a_wrong_target_is_refused_by_name(self):
        cases: tuple[tuple[dict, str], ...] = (
            ({"run": "make && make install"}, "`run` must be one command"),
            ({"build": "make"}, "needs either `run`"),
            ({**PAGE, "run": "make"}, "needs either `run`"),
            ({"artifact": URL, "page": "x"}, "`build` must be one command"),
            ({"artifact": URL, "build": "make"}, "`page` is missing"),
            ({"artifact": 1, "build": "make", "page": "x"}, "`artifact` must be the URL"),
            ({"run": "make", "page": "x"}, "`page` is unknown"),
            ({"run": "make", "cwd": "../x"}, "inside the project"),
            ({"run": "make", "cwd": "/etc"}, "inside the project"),
            ({"run": "make", "cwd": "a/../../x"}, "inside the project"),
            ({**PAGE, "files": {"../x.js": "f"}}, "must be relative"),
            ({**PAGE, "files": {"/abs.js": "f"}}, "must be relative"),
        )
        for entry, words in cases:
            with self.subTest(entry), self.assertRaises(ConfigError) as caught:
                publish_entries({PUBLISH_KEY: {"site": entry}})
            self.assertIn("target `site`: ", str(caught.exception))
            self.assertIn(words, str(caught.exception))
        for block in (["not", "a", "map"], {"two words": SITE}, {"-rf": SITE}):
            with self.subTest(block), self.assertRaises(ConfigError):
                publish_entries({PUBLISH_KEY: block})

    def test_absent_setting_is_empty(self):
        self.assertEqual(publish_entries({}), {})

    def test_the_old_form_gets_a_name_from_the_folder_of_its_page(self):
        old = {"build": "make", "page": "{out}/n5/index.html"}
        found = named_targets({URL: old, OTHER: old, "site": SITE})
        self.assertEqual(found, {"n5": {"artifact": URL, **old}, "n5-2": {"artifact": OTHER, **old}, "site": SITE})
        self.assertEqual(named_targets(found), found)

    def test_the_old_form_loads_with_a_key_it_does_not_know_and_an_empty_folder(self):
        old = {"build": "make", "page": "n5/index.html", "note": "by hand before", "cwd": None}
        want = {"cwd": ".", "build": "make", "artifact": URL, "page": "n5/index.html", "files": {}}
        self.assertEqual(publish_entries({PUBLISH_KEY: {URL: old}}), {"n5": want})

    def test_the_old_form_names_the_field_it_misses(self):
        for entry, field in (({"build": "make"}, "page"), ({"page": "index.html"}, "build"), ({"build": "make", "page": 1}, "page")):
            with self.subTest(entry), self.assertRaises(ConfigError) as caught:
                publish_entries({PUBLISH_KEY: {URL: entry}})
            self.assertIn(f"target `{URL}`: `{field}` is missing", str(caught.exception))

    def test_every_publish_line_counts(self):
        self.assertEqual(publish_words(f"PUBLISH: site, {URL}\ntext\npublish: pkg\n"), {"site", URL, "pkg"})


if __name__ == "__main__":
    unittest.main()
