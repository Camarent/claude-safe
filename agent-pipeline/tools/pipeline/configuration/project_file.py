"""The new form of pipeline.json: 18 keys that state facts about a project, and their translation to the internal setting names.

A file may hold the old form, the new form, or both. `as_internal` gives every reader of the file the internal names, `new_form`
writes an old file in the new form. Both use the one table ROWS, so they cannot drift apart."""

import copy
import difflib
import json
import math
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, NamedTuple

from .defaults import PROJECT_DEFAULTS
from .errors import ConfigError
from .layout import PUBLISH_KEY
from .publish import named_targets
from .removed import CONSTANT_SETTINGS, OLD_SETTINGS, REMOVED_SETTINGS

_MISSING: Any = object()
_FILES = "{files}"  # the placeholder of the changed files in `format`
_TOOL_RE = re.compile(r"[^()*\s](?:[^()*]*[^()*\s])?")  # the first words of a command
_TOOL_RULE_RE = re.compile(r"Bash\((?P<words>[^()*]+?)(?P<sep> ?)\*\)")
TOOL_SETTINGS_KEY = "tool_settings"  # pipeline.json key: {setting key: value}; PROJECT_DEFAULTS holds {}
LINKS_CHECK = "links"  # the `checks` entry that is the docs link check
_WORKTREES, _DOCS_LINKS = "worktrees", "docs_links_cmd"  # the internal names a new-form file sets without naming them


class _Kind(NamedTuple):
    """What a value of the new form must be: the test, and its words in the error text."""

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
_CHECK_FIELDS = ("name", "cmd", "parallel")


def _is_check(entry) -> bool:
    return isinstance(entry, dict) and not set(entry) - set(_CHECK_FIELDS) and all(isinstance(v, str) for v in entry.values())


_CHECKS = _Kind(
    lambda v: isinstance(v, list) and all(_is_check(e) for e in v), "a list of {name, cmd, parallel} objects: no other field, and each value a text"
)
_TOOLS = _Kind(lambda v: _is_texts(v) and all(_TOOL_RE.fullmatch(t) for t in v), "a list of first words of commands, without brackets or `*`")


def _same(value):
    return value


def _tool_rules(tools) -> list[str]:
    """-> the permission rules of TOOLS: `npm` allows `npm ...`, `bash tests/` anything in that folder."""
    return [f"Bash({tool}*)" if tool.endswith("/") else f"Bash({tool} *)" for tool in tools]


def _tools_of(rules) -> Any:
    """-> the `tools` whose rules are exactly RULES; _MISSING when a rule has no such form."""
    found = [_TOOL_RULE_RE.fullmatch(r) if isinstance(r, str) else None for r in rules] if isinstance(rules, list) else [None]
    tools = [m["words"] for m in found if m]
    return tools if _tool_rules(tools) == rules else _MISSING


def _final_judge(on_ci) -> str:
    return "ci" if on_ci else "local"


def _covers_final(judge) -> Any:
    return {"ci": True, "local": False}.get(judge, _MISSING) if isinstance(judge, str) else _MISSING


def _opposite(flag) -> Any:
    return not flag if isinstance(flag, bool) else _MISSING


@dataclass(frozen=True, slots=True)
class _Row:
    """One key of the new form and the internal settings it sets; a dot goes one level down."""

    new: str
    old: tuple[str, ...]
    kind: _Kind
    to_old: Callable[[Any], Any] = _same
    to_new: Callable[[Any], Any] = _same
    takes: Callable[[Any], bool] = lambda _value: True  # False: another row with the same key takes this value


ROWS = (
    _Row("env", ("test_env",), _VARIABLES),
    _Row("tools", ("allow",), _TOOLS, _tool_rules, _tools_of),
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
    _Row("test_files", ("affected_test_cmd",), _COMMANDS),
    _Row("branch", ("branch_release",), _TEXT),
    _Row("ci.use_for_gates", ("ci_available",), _FLAG),
    _Row("ci.covers_final", ("final_gates",), _FLAG, _final_judge, _covers_final),
    _Row("ci.optional", ("checks_optional",), _TEXTS),
    _Row("ci.required", ("checks_required",), _TEXTS),
    _Row("ci.only", ("ci_drift_ignore",), _TEXTS),
    _Row("ci.path", ("tool_settings.ci_path",), _TEXT),
    _Row("ui.paths", ("ui_paths",), _TEXTS),
    _Row("ui.flows", ("ux_flows",), _TEXT),
    _Row("ui.serve", ("serve_commands",), _TEXTS),
    _Row("ui.own_browser_tests", ("webtest_tools_available",), _FLAG, _opposite, _opposite),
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
SHARED_KEYS = ("guidelines", PUBLISH_KEY, "release")  # the same name in both forms
NEW_KEYS = tuple(dict.fromkeys(row.new.partition(".")[0] for row in ROWS))  # the keys only the new form has
_BLOCKS = {  # block -> its keys
    block: [row.new.removeprefix(f"{block}.") for row in ROWS if row.new.startswith(f"{block}.")]
    for block in NEW_KEYS
    if any(row.new.startswith(f"{block}.") for row in ROWS)
}
_LISTS_OFF = ("gates", "gates_merge", "gates_final")  # an empty list here is the same as no setting
_MOVED = {old: row.new for row in ROWS for old in row.old}
_OWN_LINE = {TOOL_SETTINGS_KEY, "tool_settings.ci_like_path", "full_test"}  # the loader has a line or an error of its own for these
_KNOWN = tuple(  # every top-level name
    dict.fromkeys(name for name in (*NEW_KEYS, *SHARED_KEYS, *_MOVED, *OLD_SETTINGS, *REMOVED_SETTINGS, *_OWN_LINE) if "." not in name)
)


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


def read_internal(text: str, of_project: bool = True) -> Any:
    """-> the settings TEXT in the internal names, for a tool that reads the file without the loader. OF_PROJECT as in drop_removed. Errors as in parse
    and to_internal."""
    return as_internal(parse(text), of_project)


def _one_edit(one: str, two: str) -> bool:
    """True when one letter added, dropped or changed, or two neighbours swapped, turn ONE into TWO."""
    start = len(os.path.commonprefix([one, two]))
    a, b = one[start:], two[start:]
    return a[1:] == b[1:] or a[1:] == b or a == b[1:] or (a[:2] == b[1::-1] and a[2:] == b[2:])


def _check_names(data) -> None:
    """ConfigError for an unknown top-level name that is a known one in other case or one edit away: a check or a variable would be missing without a word."""
    for name in data:
        if name in _KNOWN:
            continue
        for known in _KNOWN:
            if name.casefold() == known.casefold() or _one_edit(name, known):
                raise ConfigError(f"pipeline.json: `{name}` is not a setting: did you mean `{known}`?")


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


def _drop(data, path) -> None:
    """Take the dotted PATH out of DATA, and its block when that is then empty."""
    block, _, key = path.rpartition(".")
    del (data[block] if block else data)[key]
    if block and not data[block]:
        del data[block]


def drop_removed(settings: dict, of_project: bool = True) -> list[str]:
    """Take each name out of SETTINGS that its source no longer sets. -> those names. OF_PROJECT: the source is the project's own file, which sets no
    pipeline constant; False for the objects laid over it, which still may."""
    gone = [name for name in _names(settings) if name in REMOVED_SETTINGS and (of_project or name not in CONSTANT_SETTINGS)]
    for name in gone:
        _drop(settings, name)
    return gone


def _check_blocks(data) -> None:
    """ConfigError when a block of the new form is no object or holds a key it does not have: a typo there would drop a check without a word."""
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


class Internal(NamedTuple):
    """A settings object in the internal names."""

    settings: dict
    stated: dict[str, str]  # internal name -> the key of the new form that set it
    clashes: list[str]  # the internal names that the object also set itself: the new form won


def to_internal(data: dict, implied: bool = True) -> Internal:
    """-> DATA (old form, new form or both) in the internal names. ConfigError for a new key with a wrong value.
    IMPLIED: the file itself, where a key of the new form also switches `worktrees` on and a check named LINKS_CHECK is `docs_links_cmd`,
    unless the file sets that name; False for the objects laid over the file."""
    _check_names(data)
    _check_blocks(data)
    settings = copy.deepcopy({k: v for k, v in data.items() if k not in NEW_KEYS})
    stated: dict[str, str] = {}
    clashes = []
    for row in ROWS:
        value = _get(data, row.new)
        if value is _MISSING:
            continue
        if not row.kind.fits(value):
            raise ConfigError(f"pipeline.json: `{row.new}` must be {row.kind.words}")
        if not row.takes(value):
            continue
        for old in row.old:
            if _get(settings, old) is not _MISSING:
                clashes.append(old)
            _put(settings, old, copy.deepcopy(row.to_old(value)))
            stated[old] = row.new
    if PUBLISH_KEY in settings:
        settings[PUBLISH_KEY] = named_targets(settings[PUBLISH_KEY])
    if implied and is_new_form(data):
        settings.setdefault(_WORKTREES, True)
        if "checks" in data and (links := _links_cmd(settings)) is not _MISSING:
            settings.setdefault(_DOCS_LINKS, links)
    return Internal(settings, stated, clashes)


def is_new_form(data) -> bool:
    """True when DATA holds a key that only the new form has."""
    return isinstance(data, dict) and any(key in data for key in NEW_KEYS)


def lay_over(cfg: dict, settings: dict) -> None:
    """Set SETTINGS in CFG. The names in `tool_settings` are laid over one by one: a source that gives one keeps the others of the source below."""
    below = cfg.get(TOOL_SETTINGS_KEY)
    cfg.update(settings)
    above = settings.get(TOOL_SETTINGS_KEY)
    if isinstance(below, dict) and isinstance(above, dict):
        cfg[TOOL_SETTINGS_KEY] = {**below, **above}


def as_internal(data: Any, of_project: bool = True) -> Any:
    """-> the parsed settings DATA in the internal names, without the removed ones (drop_removed), for a tool that reads the file without the loader; a
    value that is no object comes back as it is. ConfigError (a ValueError) as in to_internal."""
    if not isinstance(data, dict):
        return data
    settings = to_internal(data).settings
    drop_removed(settings, of_project)
    return settings


def in_file(text: str, name: str) -> str:
    """-> the error TEXT with the settings source NAME (a file or a variable) in place of pipeline.json at its start."""
    return name + text.removeprefix("pipeline.json") if text.startswith("pipeline.json: ") else text


def in_new_words(text: str, stated: dict[str, str]) -> str:
    """-> the error TEXT with each internal name in backticks replaced by the key the file uses (Internal.stated)."""
    return re.sub(r"`([a-z_]+)`", lambda m: f"`{stated.get(m[1], m[1])}`", text)


def _names(data: dict) -> list[str]:
    """-> the setting names of DATA, those of `tool_settings` with their block."""
    block = data.get(TOOL_SETTINGS_KEY)
    return [*data, *(f"{TOOL_SETTINGS_KEY}.{key}" for key in (block if isinstance(block, dict) else ()))]


def advisories(data: dict, of_project: bool = True) -> list[str]:
    """-> one line per key of DATA that is removed, old or unknown, with what becomes of it. Nothing here changes how the key works. OF_PROJECT as in
    drop_removed."""
    try:
        stays = new_form(data)
    except ConfigError:  # the loader reports it
        stays = {}
    lines = []
    for name in _names(data):
        if name in _OWN_LINE or name in NEW_KEYS or name in SHARED_KEYS:
            continue
        if name in REMOVED_SETTINGS:
            if of_project or name not in CONSTANT_SETTINGS:
                lines.append(f"`{name}` is ignored: {REMOVED_SETTINGS[name]}; delete it")
        elif name in _MOVED and _get(stays, name) is not _MISSING:
            lines.append(f"`{name}` will be `{_MOVED[name]}`, which cannot say this yet; keep it until then")
        elif name in _MOVED:
            lines.append(f"`{name}` is now `{_MOVED[name]}`")
        elif name in OLD_SETTINGS:
            lines.append(f"`{name}` {OLD_SETTINGS[name]}")
        elif "." not in name:  # an unknown tool setting has a line in literals.py
            near = difflib.get_close_matches(name, [*NEW_KEYS, *SHARED_KEYS, *_MOVED, *OLD_SETTINGS], 1)
            lines.append(f"`{name}` is not a setting" + (f"; the nearest name is `{near[0]}`" if near else ""))
    return lines


def _equal(one, two) -> bool:
    """True when both are the same JSON: 1 and true differ, as do two orders of a map (of file patterns the first match wins)."""
    return json.dumps(one) == json.dumps(two)


def _idle(name: str, value) -> str:
    """-> why the internal setting NAME with VALUE has no effect, "" when it has one."""
    if name in PROJECT_DEFAULTS and _equal(value, PROJECT_DEFAULTS[name]):
        return "its value is the default"
    if not value and name in _LISTS_OFF:
        return "an empty list is the same as no setting"
    return "off is the same as no setting" if name == _WORKTREES and not value else ""


def left_out(data: dict, new: dict) -> list[str]:
    """-> one line per setting of DATA that its new form NEW does not hold, with the reason. Names only: a value can be a secret."""
    settings, stated, clashes = to_internal(data)
    lines = [f"left out: `{old}`, because `{stated[old]}` is set too and is the one in use" for old in clashes]
    lines += [f"left out: `{name}`, because it is ignored: {REMOVED_SETTINGS[name]}" for name in drop_removed(settings)]
    for name, value in settings.items():
        written = stated.get(name, name)
        if _get(data, written) is _MISSING or name in new:
            continue
        if why := _idle(name, value):
            lines.append(f"left out: `{written}`, because {why}")
        elif name == _WORKTREES:
            lines.append(f"left out: `{name}`, because it is on in every file of the new form")
        elif name == _DOCS_LINKS:
            lines.append(f"left out: `{name}`, because the check named `{LINKS_CHECK}` runs the same command")
    return lines


def effective(settings: dict) -> dict:
    """-> SETTINGS without what has no effect: a removed name, a value equal to the default, an empty list of checks, `worktrees` off.
    `tool_settings` comes sorted: the order of its names means nothing."""
    kept = copy.deepcopy(settings)
    drop_removed(kept)
    kept = {k: v for k, v in kept.items() if not _idle(k, v)}
    if isinstance(tools := kept.get("tool_settings"), dict):
        kept["tool_settings"] = dict(sorted(tools.items()))
    return kept


def _move(row: _Row, rest: dict, new: dict) -> None:
    """Move the internal settings of ROW from REST to NEW when the key of the new form says exactly the same; else they stay."""
    values = [_get(rest, old) for old in row.old]
    if _MISSING in values or any(not _equal(v, values[0]) for v in values) or _get(new, row.new) is not _MISSING:
        return
    value = row.to_new(values[0])
    if value is _MISSING or not row.kind.fits(value) or not row.takes(value):
        return
    _put(new, row.new, value)
    for old in row.old:
        _drop(rest, old)


def new_form(data: dict) -> dict:
    """-> the file DATA in the new form, with the same effect: a setting that the new form cannot say yet stays under its old name, after the
    new keys. ConfigError when the result would not load to the same settings."""
    before = effective(to_internal(data).settings)
    rest = copy.deepcopy(before)
    new: dict[str, Any] = {}
    for row in ROWS:
        _move(row, rest, new)
    for key in SHARED_KEYS:
        if key in rest:
            new[key] = rest.pop(key)
    if is_new_form(new):
        implied = to_internal(new).settings
        for key, off in ((_WORKTREES, False), (_DOCS_LINKS, "")):
            if key not in implied:
                continue
            if _equal(rest.get(key), implied[key]):
                del rest[key]
            else:
                rest.setdefault(key, off)
    new = {**new, **rest}
    after = effective(to_internal(new).settings)
    if wrong := sorted(k for k in {*before, *after} if not _equal(before.get(k), after.get(k))):
        raise ConfigError(f"pipeline.json: the new form would change {', '.join(wrong)}; the file is left as it is")
    return new
