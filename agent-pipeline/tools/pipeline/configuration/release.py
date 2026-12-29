"""Validation of the `release` setting (the opt-in release step after a squash-merge): version files, tag pattern, commit-type levels."""

import re

from .backlog_loop import BACKLOG_BATCH_PREFIX
from .errors import ConfigError
from .publish import escapes_project

RELEASE_KEY = "release"  # the PROJECT_DEFAULTS key: the opt-in release section (None = no release step)
RELEASE_SCRIPT_KEY = "release_script"  # the older release hook; a project with it set is released through it
RELEASE_VERSION_FILES, RELEASE_TAG_PATTERN, RELEASE_TYPES, RELEASE_EXTRA_WORKFLOW, RELEASE_HOST_TEMPLATE = (
    "version_files",
    "tag_pattern",
    "types",
    "extra_workflow",
    "host_template",
)  # keys of the section
RELEASE_DEFAULT_HOST_TEMPLATE = ""  # host_template default: no glob, the new-key rule is off
RELEASE_FILE_PATH, RELEASE_FILE_PATTERN, RELEASE_FILE_COUNT = "path", "pattern", "count"  # keys of one version_files entry
RELEASE_VERSION_GROUP = "version"  # the one named group a version_files pattern must hold
RELEASE_VERSION_PLACEHOLDER = "{version}"  # placeholder in tag_pattern, replaced by the version X.Y.Z
RELEASE_DEFAULT_TAG_PATTERN = "v{version}"  # tag of a release_script project, and the default tag_pattern
RELEASE_DEFAULT_TYPES = {
    "feat": "minor",
    "fix": "patch",
    "perf": "patch",
    "chore": "patch",
}  # commit type -> level; any other type (docs, test, ...) = no release
RELEASE_LEVELS = ("patch", "minor", "major")  # the bump levels, lowest first
RELEASE_BREAKING_NOTE = "BREAKING CHANGE"  # a title containing this = major
RELEASE_DEFAULT_COUNT = 1  # matches a version file must hold when `count` is not given
CHANGELOG_EMPTY_SECTION_LINES = 2  # a changelog section with no bullet: its heading line and the blank line after it
RELEASE_WORKFLOW_DIR = ".github/workflows"  # where `extra_workflow` names a file (prepare_checks.release_problems checks it)
PR_TITLE_LINE_RE = re.compile(r"(?im)^pr-title:\s*(?P<type>[a-z]+)")  # the `pr-title:` line of a stage TASKS.md; group `type` = the commit type
PR_TITLE_TEXT_RE = re.compile(
    r"(?im)^pr-title:[ \t]*(?P<title>.+?)[ \t]*$"
)  # every `pr-title:` line of a task list; group `title` = the whole title (the CHANGELOG text source)
PHASE_DIR = "phases"  # the folder of a feature's phases: stage FEATURE/phases/NN
PHASE_SEGMENT = f"/{PHASE_DIR}/"  # the part of a stage name that marks a phase stage
# batch-internal names a CHANGELOG text must not show (release_changelog._clean removes them,
# then the feature and stage folder names)
CHANGELOG_INTERNAL_RES = (
    re.compile(rf"\b{re.escape(BACKLOG_BATCH_PREFIX)}-[\w-]+"),  # a backlog batch folder name
    re.compile(r"\blater-clear-\d+\b"),  # a later.md clear folder name
    re.compile(r"\btask-\d+\b"),  # a task id
    re.compile(r"\(\s*L\d+\s*\)"),  # a backlog entry id in brackets, e.g. (L12); a bare L2 is an ordinary word
    re.compile(r"\(\s*\)"),  # brackets left empty once a name is removed
)
RELEASE_BRIEF_LINE_RE = re.compile(r"(?im)^\s*release:\s*(?:minor|major)\b")  # a request copy line that names the bump level of the stage

# `type(scope)!: description`: the type is lowercase letters, the scope and the `!` are optional, the description is not empty.
_CONVENTIONAL_TITLE_RE = re.compile(r"^(?P<type>[a-z]+)(?:\([^()]*\))?(?P<major>!)?: \S")

_SECTION_BAD = (
    "pipeline.json: `release` must be an object: "
    '{"version_files": [{"path": "<file>", "pattern": "<regex with one (?P<version>X.Y.Z) group>", "count": 1}], '
    '"tag_pattern": "v{version}", "types": {"feat": "minor"}, "extra_workflow": "<workflow file>"}'
)


def release_enabled(cfg) -> bool:
    """True when the project has a `release_script` or a `release` section: the release steps run for it."""
    return bool(cfg.get(RELEASE_SCRIPT_KEY)) or cfg.get(RELEASE_KEY) is not None


def _check_version_file(entry, index: int) -> dict:
    """-> the validated version_files entry (path, pattern, count); ConfigError naming the bad key otherwise."""
    where = f"pipeline.json: `release.{RELEASE_VERSION_FILES}[{index}]`"
    if not isinstance(entry, dict) or not isinstance(entry.get(RELEASE_FILE_PATH), str) or not entry[RELEASE_FILE_PATH]:
        raise ConfigError(f"{where} needs a non-empty `{RELEASE_FILE_PATH}` (a repo-relative file)")
    path = entry[RELEASE_FILE_PATH]
    if escapes_project(path):
        raise ConfigError(f"{where}: `{RELEASE_FILE_PATH}` {path!r} must be a relative path inside the project (no leading / and no ..)")
    pattern = entry.get(RELEASE_FILE_PATTERN)
    if not isinstance(pattern, str):
        raise ConfigError(f"{where} needs a `{RELEASE_FILE_PATTERN}` string with one named group (?P<{RELEASE_VERSION_GROUP}>X.Y.Z)")
    try:
        compiled = re.compile(pattern)
    except re.error as err:
        raise ConfigError(f"{where}: `{RELEASE_FILE_PATTERN}` {pattern!r} does not compile ({err})") from err
    if list(compiled.groupindex) != [RELEASE_VERSION_GROUP]:
        raise ConfigError(f"{where}: `{RELEASE_FILE_PATTERN}` {pattern!r} must have exactly one named group, (?P<{RELEASE_VERSION_GROUP}>...)")
    count = entry.get(RELEASE_FILE_COUNT, RELEASE_DEFAULT_COUNT)
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ConfigError(f"{where}: `{RELEASE_FILE_COUNT}` must be an integer >= 1, got {count!r}")
    return {RELEASE_FILE_PATH: path, RELEASE_FILE_PATTERN: pattern, RELEASE_FILE_COUNT: count}


def _check_types(raw) -> dict:
    """-> {commit type: level} from the `types` map; ConfigError for a non-object or a level outside RELEASE_LEVELS."""
    if not isinstance(raw, dict):
        raise ConfigError(f"pipeline.json: `release.{RELEASE_TYPES}` must map a commit type to one of {RELEASE_LEVELS}")
    for commit_type, level in raw.items():
        if level not in RELEASE_LEVELS:
            raise ConfigError(f"pipeline.json: `release.{RELEASE_TYPES}`: level {level!r} for {commit_type!r} must be one of {RELEASE_LEVELS}")
    return dict(raw)


def release_entries(cfg) -> dict | None:
    """-> the `release` section with defaults filled: {version_files, tag_pattern, types, extra_workflow, host_template}; None when absent.

    ConfigError names the bad key: version_files missing, empty or malformed, a pattern without exactly one (?P<version>) group,
    count < 1, a tag_pattern without {version}, a types level outside RELEASE_LEVELS, a non-string extra_workflow.
    """
    raw = cfg.get(RELEASE_KEY)
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ConfigError(_SECTION_BAD)
    files = raw.get(RELEASE_VERSION_FILES)
    if not isinstance(files, list) or not files:
        raise ConfigError(f"pipeline.json: `release.{RELEASE_VERSION_FILES}` must be a non-empty list of {{path, pattern, count}} objects")
    tag_pattern = raw.get(RELEASE_TAG_PATTERN, RELEASE_DEFAULT_TAG_PATTERN)
    if not isinstance(tag_pattern, str) or RELEASE_VERSION_PLACEHOLDER not in tag_pattern:
        raise ConfigError(f"pipeline.json: `release.{RELEASE_TAG_PATTERN}` must be a string containing {RELEASE_VERSION_PLACEHOLDER}, got {tag_pattern!r}")
    extra_workflow = raw.get(RELEASE_EXTRA_WORKFLOW, "")
    if not isinstance(extra_workflow, str):
        raise ConfigError(f"pipeline.json: `release.{RELEASE_EXTRA_WORKFLOW}` must be a workflow file name string, got {extra_workflow!r}")
    types = _check_types(raw.get(RELEASE_TYPES, RELEASE_DEFAULT_TYPES))
    host_template = raw.get(RELEASE_HOST_TEMPLATE, RELEASE_DEFAULT_HOST_TEMPLATE)
    if not isinstance(host_template, str) or escapes_project(host_template):
        raise ConfigError(f"pipeline.json: `release.{RELEASE_HOST_TEMPLATE}` must be a glob inside the project, got {host_template!r}")
    return {
        RELEASE_VERSION_FILES: [_check_version_file(entry, i) for i, entry in enumerate(files)],
        RELEASE_TAG_PATTERN: tag_pattern,
        RELEASE_TYPES: types,
        RELEASE_EXTRA_WORKFLOW: extra_workflow,
        RELEASE_HOST_TEMPLATE: host_template,
    }


def tag_name(cfg, ver: str) -> str:
    """-> the git tag of version VER: the section's tag_pattern with {version} replaced; `v{version}` when there is no section."""
    entries = release_entries(cfg)
    pattern = entries[RELEASE_TAG_PATTERN] if entries else RELEASE_DEFAULT_TAG_PATTERN
    return pattern.replace(RELEASE_VERSION_PLACEHOLDER, ver)


def title_level(cfg, title: str) -> str | None:
    """-> the bump level ('patch', 'minor', 'major') a PR title asks for, or None (no release).

    Only a conventional title (`type(scope)!: description`) gives a level: a `!` after the type or a BREAKING CHANGE note in the
    title = major; otherwise the type's level from `types`. Docs and other types not in `types`, and any non-conventional title, = None.
    None too when the project has no release section.
    """
    entries = release_entries(cfg)
    if entries is None:
        return None
    match = _CONVENTIONAL_TITLE_RE.match(title)
    if not match:
        return None
    if match.group("major") or RELEASE_BREAKING_NOTE in title:
        return "major"
    return entries[RELEASE_TYPES].get(match.group("type"))
