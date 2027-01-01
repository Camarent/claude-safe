"""Per-project settings: project() loads <workspace>/pipeline.json over PROJECT_DEFAULTS; gates, quality tools, repo folders, test env."""

import copy
import os
import re
import sys
from pathlib import PurePosixPath

from .defaults import PROJECT_DEFAULTS, REGENERATE_KEY, WEB_CHECK_SKIP_KEY
from .env import ENV_LEAD_LOG, ENV_OVERRIDES, LOCAL_CONFIG_FILE, QUALITY_TOOLS
from .errors import ConfigError
from .flags import PROJECT_FILE
from .gitbranch import GIT_DETECTED_CACHE, GIT_DIRS_CACHE, detected_release_branch
from .layout import PUBLISH_KEY, WT_DIR
from .limits_run import CHECKS_REQUIRED_KEY
from .planning import OPENAPI_PIN_KEY
from .planning_affected import AFFECTED_EMPTY_EXITS_KEY, AFFECTED_TEST_CMD_KEY, CHANGED_TESTS_MAX_KEY
from .pr_gates import CI_PATH_LEGACY_KEY
from .project_file import Internal, in_file, in_new_words, lay_over, parse, to_internal
from .publish import publish_entries
from .removed import REMOVED_SETTINGS
from .setting_parsers import count_setting
from .turn_limits import TURN_KEYS


def test_env(cfg, workspace) -> dict[str, str]:
    """-> cfg `test_env` with every value made absolute against the repo folder, so a later `cd` in a command cannot change what "." means."""
    repo = repo_dir(workspace, cfg)
    return {k: os.path.normpath(os.path.join(os.path.abspath(repo), str(v))) for k, v in (cfg.get("test_env") or {}).items()}


GATE_PARALLEL_KEY = "parallel"
GATES_KEY = "gates"
MERGE_GATES_KEY = "gates_merge"  # gates that run only at the merge gate, the red-base preflight and the final test, never in a task's job worktree
REGISTRY_FILES_KEY = "registry_files"  # pipeline.json: [{"path", "when"}]: a task whose text matches the regex `when` must list `path` in its Predicted paths (a registry file many tasks append to)
FINAL_GATES_KEY = "gates_final"  # gates that run only in the final test (agent-pipeline/tools/audit/final_check.py): once per stage, never in a task, at a wave merge or in the preflight
FINAL_GATES_WHERE_KEY = "final_gates"  # the PROJECT_DEFAULTS key: who judges the final gates, one of FINAL_GATES_WHERE
FINAL_GATES_CI = "ci"
FINAL_GATES_WHERE = ("local", FINAL_GATES_CI)
GATE_USAGE_KEY = "gate_usage"  # pipeline.json: {script: {"paths": bool, "tiers": [names], "path_flags": [flags]}}: whether a gate script takes file paths, which tier names it takes, and which flags a path may follow (plan_testcmd.check_gate_usage)
FINDINGS_FIX_ROUNDS_KEY = "findings_fix_rounds"  # most fix rounds one pr-ready FAIL on new PR alerts may start before the task is BLOCKED (PROJECT_DEFAULTS)


def _gate_entry(g, key, seen) -> dict:
    """-> the validated {"name", "cmd", [parallel]} of one `key` entry G; ConfigError when the name is missing or repeated (SEEN), the cmd is empty or the group is not a string."""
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
    seen.add(name)
    return {"name": name, "cmd": cmd, **({GATE_PARALLEL_KEY: group.strip()} if group and group.strip() else {})}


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


def gate_usage_of(cfg) -> dict:
    """-> the `gate_usage` map of cfg ({script: {"paths", "tiers", "path_flags"}}); {} when absent. ConfigError when it is not an object or an entry is not one."""
    raw = cfg.get(GATE_USAGE_KEY)
    if raw is None:
        return {}
    if not isinstance(raw, dict) or not all(isinstance(v, dict) for v in raw.values()):
        raise ConfigError(f"pipeline.json: `{GATE_USAGE_KEY}` must map a script name to an object")
    for name, rule in raw.items():
        if "paths" in rule and not isinstance(rule["paths"], bool):
            raise ConfigError(f"pipeline.json: `{GATE_USAGE_KEY}` entry `{name}`: `paths` must be a bool")
        if "tiers" in rule and not _list_of_strings(rule["tiers"]):
            raise ConfigError(f"pipeline.json: `{GATE_USAGE_KEY}` entry `{name}`: `tiers` must be a list of strings")
        if "path_flags" in rule and not _list_of_strings(rule["path_flags"]):
            raise ConfigError(f"pipeline.json: `{GATE_USAGE_KEY}` entry `{name}`: `path_flags` must be a list of strings")
    return raw


def _list_of_strings(value) -> bool:
    """True when VALUE is a list whose items are all strings."""
    return isinstance(value, list) and all(isinstance(item, str) for item in value)


def all_gates_of(cfg) -> list[dict]:
    """-> `gates`, then `gates_merge`, then `gates_final`: every gate the project has, wherever it runs."""
    return [*gates_of(cfg), *merge_gates_of(cfg), *final_gates_of(cfg)]


def driver_gates_on(cfg) -> bool:
    """True when the driver runs the project's gates + each once per task: the project defines some and jobs have worktrees (never the main checkout)."""
    return bool(cfg.get("worktrees") and (gates_of(cfg) or each_of(cfg)))


def each_of(cfg) -> list[dict]:
    """-> cfg `each` entries; each entry is an object with a non-empty string `glob` and `cmd` (ConfigError otherwise); an optional GATE_PARALLEL_KEY must be a string (kept stripped, dropped when blank). Other keys are left as they are."""
    out = []
    for i, e in enumerate(cfg.get("each") or []):
        if not isinstance(e, dict):
            raise ConfigError(f"pipeline.json: each[{i}] must be an object with `glob` and `cmd`")
        for field in ("glob", "cmd"):
            value = e.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ConfigError(f"pipeline.json: each[{i}] needs a non-empty string `{field}`")
        group = e.get(GATE_PARALLEL_KEY)
        if group is not None and not isinstance(group, str):
            raise ConfigError(f"pipeline.json: each[{i}]: `{GATE_PARALLEL_KEY}` must be a string")
        rest = {k: v for k, v in e.items() if k != GATE_PARALLEL_KEY}
        out.append({**rest, **({GATE_PARALLEL_KEY: group.strip()} if group and group.strip() else {})})
    return out


def _unsafe_row_path(path: str) -> str | None:
    """-> why PATH cannot be a regenerate row's path (a plain repo-relative path below the repo root), or None when it can."""
    if not PurePosixPath(path).parts:  # "." and "./" both name the whole repo
        return "is the whole repo"
    if path.startswith(":"):
        return "starts with ':', a git pathspec magic"
    if any(char in path for char in "*?["):
        return "has a glob character ('*', '?' or '['), which git reads as a pattern"
    if PurePosixPath(path).is_absolute():
        return "is absolute"
    if ".." in PurePosixPath(path).parts:
        return "has a parent-folder segment '..'"
    return None


def _regenerate_row(row, i: int) -> dict:
    """-> one checked `regenerate_after_merge` row as {"cmd", "paths"}; ConfigError naming row index I when it is not valid."""
    cmd = str(row.get("cmd") or "").strip() if isinstance(row, dict) else ""
    paths = row.get("paths") if isinstance(row, dict) else None
    if not cmd:
        raise ConfigError(f"pipeline.json: `{REGENERATE_KEY}`[{i}] needs a non-empty `cmd`")
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) and p.strip() for p in paths):
        raise ConfigError(f"pipeline.json: `{REGENERATE_KEY}`[{i}] needs a non-empty `paths` list of strings")
    stripped = [p.strip() for p in paths]
    for p in stripped:
        reason = _unsafe_row_path(p)
        if reason:
            raise ConfigError(f"pipeline.json: `{REGENERATE_KEY}`[{i}] path `{p}` {reason}; use a plain repo-relative path")
    return {"cmd": cmd, "paths": stripped}


def regenerate_rows(cfg) -> list[dict]:
    """-> cfg `regenerate_after_merge` as [{"cmd", "paths"}]; [] when absent (nothing runs). ConfigError when a row has no non-empty `cmd`, a `paths` list that is empty or holds a non-string, or a path that is the repo root, a pathspec magic, absolute or has a '..' segment."""
    rows = cfg.get(REGENERATE_KEY) or []
    if not isinstance(rows, list):
        raise ConfigError(f"pipeline.json: `{REGENERATE_KEY}` must be a list of {{cmd, paths}} rows")
    return [_regenerate_row(row, i) for i, row in enumerate(rows)]


def openapi_pin(cfg) -> dict | None:
    """-> cfg `openapi_pin` as {"test": pin test, "marker": regenerating task text}; None when absent or empty (the check is off). ConfigError when a field is not a non-empty string."""
    raw = cfg.get(OPENAPI_PIN_KEY)
    if not raw:
        return None
    if not isinstance(raw, dict):
        raise ConfigError(f"pipeline.json: `{OPENAPI_PIN_KEY}` must be an object with `test` and `marker`")
    for field in ("test", "marker"):
        value = raw.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"pipeline.json: `{OPENAPI_PIN_KEY}` needs a non-empty string `{field}`")
    return {"test": raw["test"].strip(), "marker": raw["marker"].strip()}


def lead_logs(workspace) -> list[str]:
    """-> lead transcript paths for the feature retro: env ENV_LEAD_LOG (os.pathsep list) wins, else pipeline.json `lead_log` (string or list), else []. The pipeline cannot discover the lead session itself."""
    env = os.environ.get(ENV_LEAD_LOG)
    if env:
        return [p for p in env.split(os.pathsep) if p]
    cfg = project(workspace).get("lead_log") or []
    return [cfg] if isinstance(cfg, str) else [str(p) for p in cfg]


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
    """-> PROJECT_DEFAULTS overlaid, in this order, with <workspace>/pipeline.json (old or new form: project_file.py), then <workspace>/pipeline.local.json (git-ignored per-run overrides), then the JSON object in env ENV_OVERRIDES (unknown keys kept; a missing file or variable means nothing to overlay, a broken one raises ConfigError naming its source).
    An invalid `gates`, or a legacy `full_test` key, raises ConfigError; a legacy `ci_like_path` tool setting (renamed `ci_path`) is ignored with one stderr warning, and so is a setting that is gone (REMOVED_SETTINGS).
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
    """ConfigError unless the test command settings hold: the command unset, a string or a map of file pattern to command; the
    empty exits a list of exit codes; the limit a count."""
    value = cfg.get(AFFECTED_TEST_CMD_KEY)
    if value and not isinstance(value, str) and not (isinstance(value, dict) and all(isinstance(c, str) and c.strip() for c in value.values())):
        raise ConfigError(f"pipeline.json: `{AFFECTED_TEST_CMD_KEY}` must be a command string or a map of file pattern to command string")
    exits = cfg[AFFECTED_EMPTY_EXITS_KEY]
    if not isinstance(exits, list) or not all(_is_count(e) and e for e in exits):
        raise ConfigError(f"pipeline.json: `{AFFECTED_EMPTY_EXITS_KEY}` must be a list of exit codes above 0, got {exits!r}")
    if not _is_count(cfg[CHANGED_TESTS_MAX_KEY]):
        raise ConfigError(f"pipeline.json: `{CHANGED_TESTS_MAX_KEY}` must be a whole number from 0 up, got {cfg[CHANGED_TESTS_MAX_KEY]!r}")


_TOLD_REMOVED: set[str] = set()  # the settings that are gone and were named in this process: a job worktree has the same file again


def _drop_removed(cfg) -> None:
    """Take each setting that is gone (REMOVED_SETTINGS) out of CFG, with one stderr line per process that says what happens now."""
    for key in [k for k in cfg if k in REMOVED_SETTINGS]:
        del cfg[key]
        if key in _TOLD_REMOVED:
            continue
        _TOLD_REMOVED.add(key)
        sys.stderr.write(f"pipeline.json: the setting `{key}` is gone and is ignored: {REMOVED_SETTINGS[key]}; remove it from the file\n")


_TOLD_CLASH: set[str] = set()  # the settings a file gives in both forms and that were named in this process


def _tell_clashes(found: Internal, source: str) -> None:
    """One stderr line per process for each setting that SOURCE gives in both forms."""
    for old in found.clashes:
        if old not in _TOLD_CLASH:
            _TOLD_CLASH.add(old)
            new = found.stated[old]
            sys.stderr.write(f"{source}: `{new}` and its old name `{old}` are both set: `{new}` is used; remove `{old}`\n")


def _load_project(workspace, env_text=""):
    """-> the checked settings of project(), without the release branch that git shows. Each source may be in the old form, the new form or both."""
    path = os.path.join(workspace, "pipeline.json")
    try:
        with open(path, encoding="utf-8") as f:
            data = parse(f.read())
    except FileNotFoundError:
        data = None
    except ConfigError:
        raise
    except ValueError as e:
        raise ConfigError(f"{path}: not valid JSON ({e})") from e
    sources = (
        (PROJECT_FILE, data if isinstance(data, dict) else {}),
        (LOCAL_CONFIG_FILE, _local_overrides(workspace)),
        (ENV_OVERRIDES, _env_overrides(env_text)),
    )
    cfg = dict(PROJECT_DEFAULTS)
    stated: dict[str, str] = {}
    set_in: dict[str, str] = {}  # internal name -> the source that set it last
    for source, given in sources:
        try:
            layer = to_internal(given, implied=source == PROJECT_FILE)
        except ConfigError as e:
            raise ConfigError(in_file(str(e), source)) from e
        _tell_clashes(layer, source)
        lay_over(cfg, layer.settings)
        stated = {**{old: new for old, new in stated.items() if old not in layer.settings}, **layer.stated}
        set_in.update(dict.fromkeys(layer.settings, source))
    try:
        return _checked(cfg)
    except ConfigError as e:
        named = re.search(r"`(\w+)", str(e))
        raise ConfigError(in_file(in_new_words(str(e), stated), set_in.get(named[1], PROJECT_FILE) if named else PROJECT_FILE)) from e


def _checked(cfg) -> dict:
    """-> CFG (the merged sources) without the settings that are gone, each list and number checked; ConfigError names the setting that is wrong."""
    _drop_removed(cfg)
    if "full_test" in cfg:
        raise ConfigError('pipeline.json: `full_test` is no longer supported; move its commands into `gates` ([{"name": ..., "cmd": ...}])')
    if CI_PATH_LEGACY_KEY in (cfg.get("tool_settings") or {}):
        sys.stderr.write(f"pipeline.json: tool setting `{CI_PATH_LEGACY_KEY}` is ignored; it is renamed `ci_path` (rename the key to set the CI PATH)\n")
    if "gates" in cfg:
        cfg["gates"] = gates_of(cfg)
    _check_gate_lists(cfg)
    _check_checks_required(cfg)
    _check_web_check_skip(cfg)
    _check_turn_caps(cfg)
    _check_test_commands(cfg)
    if REGISTRY_FILES_KEY in cfg:
        cfg[REGISTRY_FILES_KEY] = registry_files_of(cfg)
    each_of(cfg)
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


def registry_files_of(cfg) -> list[dict]:
    """-> [{"path", "when"}] from cfg `registry_files` (validated: a list of objects with a non-empty `path` and a `when` that is a valid regex); [] when absent."""
    raw = cfg.get(REGISTRY_FILES_KEY)
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConfigError(f"pipeline.json: `{REGISTRY_FILES_KEY}` must be a list of {{path, when}} objects")
    out = []
    for e in raw:
        path = str(e.get("path") or "").strip() if isinstance(e, dict) else ""
        when = str(e.get("when") or "") if isinstance(e, dict) else ""
        if not path or not when:
            raise ConfigError(f"pipeline.json: every `{REGISTRY_FILES_KEY}` entry needs a `path` and a `when` regex")
        try:
            re.compile(when)
        except re.error as err:
            raise ConfigError(f"pipeline.json: `{REGISTRY_FILES_KEY}` entry `{path}`: `when` is not a valid regex ({err})") from err
        out.append({"path": path, "when": when})
    return out


def _check_turn_caps(cfg) -> None:
    """Make each turn cap setting (TURN_KEYS) a count; ConfigError names the key of one that is no count of 0 or more."""
    for key in TURN_KEYS:
        try:
            cfg[key] = count_setting(cfg[key], 0)
        except ValueError as e:
            raise ConfigError(f"pipeline.json: `{key}` must be a whole number of 0 or more ({e})") from e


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


def quality_tools(cfg) -> dict[str, tuple[str, ...]]:
    """-> {extension: tuple of tool names}: QUALITY_TOOLS, or the project's `quality_tools` (it replaces the defaults)."""
    table = cfg.get("quality_tools")
    if table is None:
        return dict(QUALITY_TOOLS)
    if not isinstance(table, dict) or not all(isinstance(v, list) and all(isinstance(t, str) for t in v) for v in table.values()):
        raise ConfigError('pipeline.json: `quality_tools` must map an extension to a list of tool names, e.g. {".py": ["ruff"]}')
    return {k: tuple(v) for k, v in table.items()}


def repo_dir(workspace, cfg) -> str:
    """-> the project's repo folder: <workspace>/<cfg repo>, or WORKSPACE when `repo` is unset."""
    return os.path.join(workspace, cfg["repo"]) if cfg.get("repo") else workspace


def repo_dirs(workspace, cfg) -> list[str]:
    """-> every repo folder of the project: the `repos` list (below WORKSPACE), else just repo_dir."""
    names = cfg.get("repos") or []
    return [os.path.join(workspace, n) for n in names] if names else [repo_dir(workspace, cfg)]


def repo_path(workspace) -> str:
    """-> the repo folder of the project in WORKSPACE (validated by project())."""
    return repo_dir(workspace, project(workspace))
