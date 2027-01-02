"""The keys of pipeline.json, which state facts about a project, and their translation to the setting names the code reads.

A key that is not in ROWS or SHARED_KEYS is an error that says what became of it: the file never sets how the pipeline works. The two sources laid over
the file on one PC (pipeline.local.json, env PIPELINE_OVERRIDES) hold the pipeline's own setting names, and may hold these keys too."""

import copy
import difflib
import json
import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, NamedTuple

from .defaults import PROJECT_DEFAULTS
from .errors import ConfigError
from .layout import DOCS_LINKS_CMD_KEY, PUBLISH_KEY
from .removed import PLAIN_SETTINGS, REMOVED_SETTINGS, REMOVED_TOOL_KEYS, REPLACED_SETTINGS, TOOL_KEYS

_MISSING: Any = object()
_FILES = "{files}"  # the placeholder of the changed files in `format`
_TOOL_RE = re.compile(r"[^()*\s](?:[^()*]*[^()*\s])?")  # the first words of a command
TOOL_SETTINGS_KEY = "tool_settings"  # the block of the named tool settings (literals.py) in the pipeline's own names: {setting key: value}
LINKS_CHECK = "links"  # the `checks` entry that is the docs link check


class _Kind(NamedTuple):
    """What the value of a key must be: the test, and its words in the error text."""

    fits: Callable[[Any], bool]
    words: str


def _is_text(value) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_texts(value) -> bool:
    return isinstance(value, list) and all(_is_text(v) for v in value)


def _is_text_map(value) -> bool:
    return isinstance(value, dict) and all(_is_text(v) for v in value.values())


_TEXT = _Kind(_is_text, "a text that is not empty")
_TEXTS = _Kind(_is_texts, "a list of texts")
_COMMANDS = _Kind(_is_text_map, "a map of file pattern to command")
_VARIABLES = _Kind(lambda v: isinstance(v, dict) and all(isinstance(x, str) for x in v.values()), "a map of name to text")
_FLAG = _Kind(lambda v: isinstance(v, bool), "true or false")
_SECONDS = _Kind(lambda v: isinstance(v, int | float) and not isinstance(v, bool) and 0 < v < math.inf, "a number of seconds above 0")
_CHECK_TEXTS = ("name", "cmd", "parallel")
_CHECK_LISTS = ("contains",)


def _is_check(entry) -> bool:
    if not isinstance(entry, dict) or set(entry) - {*_CHECK_TEXTS, *_CHECK_LISTS}:
        return False
    return all(_is_texts(v) if k in _CHECK_LISTS else isinstance(v, str) for k, v in entry.items())


_CHECKS = _Kind(
    lambda v: isinstance(v, list) and all(_is_check(e) for e in v),
    "a list of {name, cmd, parallel, contains} objects: no other field, `contains` a list of check names and each other value a text",
)
_TOOLS = _Kind(lambda v: _is_texts(v) and all(_TOOL_RE.fullmatch(t) for t in v), "a list of first words of commands, without brackets or `*`")


def _same(value):
    return value


def _tool_rules(tools) -> list[str]:
    """-> the permission rules of TOOLS: `npm` allows `npm ...`, `bash tests/` anything in that folder."""
    return [f"Bash({tool}*)" if tool.endswith("/") else f"Bash({tool} *)" for tool in tools]


def _final_judge(on_ci) -> str:
    return "ci" if on_ci else "local"


def _opposite(flag) -> bool:
    return not flag


@dataclass(frozen=True, slots=True)
class _Row:
    """One key of the file and the settings it sets; a dot goes one level down."""

    key: str
    sets: tuple[str, ...]
    kind: _Kind
    to_setting: Callable[[Any], Any] = _same
    takes: Callable[[Any], bool] = lambda _value: True  # False: another row with the same key takes this value
    hint: str = ""  # how the value differs from that of the setting name, the end of the error line for that name


ROWS = (
    _Row("env", ("test_env",), _VARIABLES),
    _Row("tools", ("allow",), _TOOLS, _tool_rules, hint=": the first words of each command, without `Bash()`"),
    _Row("seed", ("seed_build",), _TEXTS),
    _Row("nested_repos.dir", ("nested_repo_dir_prefix",), _TEXT),
    _Row("nested_repos.ignore", ("nested_repo_excludes",), _TEXTS),
    _Row("setup", ("worktree_setup",), _TEXTS),
    _Row("build", ("acceptance_prep",), _TEXTS),
    _Row("format", ("dev_fix_cmd",), _TEXT, takes=lambda cmd: _FILES in cmd),
    _Row("format", ("dev_format_cmd",), _TEXT, takes=lambda cmd: _FILES not in cmd),
    _Row("quick_check", ("dev_end_check_cmd",), _TEXT),
    _Row("checks.task", ("gates",), _CHECKS),
    _Row("checks.merge", ("gates_merge",), _CHECKS),
    _Row("checks.final", ("gates_final",), _CHECKS),
    _Row("test_files", ("affected_test_cmd",), _COMMANDS, hint=": a map of file pattern to command"),
    _Row("branch", ("branch_release",), _TEXT),
    _Row("instruction_files", ("audit_instruction_files",), _TEXTS),
    _Row("ci.use_for_gates", ("ci_available",), _FLAG),
    _Row("ci.covers_final", ("final_gates",), _FLAG, _final_judge, hint=": true for `ci`, false for `local`"),
    _Row("ci.optional", ("checks_optional",), _TEXTS),
    _Row("ci.required", ("checks_required",), _TEXTS),
    _Row("ci.only", ("ci_drift_ignore",), _TEXTS),
    _Row("ci.path", ("tool_settings.ci_path",), _TEXT),
    _Row("ui.paths", ("ui_paths",), _TEXTS),
    _Row("ui.flows", ("ux_flows",), _TEXT),
    _Row("ui.serve", ("serve_commands",), _TEXTS),
    _Row("ui.own_browser_tests", ("webtest_tools_available",), _FLAG, _opposite, hint=", with the opposite value"),
    _Row("public.words", ("public_forbidden_words",), _TEXTS),
    _Row("public.skip", ("public_words_skip_files",), _TEXTS),
    _Row("public.name_hashes", ("public_name_hashes",), _TEXTS),
    _Row("public.root_files", ("public_root_allowed_files",), _TEXTS),
    _Row(
        "limits.command_s",
        (
            "worktree_setup_timeout",
            "tool_settings.script_timeout_s",
            "tool_settings.acceptance_timeout_s",
            "tool_settings.long_cmd_timeout_s",
            "tool_settings.pr_gate_timeout_s",
        ),
        _SECONDS,
    ),
)
FORMAT_KEY = "format"
SHARED_KEYS = ("guidelines", PUBLISH_KEY, "release")  # a key that is a setting name too
_ROW_KEYS = tuple(dict.fromkeys(row.key.partition(".")[0] for row in ROWS))
FILE_KEYS = (*_ROW_KEYS, *SHARED_KEYS)  # every key of pipeline.json
_BLOCKS = {  # block -> its keys
    block: [row.key.removeprefix(f"{block}.") for row in ROWS if row.key.startswith(f"{block}.")]
    for block in _ROW_KEYS
    if any(row.key.startswith(f"{block}.") for row in ROWS)
}
_KEY_OF = {name: f"`{row.key}`{row.hint}" for row in ROWS for name in row.sets}  # setting name -> the key that sets it, and how
_CONSTANT_LINE = "is set by the pipeline itself; delete it"


def _once(pairs: list[tuple[str, Any]]) -> dict:
    """-> the JSON object of PAIRS; ConfigError for a key given twice: json keeps the last one only, so the first would be gone without a word."""
    found: dict[str, Any] = {}
    for key, value in pairs:
        if key in found:
            raise ConfigError(f"pipeline.json: `{key}` stands twice in one object: put both parts under one key")
        found[key] = value
    return found


def _no_number(name: str) -> Any:
    raise ConfigError(f"pipeline.json: {name} is no JSON number")


def parse(text: str) -> Any:
    """-> the JSON value of a settings TEXT. ConfigError for a key that stands twice in one object and for NaN or Infinity, ValueError for broken JSON."""
    return json.loads(text, object_pairs_hook=_once, parse_constant=_no_number)


def _get(data, path) -> Any:
    """-> the value at the dotted PATH of DATA, _MISSING when there is none."""
    for part in path.split("."):
        if not isinstance(data, dict) or part not in data:
            return _MISSING
        data = data[part]
    return data


def _put(data, path, value) -> None:
    """Set the dotted PATH of DATA; a block that is missing or no object is made."""
    block, _, key = path.rpartition(".")
    if block:
        if not isinstance(data.get(block), dict):
            data[block] = {}
        data = data[block]
    data[key] = value


def _names(data: dict) -> list[str]:
    """-> the names in DATA that are no key of the file, those of `tool_settings` with their block."""
    block = data.get(TOOL_SETTINGS_KEY)
    below = [f"{TOOL_SETTINGS_KEY}.{key}" for key in block] if isinstance(block, dict) else []
    return [*(name for name in data if name not in FILE_KEYS and not (name == TOOL_SETTINGS_KEY and below)), *below]


def is_setting(name: str) -> bool:
    """True when the pipeline has a setting NAME: pipeline.local.json and PIPELINE_OVERRIDES may set it."""
    return name in PROJECT_DEFAULTS or name in PLAIN_SETTINGS or name in _KEY_OF


def _became(name: str) -> str:
    """-> what became of NAME, which is no key of pipeline.json: the end of its error line."""
    if name in _KEY_OF:
        return f"is now {_KEY_OF[name]}"
    if name in REPLACED_SETTINGS:
        return f"is gone: {REPLACED_SETTINGS[name]}"
    if name in REMOVED_SETTINGS:
        return "is gone; delete it"
    if is_setting(name) or name in (TOOL_SETTINGS_KEY, *_block_names((*TOOL_KEYS, *REMOVED_TOOL_KEYS))):
        return _CONSTANT_LINE
    return "is not a key of this file" + _nearest(name, FILE_KEYS)


def _block_names(keys) -> list[str]:
    """-> the KEYS of `tool_settings` with their block."""
    return [f"{TOOL_SETTINGS_KEY}.{key}" for key in keys]


def _nearest(name: str, known) -> str:
    """-> the end of the error line of the unknown NAME: the one of the KNOWN names it is most like, in any case."""
    near = difflib.get_close_matches(name.casefold(), known, 1)
    return f": did you mean `{near[0]}`?" if near else "; delete it"


def _check_keys(data: dict) -> None:
    """ConfigError with one line per name in DATA that is no key of pipeline.json."""
    if names := _names(data):
        raise ConfigError("\n".join(f"pipeline.json: `{name}` {_became(name)}" for name in names))


def _check_blocks(data) -> None:
    """ConfigError when a block is no object or holds a key it does not have: a typo there would drop a check without a word."""
    for block, keys in _BLOCKS.items():
        if block not in data:
            continue
        if not isinstance(data[block], dict):
            raise ConfigError(f"pipeline.json: `{block}` must be an object with the keys {', '.join(keys)}")
        if wrong := sorted(set(data[block]) - set(keys)):
            raise ConfigError(f"pipeline.json: `{block}.{wrong[0]}` is unknown: `{block}` has the keys {', '.join(keys)}")


def _links_cmd(settings) -> Any:
    """-> the command of the check named LINKS_CHECK, _MISSING when there is none."""
    for key in ("gates", "gates_merge", "gates_final"):
        for entry in settings.get(key) or []:
            if isinstance(entry, dict) and entry.get("name") == LINKS_CHECK and _is_text(entry.get("cmd")):
                return entry["cmd"]
    return _MISSING


class Layer(NamedTuple):
    """One source of settings in the names the code reads."""

    settings: dict
    stated: dict[str, str]  # setting name -> the key of the file that set it


def _translate(data: dict) -> Layer:
    """-> DATA with each key of the file turned into the settings it sets; every other name stays. ConfigError for a key with a wrong value."""
    _check_blocks(data)
    settings = copy.deepcopy({k: v for k, v in data.items() if k not in _ROW_KEYS})
    stated: dict[str, str] = {}
    for row in ROWS:
        value = _get(data, row.key)
        if value is _MISSING:
            continue
        if not row.kind.fits(value):
            raise ConfigError(f"pipeline.json: `{row.key}` must be {row.kind.words}")
        if not row.takes(value):
            continue
        for name in row.sets:
            _put(settings, name, copy.deepcopy(row.to_setting(value)))
            stated[name] = row.key
    if "checks" in data and (links := _links_cmd(settings)) is not _MISSING:
        settings.setdefault(DOCS_LINKS_CMD_KEY, links)
    return Layer(settings, stated)


def of_file(data: dict) -> Layer:
    """-> the settings of DATA, the object in pipeline.json. ConfigError for a name that is no key of the file and for a wrong value."""
    _check_keys(data)
    return _translate(data)


def of_override(data: dict) -> tuple[Layer, list[str]]:
    """-> (the settings of DATA, an object laid over the file on one PC; the names in it that are gone and are left out). ConfigError with one line per
    name the pipeline never had."""
    settings = [*FILE_KEYS, *PROJECT_DEFAULTS, *PLAIN_SETTINGS, *_KEY_OF, *_block_names(TOOL_KEYS)]
    gone = {*REPLACED_SETTINGS, *REMOVED_SETTINGS, *_block_names(REMOVED_TOOL_KEYS)} - {*settings}
    names = _names(data)
    if wrong := [name for name in names if name not in settings and name not in gone and name != TOOL_SETTINGS_KEY]:
        raise ConfigError("\n".join(f"pipeline.json: `{name}` is no setting{_nearest(name, settings)}" for name in wrong))
    left_out = [name for name in names if name in gone]
    kept = {k: v for k, v in data.items() if k not in left_out}
    if isinstance(block := kept.get(TOOL_SETTINGS_KEY), dict):
        kept[TOOL_SETTINGS_KEY] = {k: v for k, v in block.items() if f"{TOOL_SETTINGS_KEY}.{k}" not in left_out}
    return _translate(kept), left_out


def lay_over(cfg: dict, settings: dict) -> None:
    """Set SETTINGS in CFG. The names in `tool_settings` are laid over one by one: a source that gives one keeps the others of the source below."""
    below = cfg.get(TOOL_SETTINGS_KEY)
    cfg.update(settings)
    above = settings.get(TOOL_SETTINGS_KEY)
    if isinstance(below, dict) and isinstance(above, dict):
        cfg[TOOL_SETTINGS_KEY] = {**below, **above}


def read_internal(text: str, of_project: bool = True) -> Any:
    """-> the settings TEXT in the names the code reads, for a tool that reads a file without the loader; a value that is no object comes back as it is.
    OF_PROJECT: the text is pipeline.json; False for one laid over it. ConfigError as in of_file, other errors as in parse."""
    data = parse(text)
    if not isinstance(data, dict):
        return data
    return (of_file(data) if of_project else of_override(data)[0]).settings


def in_file(text: str, name: str) -> str:
    """-> the error TEXT with the settings source NAME (a file or a variable) in place of pipeline.json at the start of each line."""
    return re.sub(r"^pipeline\.json(?=: )", lambda _m: name, text, flags=re.M)


def in_file_words(text: str, stated: dict[str, str]) -> str:
    """-> the error TEXT with each setting name in backticks replaced by the key the file uses (Layer.stated)."""
    return re.sub(r"`([a-z_]+)`", lambda m: f"`{stated.get(m[1], m[1])}`", text)
