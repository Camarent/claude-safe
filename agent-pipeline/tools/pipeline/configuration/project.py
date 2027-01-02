"""Per-project settings: project() loads <workspace>/pipeline.json over PROJECT_DEFAULTS; gates, quality tools, repo folders, test env."""

import copy
import os
import re
import sys

from .audit import AUDIT_DOCUMENTS_KEY, INSTRUCTION_FILES_KEY, SMALL_AUDIT_LINES_KEY, SMALL_BATCH_KEY
from .defaults import PROJECT_DEFAULTS, WEB_CHECK_SKIP_KEY
from .env import ENV_AGENT_SESSION, ENV_LEAD_LOG, ENV_OVERRIDES, LOCAL_CONFIG_FILE, QUALITY_TOOLS
from .errors import ConfigError
from .flags import PROJECT_FILE
from .gate_runs import env_value
from .gitbranch import GIT_DETECTED_CACHE, GIT_DIRS_CACHE, detected_release_branch, in_git
from .layout import PUBLISH_KEY, WT_DIR
from .limits_run import CHECKS_REQUIRED_KEY
from .pipeline_repo import pipeline_repo_settings
from .planning_affected import AFFECTED_TEST_CMD_KEY, CHANGED_TESTS_MAX_KEY
from .project_file import Layer, in_file, in_file_words, lay_over, of_file, of_override, parse
from .publish import publish_entries
from .setting_parsers import count_setting
from .turn_limits import TURN_KEYS


def test_env(cfg, workspace) -> dict[str, str]:
    """-> cfg `test_env` with its paths made absolute against the repo folder (env_value)."""
    repo = os.path.abspath(repo_dir(workspace, cfg))
    return {k: env_value(v, repo) for k, v in (cfg.get("test_env") or {}).items()}


GATE_PARALLEL_KEY = "parallel"
GATE_CONTAINS_KEY = "contains"  # the names of the gates whose whole work a gate does too
GATES_KEY = "gates"
MERGE_GATES_KEY = "gates_merge"  # gates that run only at the merge gate, the red-base preflight and the final test, never in a task's job worktree
FINAL_GATES_KEY = "gates_final"  # gates that run only in the final test (agent-pipeline/tools/audit/final_check.py): once per stage, never in a task, at a wave merge or in the preflight
FINAL_GATES_WHERE_KEY = "final_gates"  # the PROJECT_DEFAULTS key: who judges the final gates, one of FINAL_GATES_WHERE
FINAL_GATES_CI = "ci"
FINAL_GATES_WHERE = ("local", FINAL_GATES_CI)
FINDINGS_FIX_ROUNDS_KEY = "findings_fix_rounds"  # most fix rounds one pr-ready FAIL on new PR alerts may start before the task is BLOCKED (PROJECT_DEFAULTS)


def _gate_entry(g, key, seen) -> dict:
    """-> the validated {"name", "cmd", [parallel], [contains]} of one `key` entry G; ConfigError when the name is missing or repeated (SEEN), the cmd is empty, the group is not a string or `contains` is no list of names."""
    name = str(g.get("name") or "").strip() if isinstance(g, dict) else ""
    cmd = str(g.get("cmd") or "").strip() if isinstance(g, dict) else ""
    if not name:
        raise ConfigError(f"pipeline.json: every `{key}` entry needs a non-empty `name`")
    if name in seen:
        raise ConfigError(f"pipeline.json: duplicate gate name `{name}` in `{key}`")
    if not cmd:
        raise ConfigError(f"pipeline.json: `{key}` entry `{name}` has an empty `cmd`")
    group = g.get(GATE_PARALLEL_KEY)
    if group is not None and not isinstance(group, str):
        raise ConfigError(f"pipeline.json: `{key}` entry `{name}`: `{GATE_PARALLEL_KEY}` must be a string")
    contains = g.get(GATE_CONTAINS_KEY, [])
    if not _list_of_strings(contains):
        raise ConfigError(f"pipeline.json: `{key}` entry `{name}`: `{GATE_CONTAINS_KEY}` must be a list of check names")
    seen.add(name)
    extra = {GATE_PARALLEL_KEY: (group or "").strip(), GATE_CONTAINS_KEY: [c.strip() for c in contains]}
    return {"name": name, "cmd": cmd, **{k: v for k, v in extra.items() if v}}


def gates_of(cfg, key=GATES_KEY) -> list[dict]:
    """-> [{"name", "cmd"}] from cfg `gates` (validated: a list, unique names, non-empty cmds); [] when absent. A gate's optional string GATE_PARALLEL_KEY (group name) is kept; gates of one group run concurrently, so a group must never share a build dir."""
    raw = cfg.get(key)
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConfigError(f"pipeline.json: `{key}` must be a list of {{name, cmd}} objects")
    seen: set = set()
    return [_gate_entry(g, key, seen) for g in raw]


def merge_gates_of(cfg) -> list[dict]:
    """-> the `gates_merge` entries (same shape as `gates`): they run at the merge gate and the final test only."""
    return gates_of(cfg, MERGE_GATES_KEY)


def final_gates_of(cfg) -> list[dict]:
    """-> the `gates_final` entries (same shape as `gates`): they run in the final test only."""
    return gates_of(cfg, FINAL_GATES_KEY)


def final_gates_on_ci(cfg) -> bool:
    """True when the project leaves its final gates to CI; never where no CI runs (`ci_available` false)."""
    return cfg.get(FINAL_GATES_WHERE_KEY) == FINAL_GATES_CI and bool(cfg.get("ci_available", True))


def _list_of_strings(value) -> bool:
    """True when VALUE is a list whose items are all strings."""
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def all_gates_of(cfg) -> list[dict]:
    """-> `gates`, then `gates_merge`, then `gates_final`: every gate the project has, wherever it runs."""
    return [*gates_of(cfg), *merge_gates_of(cfg), *final_gates_of(cfg)]


def driver_gates_on(cfg) -> bool:
    """True when the driver runs the project's gates once per task: the project defines some and jobs have worktrees (never the main checkout)."""
    return bool(cfg.get("worktrees") and gates_of(cfg))


def lead_logs() -> list[str]:
    """-> lead transcript paths for the feature retro: env ENV_LEAD_LOG (os.pathsep list), else []. The pipeline cannot discover the lead session itself."""
    return [p for p in os.environ.get(ENV_LEAD_LOG, "").split(os.pathsep) if p]


_PROJECT_CACHE: dict[
    tuple[str, tuple[int, int] | None, tuple[int, int] | None, str], dict
] = {}  # (abs workspace, pipeline.json sig, pipeline.local.json sig, env ENV_OVERRIDES text) -> project() result; sig = (mtime_ns, size) or None; see clear_cache()


def clear_cache() -> None:
    """Forget every memoized project() result and the git lookups. Call after changing a repo's branches or HEAD, or a workspace's git config, in the same process (tests do)."""
    _PROJECT_CACHE.clear()
    GIT_DIRS_CACHE.clear()
    GIT_DETECTED_CACHE.clear()


def _file_sig(path):
    """-> (mtime_ns, size) of PATH, None when it is absent."""
    try:
        st = os.stat(path)
    except FileNotFoundError:
        return None
    return (st.st_mtime_ns, st.st_size)


def project(workspace) -> dict:
    """-> PROJECT_DEFAULTS overlaid, in this order, with <workspace>/pipeline.json (its keys: project_file.py), then <workspace>/pipeline.local.json (git-ignored settings of one PC), then the JSON object in env ENV_OVERRIDES (a missing file or variable means nothing to overlay, a broken one raises ConfigError naming its source).
    A name in pipeline.json that is no key of it, an unknown name and an invalid value in any source raise ConfigError. The other two sources hold setting names; one that is gone is left out and named in one stderr line.
    Memoized per process on the workspace, the pipeline.json and pipeline.local.json mtime/size, and the env text: a change to any of them shows at once. The release branch detected from git is memoized on the git state signature (detected_release_branch), so repo HEAD/branch changes show at once. Returns a fresh copy."""
    key = (
        os.path.abspath(workspace),
        _file_sig(os.path.join(workspace, "pipeline.json")),
        _file_sig(os.path.join(workspace, LOCAL_CONFIG_FILE)),
        os.environ.get(ENV_OVERRIDES, ""),
    )
    if key not in _PROJECT_CACHE:
        _PROJECT_CACHE[key] = _load_project(workspace, key[3])
    cfg = copy.deepcopy(_PROJECT_CACHE[key])
    if not cfg.get("branch_release"):  # git-derived: re-checked against the git state on every call, the repo HEAD or branches may change in-process
        cfg["branch_release"] = detected_release_branch(repo_dir(workspace, cfg), cfg)
        cfg["_release_detected"] = True
    if cfg["worktrees"] is None:  # no source says it: on in a git repo; a folder without one can have no checkout of a task
        cfg["worktrees"] = in_git(repo_dir(workspace, cfg))
    return cfg


def _object_of(data, source) -> dict:
    """-> DATA when it is a JSON object; ConfigError naming SOURCE otherwise."""
    if not isinstance(data, dict):
        raise ConfigError(f"{source}: must be a JSON object")
    return data


def _local_overrides(workspace) -> dict:
    """-> the JSON object of <workspace>/pipeline.local.json; {} when the file is absent, ConfigError naming it when it is broken."""
    path = os.path.join(workspace, LOCAL_CONFIG_FILE)
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except FileNotFoundError:
        return {}
    try:
        data = parse(text)
    except ConfigError as e:
        raise ConfigError(in_file(str(e), LOCAL_CONFIG_FILE)) from e
    except ValueError as e:
        raise ConfigError(f"{path}: not valid JSON ({e})") from e
    return _object_of(data, path)


def _env_overrides(text) -> dict:
    """-> the JSON object of env ENV_OVERRIDES (TEXT); {} when unset or blank, ConfigError naming the variable when it is broken."""
    if not text.strip():
        return {}
    try:
        data = parse(text)
    except ConfigError as e:
        raise ConfigError(in_file(str(e), ENV_OVERRIDES)) from e
    except ValueError as e:
        raise ConfigError(f"{ENV_OVERRIDES}: not valid JSON ({e})") from e
    return _object_of(data, ENV_OVERRIDES)


def _is_count(value) -> bool:
    """-> True for a whole number from 0 up (a JSON true is none)."""
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _check_test_commands(cfg) -> None:
    """ConfigError unless the test command settings hold: the command unset, a string or a map of file pattern to command; the limit a count."""
    value = cfg.get(AFFECTED_TEST_CMD_KEY)
    if value and not isinstance(value, str) and not (isinstance(value, dict) and all(isinstance(c, str) and c.strip() for c in value.values())):
        raise ConfigError(f"pipeline.json: `{AFFECTED_TEST_CMD_KEY}` must be a command string or a map of file pattern to command string")
    if not _is_count(cfg[CHANGED_TESTS_MAX_KEY]):
        raise ConfigError(f"pipeline.json: `{CHANGED_TESTS_MAX_KEY}` must be a whole number from 0 up, got {cfg[CHANGED_TESTS_MAX_KEY]!r}")


_TOLD_GONE: set[str] = set()  # the names that are gone and were told in this process: a job worktree has the same file again


def _override_layer(given: dict, source: str) -> Layer:
    """-> the settings of GIVEN, laid over the project file by SOURCE. A name that is gone gets one stderr line per process, none in an agent
    session: the file is the owner's. ConfigError for a name the pipeline never had."""
    layer, gone = of_override(given)
    new = [name for name in gone if name not in _TOLD_GONE]
    _TOLD_GONE.update(new)
    if new and not os.environ.get(ENV_AGENT_SESSION):
        sys.stderr.write(f"{source}: ignored, no longer a setting: {', '.join(f'`{name}`' for name in new)}\n")
    return layer


def _load_project(workspace, env_text=""):
    """-> the checked settings of project(), without the release branch that git shows."""
    path = os.path.join(workspace, "pipeline.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = parse(f.read())
    except FileNotFoundError:
        data = {}
    except ConfigError:
        raise
    except ValueError as e:
        raise ConfigError(f"{path}: not valid JSON ({e})") from e
    sources = (
        (PROJECT_FILE, _object_of(data, path)),
        (LOCAL_CONFIG_FILE, _local_overrides(workspace)),
        (ENV_OVERRIDES, _env_overrides(env_text)),
    )
    cfg = {**PROJECT_DEFAULTS, **pipeline_repo_settings(workspace)}
    stated: dict[str, str] = {}
    set_in: dict[str, str] = {}  # setting name -> the source that set it last
    for source, given in sources:
        try:
            layer = of_file(given) if source == PROJECT_FILE else _override_layer(given, source)
        except ConfigError as e:
            raise ConfigError(in_file(str(e), source)) from e
        lay_over(cfg, layer.settings)
        stated = {**{old: new for old, new in stated.items() if old not in layer.settings}, **layer.stated}
        set_in.update(dict.fromkeys(layer.settings, source))
    try:
        return _checked(cfg)
    except ConfigError as e:
        named = re.search(r"`(\w+)", str(e))
        raise ConfigError(in_file(in_file_words(str(e), stated), set_in.get(named[1], PROJECT_FILE) if named else PROJECT_FILE)) from e


def _checked(cfg) -> dict:
    """-> CFG (the merged sources), each list and number checked; ConfigError names the setting that is wrong."""
    if "gates" in cfg:
        cfg["gates"] = gates_of(cfg)
    _check_gate_lists(cfg)
    _check_checks_required(cfg)
    _check_web_check_skip(cfg)
    _check_audit_size(cfg)
    _check_turn_caps(cfg)
    _check_test_commands(cfg)
    cfg[PUBLISH_KEY] = publish_entries(cfg)
    return cfg


def nearest_project(path) -> str | None:
    """-> the nearest folder from PATH upward that holds pipeline.json; None when there is none."""
    d = os.path.abspath(path)
    while not os.path.isfile(os.path.join(d, "pipeline.json")):
        if os.path.dirname(d) == d:
            return None
        d = os.path.dirname(d)
    return d


def workspace_of(path) -> str | None:
    """-> the workspace whose settings hold in PATH: the owner of the job worktree PATH is in, else the nearest project; None when there is none."""
    head, sep, _ = os.path.abspath(path).partition(f"{os.sep}{WT_DIR}{os.sep}")
    return (nearest_project(head) if sep else None) or nearest_project(path)


def _check_turn_caps(cfg) -> None:
    """Make each turn cap setting (TURN_KEYS) a count; ConfigError names the key of one that is no count of 0 or more."""
    for key in TURN_KEYS:
        try:
            cfg[key] = count_setting(cfg[key], 0)
        except ValueError as e:
            raise ConfigError(f"pipeline.json: `{key}` must be a whole number of 0 or more ({e})") from e


def _check_audit_size(cfg) -> None:
    """ConfigError unless both limits of a small stage are counts and the two lists that say what a document is are lists of strings."""
    for key in (SMALL_BATCH_KEY, SMALL_AUDIT_LINES_KEY):
        if not _is_count(cfg[key]):
            raise ConfigError(f"pipeline.json: `{key}` must be a whole number from 0 up, got {cfg[key]!r}")
    for key in (AUDIT_DOCUMENTS_KEY, INSTRUCTION_FILES_KEY):
        if not _list_of_strings(cfg[key]):
            raise ConfigError(f"pipeline.json: `{key}` must be a list of strings")
    for entry in cfg[INSTRUCTION_FILES_KEY]:
        parts = entry.removeprefix("./").rstrip("/").split("/")
        if not all(parts) or {".", ".."} & {*parts}:
            raise ConfigError(f"pipeline.json: `instruction_files` has {entry!r}: name a path from the root of the repo, without `.` and `..` parts")


def _check_web_check_skip(cfg):
    """Refuse a `web_check_skip_paths` (WEB_CHECK_SKIP_KEY) that is not a list of strings; the message names the key."""
    if not _list_of_strings(cfg.get(WEB_CHECK_SKIP_KEY)):
        raise ConfigError(f"pipeline.json: `{WEB_CHECK_SKIP_KEY}` must be a list of strings")


def _check_checks_required(cfg):
    """Refuse a `checks_required` (CHECKS_REQUIRED_KEY) that is not a list of names, or that shares a name with `checks_optional`."""
    names = cfg[CHECKS_REQUIRED_KEY]
    if not _list_of_strings(names) or not all(names):
        raise ConfigError(f"pipeline.json: `{CHECKS_REQUIRED_KEY}` must be a list of check names")
    if both := [n for n in names if n in cfg["checks_optional"]]:
        raise ConfigError(f"pipeline.json: {', '.join(both)} in both `{CHECKS_REQUIRED_KEY}` and `checks_optional`")


def _check_gate_lists(cfg):
    """Validate `gates_merge`, `gates_final` and `final_gates`, and refuse a gate name that sits in two of the three lists."""
    if cfg[FINAL_GATES_WHERE_KEY] not in FINAL_GATES_WHERE:
        raise ConfigError(f"pipeline.json: `{FINAL_GATES_WHERE_KEY}` must be one of {', '.join(FINAL_GATES_WHERE)}, got {cfg[FINAL_GATES_WHERE_KEY]!r}")
    keys = (GATES_KEY, MERGE_GATES_KEY, FINAL_GATES_KEY)
    for key in keys[1:]:
        if key in cfg:
            cfg[key] = gates_of(cfg, key)
    for i, a in enumerate(keys):
        for b in keys[i + 1 :]:
            twice = {g["name"] for g in gates_of(cfg, a)} & {g["name"] for g in gates_of(cfg, b)}
            if twice:
                raise ConfigError(f"pipeline.json: gate name(s) {', '.join(sorted(twice))} in both `{a}` and `{b}`: names must be unique")
    gate_parts(all_gates_of(cfg))


def gate_parts(gates) -> dict[str, set[str]]:
    """-> {gate name: the names of all gates it contains, also through another one} for GATES (every gate of the project). ConfigError for a name that is
    no gate, and for a gate that contains itself: then neither of the two would run."""
    direct = {g["name"]: g.get(GATE_CONTAINS_KEY, []) for g in gates}
    if unknown := sorted({n for names in direct.values() for n in names} - set(direct)):
        raise ConfigError(f"pipeline.json: `{GATE_CONTAINS_KEY}` names {', '.join(unknown)}, which is no check in `checks`")
    parts: dict[str, set[str]] = {}
    for name, left in direct.items():
        found, todo = set(), list(left)
        while todo:
            if (part := todo.pop()) not in found:
                found.add(part)
                todo += direct[part]
        if name in found:
            raise ConfigError(f"pipeline.json: the check `{name}` contains itself, by its `{GATE_CONTAINS_KEY}` or that of a check in it")
        parts[name] = found
    return parts


def quality_tools(cfg) -> dict[str, tuple[str, ...]]:
    """-> {extension: tuple of tool names}: QUALITY_TOOLS, or the project's `quality_tools` (it replaces the defaults)."""
    table = cfg.get("quality_tools")
    if table is None:
        return dict(QUALITY_TOOLS)
    if not isinstance(table, dict) or not all(isinstance(v, list) and all(isinstance(t, str) for t in v) for v in table.values()):
        raise ConfigError('the setting `quality_tools` must map an extension to a list of tool names, e.g. {".py": ["ruff"]}')
    return {k: tuple(v) for k, v in table.items()}


def repo_dir(workspace, cfg) -> str:
    """-> the project's repo folder: <workspace>/<cfg repo>, or WORKSPACE when `repo` is unset."""
    return os.path.join(workspace, cfg["repo"]) if cfg.get("repo") else workspace


def repo_path(workspace) -> str:
    """-> the repo folder of the project in WORKSPACE (validated by project())."""
    return repo_dir(workspace, project(workspace))
