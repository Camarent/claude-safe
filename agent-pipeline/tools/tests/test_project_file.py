"""pipeline.json: each key sets its internal setting, any other name and a wrong value is an error that names it, and the sources of one PC may hold setting names."""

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
from pipeline.configuration import ENV_AGENT_SESSION, ENV_OVERRIDES, PROJECT_DEFAULTS, project, tool_setting
from pipeline.configuration.errors import ConfigError
from pipeline.configuration.literals import _SETTINGS
from pipeline.configuration.project_file import FILE_KEYS, ROWS, SHARED_KEYS, of_file, parse
from pipeline.configuration.removed import PLAIN_SETTINGS, REMOVED_SETTINGS, REMOVED_TOOL_KEYS, REPLACED_SETTINGS, TOOL_KEYS

PROJECT_MODULE: Any = sys.modules["pipeline.configuration.project"]  # the package attribute of that name is the function
OLD_FILES = sorted(Path(TOOLS, "tests", "fixtures", "project_files").glob("*.json"))  # copies of real files of the old form, names and secrets replaced
OWN_FILE = [path for path in (Path(TOOLS).parent.parent / "pipeline.json",) if path.is_file()]  # this repo's own; an installed copy of the tools has none
CHECK = {"name": "unit", "cmd": "make unit"}
COMMAND_LIMITS = ("SCRIPT_TIMEOUT_S", "ACCEPTANCE_TIMEOUT_S", "LONG_CMD_TIMEOUT_S", "PR_GATE_TIMEOUT_S")

# one value per key of the file -> the internal settings it gives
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
    "instruction_files": (["prompts/"], {"audit_instruction_files": ["prompts/"]}),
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


def refusal(data) -> list[str]:
    """-> the error lines of_file gives for DATA; [] when it takes it."""
    try:
        of_file(data)
    except ConfigError as e:
        return str(e).splitlines()
    return []


class TranslationTest(unittest.TestCase):
    def test_every_key_sets_its_internal_settings(self):
        self.assertEqual(sorted([*EXAMPLES, *SHARED_KEYS]), sorted(FILE_KEYS))
        self.assertEqual(len(FILE_KEYS), 19)
        for key, (value, internal) in EXAMPLES.items():
            with self.subTest(key):
                self.assertEqual(of_file({key: value}).settings, internal)

    def test_a_format_command_without_files_is_the_one_the_agent_runs(self):
        self.assertEqual(of_file({"format": "make fmt"}).settings, {"dev_format_cmd": "make fmt"})

    def test_the_check_named_links_is_the_links_command(self):
        links = {"name": "links", "cmd": "make links"}
        self.assertEqual(of_file({"checks": {"task": [CHECK], "final": [links]}}).settings["docs_links_cmd"], "make links")
        self.assertNotIn("docs_links_cmd", of_file({"checks": {"task": [CHECK]}}).settings)

    def test_the_input_is_not_changed(self):
        data = {"ci": {"path": "/bin"}, "checks": {"task": [CHECK]}}
        before = copy.deepcopy(data)
        of_file(data).settings["gates"][0]["name"] = "other"
        self.assertEqual(data, before)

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
            ({"checks": {"task": [{**CHECK, "timeout": 5}]}}, "`checks.task` must be a list of {name, cmd, parallel, contains} objects: no other field"),
            ({"checks": {"merge": [{**CHECK, "contains": "unit"}]}}, "`checks.merge` must be a list"),
            ({"checks": {"final": [{**CHECK, "contains": [""]}]}}, "`checks.final` must be a list"),
            ({"checks": {"merge": [{"name": "a", "cmd": ["make"]}]}}, "`checks.merge` must be a list"),
            ({"test_files": {"*.py": ""}}, "`test_files` must be a map"),
        )
        for data, words in cases:
            with self.subTest(words):
                self.assertIn(words, "\n".join(refusal(data)))

    def test_a_key_given_twice_or_a_number_json_does_not_have_is_refused(self):
        for text, words in (
            ('{"checks": {"task": []}, "checks": {"final": []}}', "`checks` stands twice"),
            ('{"ci": {"only": ["a"], "only": ["b"]}}', "`only` stands twice"),
            ('{"limits": {"command_s": NaN}}', "NaN is no JSON number"),
            ('{"limits": {"command_s": Infinity}}', "Infinity is no JSON number"),
        ):
            with self.subTest(text), self.assertRaisesRegex(ConfigError, words):
                parse(text)


class OtherNamesTest(unittest.TestCase):
    def test_each_kind_of_name_has_its_line(self):
        for name, value, line in (
            ("gates", [CHECK], "`gates` is now `checks.task`"),
            ("final_gates", "ci", "`final_gates` is now `ci.covers_final`: true for `ci`, false for `local`"),
            ("webtest_tools_available", False, "`webtest_tools_available` is now `ui.own_browser_tests`, with the opposite value"),
            ("docs_links_cmd", "make links", "`docs_links_cmd` is gone: name the command `links` in `checks`; it then also runs as a check"),
            ("bash_allow", ["zig *"], "`bash_allow` is gone: name the project's own commands in `tools`"),
            ("worktrees", True, "`worktrees` is set by the pipeline itself; delete it"),
            ("github_hosts", ["git.example.org"], "`github_hosts` is set by the pipeline itself; delete it"),
            ("tool_settings", {"ci_path": "/bin"}, "`tool_settings.ci_path` is now `ci.path`"),
            ("tool_settings", {"prices": []}, "`tool_settings.prices` is set by the pipeline itself; delete it"),
            ("tool_settings", {}, "`tool_settings` is set by the pipeline itself; delete it"),
            ("Checks", {}, "`Checks` is not a key of this file: did you mean `checks`?"),
            ("test-files", {}, "`test-files` is not a key of this file: did you mean `test_files`?"),
            ("zzzzqq", None, "`zzzzqq` is not a key of this file; delete it"),
            ("CHECKS", {}, "`CHECKS` is not a key of this file: did you mean `checks`?"),
            ("tool_settings", {"zz": 1}, "`tool_settings.zz` is not a key of this file; delete it"),
            ("commit_trailer", "", "`commit_trailer` is gone; delete it"),
            ("secret_scan_config", "x", "`secret_scan_config` is gone: the scan reads `.gitleaks.toml` of the repo; delete it"),
        ):
            with self.subTest(name, value=value):
                self.assertEqual(refusal({"checks": {"task": [CHECK]}, name: value}), [f"pipeline.json: {line}"])

    def test_every_setting_of_the_code_is_refused_by_its_name(self):
        """No setting of the code can be set under its own name, so none has two ways to set it."""
        names = {*PROJECT_DEFAULTS, *PLAIN_SETTINGS, *REPLACED_SETTINGS, *(name for row in ROWS for name in row.sets if "." not in name)} - {*SHARED_KEYS}
        for name in sorted(names):
            with self.subTest(name):
                (line,) = refusal({name: None})
                self.assertTrue(line.startswith(f"pipeline.json: `{name}` is "), line)
                self.assertNotIn("is not a key", line)
        self.assertEqual(sorted(TOOL_KEYS), sorted(row[1] for row in _SETTINGS.values()))
        self.assertEqual(REMOVED_TOOL_KEYS & {*TOOL_KEYS}, set())
        for _default, key, _parser in _SETTINGS.values():
            with self.subTest(key):
                self.assertTrue(refusal({"tool_settings": {key: 1}})[0].startswith(f"pipeline.json: `tool_settings.{key}` is "))

    def test_a_replacement_names_only_keys_of_the_file(self):
        keys = {*FILE_KEYS, *(row.key for row in ROWS)}
        for name, text in REPLACED_SETTINGS.items():
            named = {word for word in text.split("`")[1::2] if word not in ("links", "Heavy: yes", "docs/public-words-baseline.txt", ".gitleaks.toml")}
            with self.subTest(name):
                self.assertLessEqual(named, keys)
        self.assertEqual(sorted({*REPLACED_SETTINGS, *REMOVED_SETTINGS} & {*PLAIN_SETTINGS, *FILE_KEYS}), [])

    def test_a_file_of_the_old_form_gets_one_line_per_name(self):
        self.assertEqual(len(OLD_FILES), 5)
        for path in OLD_FILES:
            with self.subTest(path.name):
                data = json.loads(path.read_text(encoding="utf-8"))
                below = data.get("tool_settings") or {}
                names = [name for name in data if name not in FILE_KEYS and not (name == "tool_settings" and below)]
                self.assertEqual([line.split("`")[1] for line in refusal(data)], [*names, *(f"tool_settings.{key}" for key in below)])

    def test_this_repos_own_file_loads(self):
        for path in OWN_FILE:
            self.assertEqual(refusal(json.loads(path.read_text(encoding="utf-8"))), [])


class LoaderTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        told: Any = mock.patch.object(PROJECT_MODULE, "_TOLD_GONE", set())
        told.start()
        self.addCleanup(told.stop)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in (ENV_AGENT_SESSION, ENV_OVERRIDES):
            os.environ.pop(name, None)

    def write(self, data, name="pipeline.json"):
        Path(self.root, name).write_text(json.dumps(data), encoding="utf-8")

    def load(self, root=None):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            return project(root or self.root), err.getvalue()

    def test_parallel_tasks_have_checkouts_of_their_own(self):
        self.assertIs(self.load()[0]["worktrees"], False)  # a folder that is no git repo can have none
        Path(self.root, ".git").mkdir()
        self.assertIs(self.load()[0]["worktrees"], True)
        self.write({"worktrees": False}, "pipeline.local.json")
        self.assertIs(self.load()[0]["worktrees"], False)

    def test_an_old_name_stops_the_load_with_all_lines(self):
        self.write({"gates": [CHECK], "checks": {"task": [CHECK]}, "max_tasks": 3})
        with self.assertRaises(ConfigError) as caught:
            project(self.root)
        self.assertEqual(
            str(caught.exception).splitlines(),
            ["pipeline.json: `gates` is now `checks.task`", "pipeline.json: `max_tasks` is set by the pipeline itself; delete it"],
        )

    def test_a_file_that_is_no_object_is_an_error(self):
        self.write([])
        with self.assertRaisesRegex(ConfigError, "must be a JSON object"):
            project(self.root)

    def test_the_local_file_and_the_override_may_use_keys_and_setting_names(self):
        self.write({"checks": {"task": [CHECK]}, "setup": ["one"]})
        self.write({"setup": ["two"], "env": {"A": "local"}, "max_tasks": 4}, "pipeline.local.json")
        os.environ[ENV_OVERRIDES] = '{"test_env": {"A": "run"}, "phase_size": 5}'
        cfg, err = self.load()
        self.assertEqual((cfg["worktree_setup"], cfg["test_env"], cfg["gates"], cfg["max_tasks"], cfg["phase_size"]), (["two"], {"A": "run"}, [CHECK], 4, 5))
        self.assertEqual(err, "")

    def test_an_unknown_name_there_is_an_error_with_the_nearest_name(self):
        self.write({})
        for data, words in (
            ({"max_taks": 3, "gate_heavy": True}, "`max_taks` is no setting: did you mean `max_tasks`?"),
            ({"MAX_TASKS": 3}, "`MAX_TASKS` is no setting: did you mean `max_tasks`?"),
            ({"zzzzqq": 3}, "`zzzzqq` is no setting; delete it"),
            ({"tool_settings": {"script_timeout": 3}}, "`tool_settings.script_timeout` is no setting: did you mean `tool_settings.script_timeout_s`?"),
        ):
            for source in ("pipeline.local.json", ENV_OVERRIDES):
                with self.subTest(words, source=source), mock.patch.dict(os.environ):
                    self.write(data if source != ENV_OVERRIDES else {}, "pipeline.local.json")
                    if source == ENV_OVERRIDES:
                        os.environ[ENV_OVERRIDES] = json.dumps(data)
                    with self.assertRaises(ConfigError) as caught:
                        project(self.root)
                    self.assertEqual(str(caught.exception), f"{source}: {words}")

    def test_the_error_names_every_unknown_name(self):
        self.write({"zzzzqq": 3, "qqqqzz": 4}, "pipeline.local.json")
        with self.assertRaises(ConfigError) as caught:
            project(self.root)
        self.assertEqual(
            str(caught.exception).splitlines(),
            ["pipeline.local.json: `zzzzqq` is no setting; delete it", "pipeline.local.json: `qqqqzz` is no setting; delete it"],
        )

    def test_a_name_there_that_is_gone_is_left_out_and_told_once(self):
        self.write({"gate_heavy": True, "examiner_model": "m", "tool_settings": {"prices": [], "session_timeout_s": 7}}, "pipeline.local.json")
        job = Path(self.root, "job")
        job.mkdir()
        (job / "pipeline.local.json").write_text('{"gate_heavy": 1}', encoding="utf-8")
        cfg, err = self.load()
        self.assertEqual(err, "pipeline.local.json: ignored, no longer a setting: `gate_heavy`, `examiner_model`, `tool_settings.prices`\n")
        self.assertEqual({"gate_heavy", "examiner_model"} & {*cfg}, set())
        self.assertEqual(cfg["tool_settings"], {"session_timeout_s": 7})
        self.assertEqual(self.load(str(job))[1], "")

    def test_an_agent_session_gets_no_line(self):
        self.write({"gate_heavy": 1}, "pipeline.local.json")
        os.environ[ENV_AGENT_SESSION] = "1"
        cfg, err = self.load()
        self.assertEqual(("gate_heavy" in cfg, err), (False, ""))

    def test_the_command_limit_reaches_each_limit(self):
        self.write({"limits": {"command_s": 3600}})
        cfg, _ = self.load()
        self.assertEqual({tool_setting(name, cfg=cfg) for name in COMMAND_LIMITS} | {cfg["worktree_setup_timeout"]}, {3600})

    def test_a_source_changes_only_the_tool_settings_it_names(self):
        self.write({"limits": {"command_s": 5}})
        self.write({"ci": {"path": "/p"}}, "pipeline.local.json")
        os.environ[ENV_OVERRIDES] = '{"tool_settings": {"session_timeout_s": 7}}'
        cfg, _ = self.load()
        self.assertEqual({tool_setting(name, cfg=cfg) for name in COMMAND_LIMITS}, {5})
        self.assertEqual((tool_setting("CI_PATH", cfg=cfg), tool_setting("SESSION_TIMEOUT_S", cfg=cfg)), ("/p", 7))
        self.assertEqual(PROJECT_DEFAULTS["tool_settings"], {})

    def test_an_error_names_the_source_it_comes_from(self):
        cases = (
            ('{"env": []}', "pipeline.local.json: `env` must be"),
            ('{"gates": [{"name": "a"}]}', "pipeline.local.json: `gates` entry"),
            ('{"checks": {"task": [{"name": "a"}]}}', "pipeline.local.json: `checks.task` entry"),
            ('{"env": {}, "env": {}}', "pipeline.local.json: `env` stands twice"),
        )
        self.write({"checks": {"task": [CHECK]}})
        for text, words in cases:
            Path(self.root, "pipeline.local.json").write_text(text, encoding="utf-8")
            with self.subTest(words), self.assertRaises(ConfigError) as caught:
                project(self.root)
            self.assertTrue(str(caught.exception).startswith(words), caught.exception)
        Path(self.root, "pipeline.local.json").unlink()
        os.environ[ENV_OVERRIDES] = '{"env": []}'
        with self.assertRaisesRegex(ConfigError, "^PIPELINE_OVERRIDES: `env`"):
            project(self.root)

    def test_an_error_names_the_key_of_the_file(self):
        self.write({"checks": {"task": [{"name": "a"}]}})
        with self.assertRaisesRegex(ConfigError, "`checks.task` entry `a` has an empty `cmd`"):
            project(self.root)


if __name__ == "__main__":
    unittest.main()
