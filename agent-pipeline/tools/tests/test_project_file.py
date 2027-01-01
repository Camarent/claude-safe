"""The new form of pipeline.json: each key sets its internal setting, a wrong key is refused, and an old file and its rewritten form load to the same settings."""

import contextlib
import copy
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, TOOLS)
from pipeline.configuration import PROJECT_DEFAULTS, project, tool_setting
from pipeline.configuration.errors import ConfigError
from pipeline.configuration.literals import _SETTINGS
from pipeline.configuration.project_file import NEW_KEYS, ROWS, SHARED_KEYS, advisories, as_internal, effective, left_out, new_form, parse, to_internal
from pipeline.configuration.removed import OLD_SETTINGS, REMOVED_SETTINGS

PROJECT_MODULE: Any = sys.modules["pipeline.configuration.project"]  # the package attribute of that name is the function
FILES = sorted(Path(TOOLS, "tests", "fixtures", "project_files").glob("*.json"))  # copies of real project files, names and secrets replaced
OWN_FILE = [path for path in (Path(TOOLS).parent.parent / "pipeline.json",) if path.is_file()]  # this repo's own; an installed copy of the tools has none
CHECK = {"name": "unit", "cmd": "make unit"}
COMMAND_LIMITS = ("SCRIPT_TIMEOUT_S", "ACCEPTANCE_TIMEOUT_S", "LONG_CMD_TIMEOUT_S", "PR_GATE_TIMEOUT_S")

# one value per key of the new form -> the internal settings it gives
EXAMPLES: dict[str, tuple[Any, dict[str, Any]]] = {
    "env": ({"APP_CONFIG": "test.toml"}, {"test_env": {"APP_CONFIG": "test.toml"}}),
    "tools": (["npm", "bash tests/"], {"allow": ["Bash(npm *)", "Bash(bash tests/*)"]}),
    "seed": (["target/app"], {"seed_build": ["target/app"]}),
    "nested_repos": ({"dir": "sub/", "ignore": ["tmp/"]}, {"nested_repo_dir_prefix": "sub/", "nested_repo_excludes": ["tmp/"]}),
    "setup": (["npm ci"], {"worktree_setup": ["npm ci"]}),
    "build": (["npm run build"], {"acceptance_prep": ["npm run build"]}),
    "format": ("fmt {files}", {"dev_fix_cmd": "fmt {files}"}),
    "quick_check": ("make quick", {"dev_end_check_cmd": "make quick"}),
    "checks": (
        {"task": [CHECK], "merge": [{"name": "m", "cmd": "make m"}], "final": [{"name": "f", "cmd": "make f", "parallel": "js"}]},
        {"gates": [CHECK], "gates_merge": [{"name": "m", "cmd": "make m"}], "gates_final": [{"name": "f", "cmd": "make f", "parallel": "js"}]},
    ),
    "test_files": ({"*.py": "pytest {files}"}, {"affected_test_cmd": {"*.py": "pytest {files}"}}),
    "branch": ("main", {"branch_release": "main"}),
    "ci": (
        {"use_for_gates": False, "covers_final": True, "optional": ["a"], "required": ["b"], "only": ["curl"], "path": "/bin"},
        {
            "ci_available": False,
            "final_gates": "ci",
            "checks_optional": ["a"],
            "checks_required": ["b"],
            "ci_drift_ignore": ["curl"],
            "tool_settings": {"ci_path": "/bin"},
        },
    ),
    "ui": (
        {"paths": ["web/*.js"], "flows": "flows.json", "serve": ["npm run serve"], "own_browser_tests": True},
        {"ui_paths": ["web/*.js"], "ux_flows": "flows.json", "serve_commands": ["npm run serve"], "webtest_tools_available": False},
    ),
    "public": (
        {"words": ["w"], "skip": ["s"], "name_hashes": ["h"], "root_files": ["r"]},
        {"public_forbidden_words": ["w"], "public_words_skip_files": ["s"], "public_name_hashes": ["h"], "public_root_allowed_files": ["r"]},
    ),
    "limits": (
        {"command_s": 3600},
        {
            "worktree_setup_timeout": 3600,
            "tool_settings": {"script_timeout_s": 3600, "acceptance_timeout_s": 3600, "long_cmd_timeout_s": 3600, "pr_gate_timeout_s": 3600},
        },
    ),
}


class TranslationTest(unittest.TestCase):
    def test_every_key_sets_its_internal_settings(self):
        self.assertEqual(sorted(EXAMPLES), sorted(NEW_KEYS))
        self.assertEqual(len(NEW_KEYS) + len(SHARED_KEYS), 18)
        for key, (value, internal) in EXAMPLES.items():
            with self.subTest(key):
                self.assertEqual(to_internal({key: value}, implied=False).settings, internal)

    def test_every_key_comes_back_from_its_internal_settings(self):
        for key, (value, internal) in EXAMPLES.items():
            with self.subTest(key):
                self.assertEqual(new_form({"worktrees": True, **internal}), {key: value})

    def test_a_format_command_without_files_is_the_one_the_agent_runs(self):
        self.assertEqual(to_internal({"format": "make fmt"}, implied=False).settings, {"dev_format_cmd": "make fmt"})

    def test_a_file_of_the_new_form_has_worktrees_and_the_links_check(self):
        links = {"name": "links", "cmd": "make links"}
        found = as_internal({"checks": {"task": [CHECK], "final": [links]}})
        self.assertEqual((found["worktrees"], found["docs_links_cmd"]), (True, "make links"))

    def test_an_old_file_gets_neither(self):
        old: dict[str, Any] = {"gates": [{"name": "links", "cmd": "make links"}], "release": None, "guidelines": {}}
        self.assertEqual(as_internal(old), old)

    def test_an_old_name_still_overrules_what_the_new_form_only_implies(self):
        checks = {"task": [{"name": "links", "cmd": "make links"}]}
        found = as_internal({"checks": checks, "worktrees": False, "docs_links_cmd": "other"})
        self.assertEqual((found["worktrees"], found["docs_links_cmd"]), (False, "other"))

    def test_the_input_is_not_changed(self):
        data = {"tool_settings": {"overload_waits_s": [3]}, "ci": {"path": "/bin"}, "checks": {"task": [CHECK]}}
        before = copy.deepcopy(data)
        found = as_internal(data)
        found["gates"][0]["name"] = "other"
        self.assertEqual(data, before)
        self.assertEqual(found["tool_settings"], {"overload_waits_s": [3], "ci_path": "/bin"})

    def test_a_wrong_key_or_value_is_refused_by_name(self):
        cases: tuple[tuple[dict, str], ...] = (
            ({"checks": {"tasks": [CHECK]}}, "`checks.tasks` is unknown"),
            ({"checks": [CHECK]}, "`checks` must be an object"),
            ({"checks": {"task": "make"}}, "`checks.task` must be a list"),
            ({"env": {"A": 1}}, "`env` must be a map"),
            ({"env": None}, "`env` must be a map"),
            ({"setup": "npm ci"}, "`setup` must be a list of texts"),
            ({"tools": ["Bash(npm *)"]}, "`tools` must be a list of first words"),
            ({"ci": {"covers_final": "ci"}}, "`ci.covers_final` must be true or false"),
            ({"limits": {"command_s": 0}}, "`limits.command_s` must be a number"),
            ({"limits": {"command_s": True}}, "`limits.command_s` must be a number"),
            ({"limits": {"command_s": float("inf")}}, "`limits.command_s` must be a number"),
            ({"checks": {"task": [{**CHECK, "timeout": 5}]}}, "`checks.task` must be a list of {name, cmd, parallel} objects: no other field"),
            ({"checks": {"merge": [{"name": "a", "cmd": ["make"]}]}}, "`checks.merge` must be a list"),
            ({"test_files": {"*.py": ""}}, "`test_files` must be a map"),
        )
        for data, words in cases:
            with self.subTest(words), self.assertRaises(ConfigError) as caught:
                as_internal(data)
            self.assertIn(words, str(caught.exception))

    def test_a_near_miss_of_a_known_key_is_refused(self):
        for name, known in (
            ("Checks", "checks"),
            ("check", "checks"),
            ("Env", "env"),
            ("envs", "env"),
            ("Test_files", "test_files"),
            ("test-files", "test_files"),
            ("chekcs", "checks"),
            ("gatess", "gates"),
        ):
            with self.subTest(name), self.assertRaisesRegex(ConfigError, f"`{name}` is not a setting: did you mean `{known}`"):
                as_internal({name: {}})

    def test_every_known_name_and_a_far_one_load(self):
        for name in ("gates", "worktrees", "ci_available", "cheking", "my_own_note"):
            with self.subTest(name):
                self.assertEqual(as_internal({name: None}), {name: None})

    def test_a_key_given_twice_or_a_number_json_does_not_have_is_refused(self):
        for text, words in (
            ('{"checks": {"task": []}, "checks": {"final": []}}', "`checks` stands twice"),
            ('{"ci": {"only": ["a"], "only": ["b"]}}', "`only` stands twice"),
            ('{"limits": {"command_s": NaN}}', "NaN is no JSON number"),
            ('{"phase_size": Infinity}', "Infinity is no JSON number"),
        ):
            with self.subTest(text), self.assertRaisesRegex(ConfigError, words):
                parse(text)


class LoaderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        told: Any = mock.patch.object(PROJECT_MODULE, "_TOLD_CLASH", set())
        told.start()
        self.addCleanup(told.stop)

    def write(self, data, name="pipeline.json"):
        Path(self.root, name).write_text(json.dumps(data), encoding="utf-8")

    def load(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            return project(self.root), err.getvalue()

    def test_the_new_form_wins_over_the_old_and_one_line_says_so(self):
        self.write({"gates": [{"name": "old", "cmd": "old"}], "checks": {"task": [CHECK]}, "ci": {"path": "/new"}, "tool_settings": {"ci_path": "/old"}})
        cfg, err = self.load()
        self.assertEqual(cfg["gates"], [CHECK])
        self.assertEqual(tool_setting("CI_PATH", cfg=cfg), "/new")
        self.assertEqual(err.count("`checks.task` and its old name `gates` are both set: `checks.task` is used; remove `gates`"), 1)
        self.assertEqual(err.count("`ci.path` and its old name `tool_settings.ci_path`"), 1)
        os.utime(Path(self.root, "pipeline.json"), ns=(1, 1))  # loaded again, told once
        self.assertEqual(self.load()[1], "")

    def test_a_mixed_file_keeps_both_halves(self):
        self.write({"worktree_setup": ["npm ci"], "env": {"A": "b"}})
        cfg, err = self.load()
        self.assertEqual((cfg["worktree_setup"], cfg["test_env"], err), (["npm ci"], {"A": "b"}, ""))

    def test_the_local_file_and_the_override_may_use_either_form(self):
        self.write({"checks": {"task": [CHECK]}, "worktrees": False, "setup": ["one"]})
        self.write({"setup": ["two"], "env": {"A": "local"}}, "pipeline.local.json")
        with mock.patch.dict(os.environ, {"PIPELINE_OVERRIDES": '{"env": {"A": "run"}}'}):
            cfg, _ = self.load()
        self.assertEqual((cfg["worktree_setup"], cfg["test_env"], cfg["gates"], cfg["worktrees"]), (["two"], {"A": "run"}, [CHECK], False))

    def test_the_command_limit_reaches_each_limit(self):
        self.write({"limits": {"command_s": 3600}})
        cfg, _ = self.load()
        self.assertEqual({tool_setting(name, cfg=cfg) for name in COMMAND_LIMITS} | {cfg["worktree_setup_timeout"]}, {3600})

    def test_a_source_changes_only_the_tool_settings_it_names(self):
        self.write({"limits": {"command_s": 5}, "tool_settings": {"overload_waits_s": [3]}})
        self.write({"ci": {"path": "/p"}}, "pipeline.local.json")
        with mock.patch.dict(os.environ, {"PIPELINE_OVERRIDES": '{"tool_settings": {"max_tries": 7}}'}):
            cfg, _ = self.load()
        self.assertEqual({tool_setting(name, cfg=cfg) for name in COMMAND_LIMITS}, {5})
        self.assertEqual((tool_setting("CI_PATH", cfg=cfg), cfg["tool_settings"]["max_tries"], cfg["tool_settings"]["overload_waits_s"]), ("/p", 7, [3]))
        self.assertEqual(PROJECT_DEFAULTS["tool_settings"], {})

    def test_an_error_names_the_source_it_comes_from(self):
        cases = (
            ('{"env": []}', "pipeline.local.json: `env` must be"),
            ('{"gates": [{"name": "a"}]}', "pipeline.local.json: `gates` entry"),
            ('{"checks": {"task": [{"name": "a"}]}}', "pipeline.local.json: `checks.task` entry"),
            ('{"env": {}, "env": {}}', "pipeline.local.json: `env` stands twice"),
        )
        self.write({"gates": [CHECK]})
        for text, words in cases:
            Path(self.root, "pipeline.local.json").write_text(text, encoding="utf-8")
            with self.subTest(words), self.assertRaises(ConfigError) as caught:
                project(self.root)
            self.assertTrue(str(caught.exception).startswith(words), caught.exception)
        Path(self.root, "pipeline.local.json").unlink()
        with mock.patch.dict(os.environ, {"PIPELINE_OVERRIDES": '{"Env": {}}'}), self.assertRaisesRegex(ConfigError, "^PIPELINE_OVERRIDES: `Env`"):
            project(self.root)

    def test_an_error_names_the_key_of_the_file(self):
        for data, key in (({"checks": {"task": [{"name": "a"}]}}, "`checks.task`"), ({"gates": [{"name": "a"}]}, "`gates`")):
            self.write(data)
            with self.subTest(key), self.assertRaises(ConfigError) as caught:
                project(self.root)
            self.assertIn(f"{key} entry `a` has an empty `cmd`", str(caught.exception))


class RewriteTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name

    def loaded(self, data):
        Path(self.root, "pipeline.json").write_text(json.dumps(data), encoding="utf-8")
        PROJECT_MODULE.clear_cache()
        return project(self.root)

    def test_an_old_file_and_its_new_form_load_to_the_same_settings(self):
        self.assertEqual(len(FILES), 5)
        for path in [*FILES, *OWN_FILE]:
            with self.subTest(path.name):
                old = json.loads(path.read_text(encoding="utf-8"))
                new = new_form(old)
                before, after = self.loaded(old), self.loaded(new)
                no_effect = {k for k in before if before[k] == [] and k not in PROJECT_DEFAULTS}
                self.assertEqual(*(json.dumps({k: v for k, v in sorted(cfg.items()) if k not in no_effect}) for cfg in (before, after)))
                self.assertEqual([k for k in new if k in {row.old[0] for row in ROWS} and k not in ("dev_format_cmd",)], [])
                self.assertEqual(new_form(new), new)

    def test_every_name_of_a_real_file_that_no_code_reads_is_said_to_be_ignored(self):
        read = {*PROJECT_DEFAULTS, *NEW_KEYS, *SHARED_KEYS, *OLD_SETTINGS, *(row.old[0] for row in ROWS)}
        gone = {path.name: [name for name in json.loads(path.read_text(encoding="utf-8")) if name not in read] for path in FILES}
        self.assertLessEqual({"gate_watch", "prereview", "docs_impact_gate", "each"}, {name for names in gone.values() for name in names})
        for path in FILES:
            lines = advisories(json.loads(path.read_text(encoding="utf-8")))
            for name in gone[path.name]:
                with self.subTest(path.name, name=name):
                    self.assertEqual([line.startswith(f"`{name}` is ignored: ") for line in lines if f"`{name}`" in line.partition(" ")[0]], [True])

    def test_what_the_new_form_cannot_say_stays_under_its_old_name(self):
        for old in (
            {"allow": ["Bash(npm *)", "WebFetch"]},
            {"allow": ["Bash(make)"]},
            {"affected_test_cmd": "pytest {files}"},
            {"test_env": {"PORT": 1}},
            {"worktree_setup_timeout": 60},
            {"dev_fix_cmd": "make fix"},
            {"tool_settings": {"script_timeout_s": 60}},
            {"public_words_skip_files": [""]},
        ):
            with self.subTest(old):
                self.assertEqual(new_form({"setup": ["a"], **old}), {"setup": ["a"], **old})

    def test_a_file_without_worktrees_does_not_get_them(self):
        self.assertEqual(new_form({"gates": [CHECK]}), {"checks": {"task": [CHECK]}, "worktrees": False})

    def test_a_links_gate_that_was_no_links_command_does_not_become_one(self):
        links = [{"name": "links", "cmd": "make links"}]
        self.assertEqual(new_form({"worktrees": True, "gates": links}), {"checks": {"task": links}, "docs_links_cmd": ""})

    def test_an_empty_list_with_a_meaning_is_kept(self):
        self.assertEqual(new_form({"worktrees": True, "public_words_skip_files": []}), {"public": {"skip": []}})

    def test_both_formatters_of_a_file_are_kept(self):
        old = {"worktrees": True, "dev_fix_cmd": "fix {files}", "dev_format_cmd": "fmt"}
        self.assertEqual(new_form(old), {"format": "fix {files}", "dev_format_cmd": "fmt"})

    def test_settings_without_effect_go(self):
        old = {"worktrees": True, "gates": [CHECK], "gates_merge": [], "each": [], "artifacts": {}, "entry_probe": True, "audit_file": "AUDIT.md"}
        self.assertEqual(new_form(old), {"checks": {"task": [CHECK]}})
        self.assertEqual(effective({"worktrees": False, "each": []}), {})

    def test_what_is_left_out_is_named_with_the_reason_and_without_its_value(self):
        links = [{"name": "links", "cmd": "make links"}]
        gone = REMOVED_SETTINGS
        data = {
            "worktrees": True,
            "checks": {"task": links},
            "gates": [CHECK],
            "docs_links_cmd": "make links",
            "gates_merge": [],
            "artifacts": {"a": "private"},
            "entry_probe": True,
            "audit_file": "AUDIT.md",
            "prereview": True,
        }
        lines = left_out(data, new_form(data))
        self.assertEqual(
            [line.partition(", because ")[::2] for line in lines],
            [
                ("left out: `gates`", "`checks.task` is set too and is the one in use"),
                *((f"left out: `{name}`", f"it is ignored: {gone[name]}") for name in ("artifacts", "entry_probe", "audit_file", "prereview")),
                ("left out: `worktrees`", "it is on in every file of the new form"),
                ("left out: `docs_links_cmd`", "the check named `links` runs the same command"),
                ("left out: `gates_merge`", "an empty list is the same as no setting"),
            ],
        )

    def test_a_moved_setting_is_not_left_out(self):
        data = {"worktrees": True, "gates": [CHECK], "tool_settings": {"ci_path": "/bin", "prices": []}}
        self.assertEqual(left_out(data, new_form(data)), ["left out: `worktrees`, because it is on in every file of the new form"])


class AdvisoryTest(unittest.TestCase):
    def test_a_value_the_new_form_cannot_say_is_not_called_moved(self):
        later = "which cannot say this yet; keep it until then"
        self.assertEqual(
            advisories({"format": "fix {files}", "dev_format_cmd": "fmt", "allow": ["Bash(*)"], "tool_settings": {"script_timeout_s": 60}}),
            [
                f"`dev_format_cmd` will be `format`, {later}",
                f"`allow` will be `tools`, {later}",
                f"`tool_settings.script_timeout_s` will be `limits.command_s`, {later}",
            ],
        )

    def test_each_kind_of_old_name_has_its_line(self):
        data = {"gates": [CHECK], "phase_size": 20, "examiner_model": "x", "repo": "a", "artifacts": {}, "tool_settings": {"ci_path": "/bin", "prices": []}}
        self.assertEqual(
            advisories(data),
            [
                "`gates` is now `checks.task`",
                "`phase_size` is ignored: the pipeline sets this itself; delete it",
                "`examiner_model` moves to the provider definition; keep it until then",
                f"`repo` is ignored: {REMOVED_SETTINGS['repo']}; delete it",
                f"`artifacts` is ignored: {REMOVED_SETTINGS['artifacts']}; delete it",
                "`tool_settings.ci_path` is now `ci.path`",
                "`tool_settings.prices` moves to the provider definition; keep it until then",
            ],
        )

    def test_a_typo_gets_the_nearest_name(self):
        self.assertEqual(advisories({"chekxs": {}, "zzzzqq": 1}), ["`chekxs` is not a setting; the nearest name is `checks`", "`zzzzqq` is not a setting"])

    def test_the_new_form_gets_no_line(self):
        self.assertEqual(advisories({**{k: v for k, (v, _) in EXAMPLES.items()}, "release": None, "guidelines": {}}), [])

    def test_every_setting_of_the_code_is_in_one_table(self):
        moved = [old for row in ROWS for old in row.old]
        names = {*PROJECT_DEFAULTS, *(f"tool_settings.{row[1]}" for row in _SETTINGS.values())} - {"tool_settings", *SHARED_KEYS}
        self.assertEqual(sorted(names - {*moved, *OLD_SETTINGS, *REMOVED_SETTINGS}), [])
        self.assertEqual(sorted({*moved, *OLD_SETTINGS} & {*REMOVED_SETTINGS}), [])
        self.assertEqual(sorted({*moved} & {*OLD_SETTINGS}), [])
        self.assertEqual(sorted({*NEW_KEYS} & {*moved, *OLD_SETTINGS, *REMOVED_SETTINGS}), [])


if __name__ == "__main__":
    unittest.main()
