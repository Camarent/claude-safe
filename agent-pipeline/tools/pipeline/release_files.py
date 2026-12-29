"""Read and write the version files of `release.version_files`: the current X.Y.Z, and a set that changes only the version group."""

import json
import os
import re
import shutil
import tempfile
import tomllib
from collections.abc import Callable
from pathlib import Path

from . import pr_base
from .configuration import release_entries
from .configuration.release import (
    RELEASE_FILE_COUNT,
    RELEASE_FILE_PATH,
    RELEASE_FILE_PATTERN,
    RELEASE_HOST_TEMPLATE,
    RELEASE_VERSION_FILES,
    RELEASE_VERSION_GROUP,
)

_SEMVER = re.compile(r"\d+\.\d+\.\d+")


def _yaml_load(text: str):
    """-> the parsed YAML of TEXT. PyYAML is imported here, not at module level: without it only a YAML template blocks, not the whole PR flow."""
    try:
        import yaml
    except ImportError as err:
        raise pr_base.BlockedError(f"host template YAML needs the PyYAML module, which is not installed ({err})") from err
    try:
        return yaml.safe_load(text)
    except yaml.YAMLError as err:
        raise pr_base.BlockedError(f"host template YAML does not parse ({err})") from err


_TEMPLATE_LOADERS: dict[str, Callable[[str], object]] = {
    ".json": json.loads,
    ".toml": tomllib.loads,
    ".yaml": _yaml_load,
    ".yml": _yaml_load,
}  # file suffix -> parser of a host config template: the structured file, no regex


def _check_semver(version: str) -> None:
    if not _SEMVER.fullmatch(version):
        raise pr_base.BlockedError(f"version {version!r} is not X.Y.Z")


def _entries(cfg) -> list[dict]:
    section = release_entries(cfg)
    if section is None:
        raise pr_base.BlockedError("no `release` section: version files are not configured")
    return section[RELEASE_VERSION_FILES]


def _read(repo, rel: str, ref: str | None) -> str:
    """-> the text of version file REL: the working tree when REF is None, else the file at REF."""
    if ref is None:
        try:
            return (Path(repo) / rel).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as err:
            raise pr_base.BlockedError(f"version file {rel}: cannot read it ({err})") from err
    res = pr_base.git(repo, "show", f"{ref}:{rel}")
    if res.returncode:
        raise pr_base.BlockedError(f"version file {rel} at {ref}: {(res.stderr or '').strip()[-200:]}")
    return res.stdout


def _matches(text: str, entry: dict) -> list[re.Match]:
    """-> every match of the entry's pattern in TEXT; `^` and `$` match per line."""
    return list(re.compile(entry[RELEASE_FILE_PATTERN], re.MULTILINE).finditer(text))


def _versions_found(rel: str, text: str, entry: dict) -> list[str]:
    """-> the version of each match; Blocked unless the match count is the entry's count and every version is X.Y.Z."""
    found = [m.group(RELEASE_VERSION_GROUP) for m in _matches(text, entry)]
    if len(found) != entry[RELEASE_FILE_COUNT]:
        raise pr_base.BlockedError(f"version file {rel}: pattern matched {found} ({len(found)}), expected count {entry[RELEASE_FILE_COUNT]}")
    for version in found:
        _check_semver(version)
    return found


class VersionsDisagreeError(pr_base.BlockedError):
    """The version files of one ref hold different versions; the caller may read another ref instead."""


def current(repo, cfg, ref: str | None = None) -> str:
    """-> the X.Y.Z every version file holds (working tree, or at REF); Blocked when an entry fails or the entries disagree."""
    per_file = {}
    for entry in _entries(cfg):
        rel = entry[RELEASE_FILE_PATH]
        per_file[rel] = _versions_found(rel, _read(repo, rel, ref), entry)
    distinct = {v for versions in per_file.values() for v in versions}
    if len(distinct) != 1:
        raise VersionsDisagreeError(f"version files disagree: {per_file}")
    return distinct.pop()


def _flat_keys(data, prefix: str = "") -> set[str]:
    """-> the dotted key path of every mapping key in DATA, nested ones included; a list is a leaf."""
    keys: set[str] = set()
    if isinstance(data, dict):
        for key, value in data.items():
            path = f"{prefix}{key}"
            keys.add(path)
            keys |= _flat_keys(value, f"{path}.")
    return keys


def _template_keys(rel: str, text: str) -> set[str]:
    """-> the dotted keys of the host template REL, parsed by its suffix; Blocked for a suffix with no parser or a text that does not parse."""
    loader = _TEMPLATE_LOADERS.get(Path(rel).suffix)
    if loader is None:
        raise pr_base.BlockedError(f"host template {rel}: suffix has no parser (use json, toml or yaml)")
    try:
        return _flat_keys(loader(text))
    except ValueError as err:
        raise pr_base.BlockedError(f"host template {rel}: does not parse ({err})") from err


def _exists_at(repo, ref: str, rel: str) -> bool:
    """True when the file REL is tracked at REF."""
    return pr_base.git(repo, "cat-file", "-e", f"{ref}:{rel}").returncode == 0


def new_template_keys(repo, cfg, ref: str) -> dict[str, list[str]]:
    """-> {host template: sorted dotted keys it holds now and did not at REF} for the `release.host_template` glob (working tree); {} when the setting is empty or nothing is new."""
    entries = release_entries(cfg)
    pattern = entries[RELEASE_HOST_TEMPLATE] if entries else ""
    if not pattern:
        return {}
    added: dict[str, list[str]] = {}
    for path in sorted(Path(repo).glob(pattern)):
        if not path.is_file():
            continue
        rel = path.relative_to(Path(repo)).as_posix()
        before = _template_keys(rel, _read(repo, rel, ref)) if _exists_at(repo, ref, rel) else set()
        new = sorted(_template_keys(rel, _read(repo, rel, None)) - before)
        if new:
            added[rel] = new
    return added


def _replaced(text: str, spans: list[tuple[int, int]], new: str) -> str:
    """-> TEXT with each (start, end) span, the version group only, set to NEW; spans are replaced last to first."""
    for start, end in sorted(spans, reverse=True):
        text = text[:start] + new + text[end:]
    return text


def _plan(rel: str, text: str, entry: dict, old: str, new: str) -> list[tuple[int, int]]:
    """-> the version-group spans of OLD to set, [] when the file already holds NEW; Blocked otherwise."""
    matches = _matches(text, entry)
    count = entry[RELEASE_FILE_COUNT]
    old_spans = [m.span(RELEASE_VERSION_GROUP) for m in matches if m.group(RELEASE_VERSION_GROUP) == old]
    if len(old_spans) == count:
        return old_spans
    found = [m.group(RELEASE_VERSION_GROUP) for m in matches]
    if found and found.count(new) == count and len(found) == count:
        return []
    raise pr_base.BlockedError(f"version file {rel}: expected {count} match(es) of {old}, found {found}")


def _write(repo, rel: str, text: str) -> None:
    """Write TEXT to REL through a temp file in the same directory, then os.replace; the mode is kept."""
    path = Path(repo) / rel
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".release-files-")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(text.encode("utf-8"))
        shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except OSError as err:
        Path(tmp).unlink(missing_ok=True)
        raise pr_base.BlockedError(f"version file {rel}: write failed ({err})") from err


def set_version(repo, cfg, old: str, new: str) -> list[str]:
    """Set every version file from OLD to NEW -> the repo-relative files changed ([] when already NEW).

    All entries are validated before any file is written. Blocked and nothing written when an entry does not hold
    exactly its count of OLD matches (or of NEW matches, already set). Confirms the result with current().
    """
    _check_semver(old)
    _check_semver(new)
    edits = []
    for entry in _entries(cfg):
        rel = entry[RELEASE_FILE_PATH]
        text = _read(repo, rel, None)
        spans = _plan(rel, text, entry, old, new)
        if spans:
            edits.append((rel, _replaced(text, spans, new)))
    for rel, text in edits:
        _write(repo, rel, text)
    if current(repo, cfg) != new:
        raise pr_base.BlockedError(f"version files do not read {new} after the set")
    return [rel for rel, _ in edits]
