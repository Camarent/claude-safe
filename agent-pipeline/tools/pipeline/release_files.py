"""Read and write the version files of `release.version_files`: the current X.Y.Z, and a set that changes only the version group."""

import os
import re
import shutil
import tempfile
from pathlib import Path

from . import pr_base
from .configuration import release_entries
from .configuration.release import (
    RELEASE_FILE_COUNT,
    RELEASE_FILE_PATH,
    RELEASE_FILE_PATTERN,
    RELEASE_VERSION_FILES,
    RELEASE_VERSION_GROUP,
)

_SEMVER = re.compile(r"\d+\.\d+\.\d+")


def _check_semver(version: str) -> None:
    if not _SEMVER.fullmatch(version):
        raise pr_base.Blocked(f"version {version!r} is not X.Y.Z")


def _entries(cfg) -> list[dict]:
    section = release_entries(cfg)
    if section is None:
        raise pr_base.Blocked("no `release` section: version files are not configured")
    return section[RELEASE_VERSION_FILES]


def _read(repo, rel: str, ref: str | None) -> str:
    """-> the text of version file REL: the working tree when REF is None, else the file at REF."""
    if ref is None:
        try:
            return (Path(repo) / rel).read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as err:
            raise pr_base.Blocked(f"version file {rel}: cannot read it ({err})") from err
    res = pr_base._git(repo, "show", f"{ref}:{rel}")
    if res.returncode:
        raise pr_base.Blocked(f"version file {rel} at {ref}: {(res.stderr or '').strip()[-200:]}")
    return res.stdout


def _matches(text: str, entry: dict) -> list[re.Match]:
    """-> every match of the entry's pattern in TEXT; `^` and `$` match per line."""
    return list(re.compile(entry[RELEASE_FILE_PATTERN], re.MULTILINE).finditer(text))


def _versions_found(rel: str, text: str, entry: dict) -> list[str]:
    """-> the version of each match; Blocked unless the match count is the entry's count and every version is X.Y.Z."""
    found = [m.group(RELEASE_VERSION_GROUP) for m in _matches(text, entry)]
    if len(found) != entry[RELEASE_FILE_COUNT]:
        raise pr_base.Blocked(f"version file {rel}: pattern matched {found} ({len(found)}), expected count {entry[RELEASE_FILE_COUNT]}")
    for version in found:
        _check_semver(version)
    return found


def current(repo, cfg, ref: str | None = None) -> str:
    """-> the X.Y.Z every version file holds (working tree, or at REF); Blocked when an entry fails or the entries disagree."""
    per_file = {}
    for entry in _entries(cfg):
        rel = entry[RELEASE_FILE_PATH]
        per_file[rel] = _versions_found(rel, _read(repo, rel, ref), entry)
    distinct = {v for versions in per_file.values() for v in versions}
    if len(distinct) != 1:
        raise pr_base.Blocked(f"version files disagree: {per_file}")
    return distinct.pop()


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
    raise pr_base.Blocked(f"version file {rel}: expected {count} match(es) of {old}, found {found}")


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
        raise pr_base.Blocked(f"version file {rel}: write failed ({err})") from err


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
        raise pr_base.Blocked(f"version files do not read {new} after the set")
    return [rel for rel, _ in edits]
