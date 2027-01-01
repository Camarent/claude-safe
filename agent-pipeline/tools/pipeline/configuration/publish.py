"""The `publish` block: the named places the result of a project goes to, each with its build command and its publish step."""

import os
import re
from typing import Any

from .errors import ConfigError
from .layout import (
    PUBLISH_ARTIFACT,
    PUBLISH_BUILD,
    PUBLISH_CWD,
    PUBLISH_FILES,
    PUBLISH_KEY,
    PUBLISH_LINE_RE,
    PUBLISH_NAME_RE,
    PUBLISH_NO_CHAIN,
    PUBLISH_PAGE,
    PUBLISH_RUN,
    PUBLISH_URL,
)

_RUN_KEYS = frozenset({PUBLISH_CWD, PUBLISH_BUILD, PUBLISH_RUN, PUBLISH_URL})
_ARTIFACT_KEYS = frozenset({PUBLISH_CWD, PUBLISH_BUILD, PUBLISH_ARTIFACT, PUBLISH_PAGE, PUBLISH_FILES})


def escapes_project(path):
    """True for an absolute path or one that climbs out with `..`."""
    return os.path.isabs(path) or ".." in os.path.normpath(path).split(os.sep)


def _is_old_form(key: str, entry: Any) -> bool:
    """True for an entry of the old form: the address of an artifact -> its build, page, folder and files."""
    return "://" in key and isinstance(entry, dict) and PUBLISH_ARTIFACT not in entry and PUBLISH_RUN not in entry


def _missing_in_old(entry: dict) -> list[str]:
    """-> the fields an entry of the old form needs and ENTRY does not have as a text."""
    return [key for key in (PUBLISH_BUILD, PUBLISH_PAGE) if not isinstance(entry.get(key), str)]


def named_targets(raw: Any) -> Any:
    """-> the `publish` value RAW with each entry of the old form as a named target; any other value as it is. A key the old form does not know had no effect
    there and is left out. An entry that misses a field stays, and _check_target names the field."""
    if not isinstance(raw, dict):
        return raw
    found: dict[str, Any] = {}
    for key, entry in raw.items():
        if not _is_old_form(key, entry) or _missing_in_old(entry):
            found[key] = entry
            continue
        folder = os.path.basename(os.path.dirname(entry[PUBLISH_PAGE]))
        base = folder if re.fullmatch(PUBLISH_NAME_RE, folder) else "page"
        name = next(n for n in (base, *(f"{base}-{i}" for i in range(2, len(raw) + 2))) if n not in found and n not in raw)
        found[name] = {PUBLISH_ARTIFACT: key, **{k: v for k, v in entry.items() if k in _ARTIFACT_KEYS and v}}
    return found


def _refuse(name: str, what: str) -> ConfigError:
    return ConfigError(f"pipeline.json: `{PUBLISH_KEY}` target `{name}`: {what}")


def _check_command(name: str, key: str, value: Any) -> None:
    """ConfigError unless VALUE is one command; it runs without a shell, so a chain would not work."""
    if not isinstance(value, str) or not value.strip() or PUBLISH_NO_CHAIN in value:
        raise _refuse(name, f"`{key}` must be one command, without `{PUBLISH_NO_CHAIN}`")


def _check_artifact(name: str, entry: dict) -> None:
    """ConfigError unless ENTRY names the artifact, the command that builds it, its page and, when given, its files."""
    _check_command(name, PUBLISH_BUILD, entry.get(PUBLISH_BUILD))
    if not isinstance(entry[PUBLISH_ARTIFACT], str):
        raise _refuse(name, f"`{PUBLISH_ARTIFACT}` must be the URL of the artifact")
    if not isinstance(entry.get(PUBLISH_PAGE), str):
        raise _refuse(name, f"`{PUBLISH_PAGE}` is missing: it must be the file to publish at the URL")
    files = entry.get(PUBLISH_FILES) or {}
    if not isinstance(files, dict) or not all(isinstance(v, str) for v in files.values()):
        raise _refuse(name, f"`{PUBLISH_FILES}` must map a published path to a file")
    if any(escapes_project(k) for k in files):
        raise _refuse(name, f"a published path in `{PUBLISH_FILES}` must be relative, without `..`")


def _check_target(name: str, entry: Any) -> None:
    """ConfigError unless ENTRY is a target with exactly one way to publish."""
    if _is_old_form(name, entry) and (gone := _missing_in_old(entry)):
        raise _refuse(name, f"`{gone[0]}` is missing: a target needs the command that builds it (`{PUBLISH_BUILD}`) and the file to publish (`{PUBLISH_PAGE}`)")
    if not re.fullmatch(PUBLISH_NAME_RE, name):
        raise _refuse(name, "a name has only letters, digits, `.`, `_` and `-`, and does not start with `-`")
    if not isinstance(entry, dict) or (PUBLISH_RUN in entry) == (PUBLISH_ARTIFACT in entry):
        raise _refuse(name, f"needs either `{PUBLISH_RUN}` (a command that publishes) or `{PUBLISH_ARTIFACT}` (the URL of an artifact)")
    keys = _RUN_KEYS if PUBLISH_RUN in entry else _ARTIFACT_KEYS
    if wrong := sorted(set(entry) - keys):
        raise _refuse(name, f"`{wrong[0]}` is unknown: it has the keys {', '.join(sorted(keys))}")
    cwd = entry.get(PUBLISH_CWD, ".")
    if not isinstance(cwd, str) or escapes_project(cwd):
        raise _refuse(name, f"`{PUBLISH_CWD}` must be a folder inside the project (no leading / and no ..)")
    if PUBLISH_ARTIFACT in entry:
        _check_artifact(name, entry)
        return
    _check_command(name, PUBLISH_RUN, entry[PUBLISH_RUN])
    if PUBLISH_BUILD in entry:
        _check_command(name, PUBLISH_BUILD, entry[PUBLISH_BUILD])
    if not isinstance(entry.get(PUBLISH_URL, ""), str):
        raise _refuse(name, f"`{PUBLISH_URL}` must be the address where the result shows")


def publish_entries(cfg) -> dict[str, dict]:
    """-> {name: target} from the `publish` block of CFG, {} when there is none. A target has `cwd` (default ".") and `build`, and either `run` and `url`,
    or `artifact`, `page` and `files`; a part that is not set is empty. ConfigError for a wrong one."""
    raw = named_targets(cfg.get(PUBLISH_KEY) or {})
    if not isinstance(raw, dict):
        raise ConfigError(f"pipeline.json: `{PUBLISH_KEY}` must map the name of a target to its build and its publish step")
    for name, entry in raw.items():
        _check_target(name, entry)
    empty = {PUBLISH_CWD: ".", PUBLISH_BUILD: ""}
    return {
        name: {
            **empty,
            **({PUBLISH_URL: ""} if PUBLISH_RUN in entry else {}),
            **entry,
            **({PUBLISH_FILES: dict(entry.get(PUBLISH_FILES) or {})} if PUBLISH_ARTIFACT in entry else {}),
        }
        for name, entry in raw.items()
    }


def address_of(target: dict) -> str:
    """-> the address where the result of the checked TARGET shows, "" when it has none."""
    return target.get(PUBLISH_ARTIFACT) or target.get(PUBLISH_URL) or ""


def listed_targets(entries: dict[str, dict], words) -> dict[str, dict]:
    """-> the targets of ENTRIES that WORDS (the words of the PUBLISH lines) name, by name or by address."""
    return {name: e for name, e in entries.items() if name in words or (address_of(e) and address_of(e) in words)}


def publish_words(text) -> set[str]:
    """-> the words on every `PUBLISH:` line of TEXT: names of `publish` targets, or their addresses. Whole words: one address may be the start of another."""
    return {w for line in re.findall(PUBLISH_LINE_RE, text, re.I | re.M) for w in re.split(r"[\s,;]+", line) if w}


# the publish, release and merge-step entries of PROJECT_DEFAULTS; defaults.py merges this dict in
__project_defaults__: dict = {
    PUBLISH_KEY: {},  # {name: target}, see publish_entries: the republish step builds and publishes the targets the plan names; {} = no publish step
    "pin_manifest": "Cargo.toml",  # manifest file name whose `path =` dependency pins version-bump rewrites to the new version when the target crate uses `version.workspace`; empty = off
    "release": None,  # opt-in release section {"version_files": [{"path", "pattern", "count"}], "tag_pattern", "types": {commit type: patch|minor|major}, "extra_workflow"}: a release after the squash-merge; None = no release (see release_entries)
}
