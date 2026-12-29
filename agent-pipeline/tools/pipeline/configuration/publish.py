"""Validation of the `publish` setting (artifact republish entries)."""

import os

from .errors import ConfigError
from .layout import PUBLISH_BUILD, PUBLISH_CWD, PUBLISH_FILES, PUBLISH_KEY, PUBLISH_NO_CHAIN, PUBLISH_PAGE


def escapes_project(path):
    """True for an absolute path or one that climbs out with `..`."""
    return os.path.isabs(path) or ".." in os.path.normpath(path).split(os.sep)


def _check_publish_entry(e, files, bad):
    """Raise ConfigError BAD for a chained build, a malformed files map, or a cwd / published path that leaves the project."""
    if PUBLISH_NO_CHAIN in e[PUBLISH_BUILD] or not isinstance(files, dict) or not all(isinstance(v, str) for v in files.values()):
        raise ConfigError(bad)
    if escapes_project(str(e.get(PUBLISH_CWD) or ".")) or any(escapes_project(k) for k in files):
        raise ConfigError("pipeline.json: `publish` `cwd` and `files` keys must be relative paths inside the project (no leading / and no ..)")


def publish_entries(cfg) -> dict:
    """-> {url: {"cwd", "build", "page", "files"}} from cfg `publish` (validated; {} when absent). `cwd` defaults to ".", `files` to {}."""
    raw = cfg.get(PUBLISH_KEY) or {}
    bad = 'pipeline.json: `publish` must map an artifact URL to {"build": "<one command>", "page": "<file>", "cwd": "<dir>", "files": {"<published path>": "<file>"}}'
    if not isinstance(raw, dict):
        raise ConfigError(bad)
    out = {}
    for url, e in raw.items():
        if not isinstance(e, dict) or not isinstance(e.get(PUBLISH_BUILD), str) or not isinstance(e.get(PUBLISH_PAGE), str):
            raise ConfigError(bad)
        files = e.get(PUBLISH_FILES) or {}
        _check_publish_entry(e, files, bad)
        out[url] = {
            PUBLISH_CWD: str(e.get(PUBLISH_CWD) or "."),
            PUBLISH_BUILD: e[PUBLISH_BUILD],
            PUBLISH_PAGE: e[PUBLISH_PAGE],
            PUBLISH_FILES: dict(files),
        }
    return out


REGENERATE_KEY = "regenerate_after_merge"  # the PROJECT_DEFAULTS key above: generated files a wave merge regenerates and commits
# the publish, release and merge-step entries of PROJECT_DEFAULTS; defaults.py merges this dict in
__project_defaults__: dict = {
    PUBLISH_KEY: {},  # {artifact_url: {"cwd": dir below the project, "build": one command, "page": file below cwd, "files": {published_path: file below cwd}}}: the republish step rebuilds the page and publishes it in place; see publish_entries
    "regenerate_after_merge": [],  # rows [{"cmd", "paths"}]: after a wave merge each cmd runs once in the repo; only changes under its paths are committed; [] = nothing runs (merge_regen.py)
    "pin_manifest": "Cargo.toml",  # manifest file name whose `path =` dependency pins version-bump rewrites to the new version when the target crate uses `version.workspace`; empty = off
    "release_script": None,  # repo-relative script run by version-bump and release: `current [REF]` prints X.Y.Z, `set OLD NEW ENTRY` edits the version files and prints them; None = no release steps
    "release": None,  # opt-in release section {"version_files": [{"path", "pattern", "count"}], "tag_pattern", "types": {commit type: patch|minor|major}, "extra_workflow"}: a release after the squash-merge; None = no release (see release_entries)
}
