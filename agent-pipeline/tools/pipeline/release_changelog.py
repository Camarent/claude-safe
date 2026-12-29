"""CHANGELOG.md entry for a release (generic mode): a `## [X.Y.Z] - DATE` section built from the `pr-title:` texts of the released work."""

import datetime
import re

from .configuration import PUBLIC_HOME_PREFIX, PUBLIC_ROOT_HOME_PREFIX
from .configuration.release import CHANGELOG_EMPTY_SECTION_LINES, CHANGELOG_INTERNAL_RES

SECTION_HEADING = "## ["  # a version section starts with this; the new one goes above the first
TITLE_TYPE = re.compile(r"^(?P<type>[a-z]+)(\([^)]*\))?!?: (?P<text>.+)$")
RELEASE_COMMIT_TYPE = "chore(release)"
GROUPS = (("feat", "Added"), ("fix", "Fixed"))
OTHER_GROUP = "Changed"
SKIPPED_TYPES = ("chore", "build", "ci", "test")  # not user-facing; kept out of the notes


def _name_forms(names) -> tuple[re.Pattern, ...]:
    """-> the patterns of the NAMES in an internal form: a path `phases/NAME`, a tag `NAME:`, or `(NAME)`.

    A plain NAME in the text is an ordinary word (a feature `rate-limit` in `add rate-limit to the API`) and is kept."""
    out = []
    for n in names:
        q = re.escape(n)
        out.append(re.compile(rf"(?:[\w.-]+/)*phases/{q}\b"))
        out.append(re.compile(rf"(?<![\w-]){q}:"))
        out.append(re.compile(rf"\(\s*{q}\s*\)"))
    return tuple(out)


def _clean(text: str, names) -> str:
    """-> TEXT with the batch-internal names removed (CHANGELOG_INTERNAL_RES, then the NAMES in an internal form); "" when nothing is left."""
    for rx in (*CHANGELOG_INTERNAL_RES, *_name_forms(names)):
        text = rx.sub("", text)
    return " ".join(text.split())


def _usable(title: str, names) -> tuple[str, str] | None:
    """-> (type, text) of a title that may reach the public notes, else None.

    None: not a typed title, the release commit, a title with a literal home path (the notes are public),
    or no text left once the internal names are removed."""
    m = TITLE_TYPE.match(title.strip())
    if not m or title.startswith(RELEASE_COMMIT_TYPE):
        return None
    if PUBLIC_HOME_PREFIX in title or PUBLIC_ROOT_HOME_PREFIX in title:
        return None
    text = _clean(m["text"], names)
    return (m["type"], text) if text else None


def _group(title: str, names) -> tuple[str, str] | None:
    """-> (group, text) for a title, or None for a title that is not release-note material: not usable, or a skipped type."""
    got = _usable(title, names)
    if not got:
        return None
    kind, text = got
    for prefix, group in GROUPS:
        if kind == prefix:
            return group, text
    return None if kind in SKIPPED_TYPES else (OTHER_GROUP, text)


def has_text(titles, names=()) -> bool:
    """-> True when a title is usable for the notes (a skipped type counts: it gives the Maintenance line).

    False means the release has no changelog text: the release step blocks instead of guessing from commits."""
    return any(_usable(title, names) for title in titles)


def section(titles, version: str, today: datetime.date | None = None, names=()) -> str:
    """-> the `## [VERSION] - DATE` section for TITLES (pr-title texts, first seen first); each text once per group; a single bullet when none qualifies."""
    day = (today or datetime.date.today()).isoformat()
    buckets: dict[str, list[str]] = {}
    for title in titles:
        got = _group(title, names)
        if got:
            texts = buckets.setdefault(got[0], [])
            if got[1] not in texts:
                texts.append(got[1])
    order = [g for _, g in GROUPS] + [OTHER_GROUP]
    out = [f"## [{version}] - {day}", ""]
    for group in order:
        if buckets.get(group):
            out += [f"### {group}", ""] + [f"- {t}" for t in buckets[group]] + [""]
    if len(out) == CHANGELOG_EMPTY_SECTION_LINES:
        out += ["- Maintenance release.", ""]
    return "\n".join(out)


def has_section(text: str, version: str) -> bool:
    """-> True when TEXT already has a `## [VERSION]` section."""
    return re.search(rf"^## \[{re.escape(version)}\]", text, re.M) is not None


def insert(text: str, new_section: str, version: str) -> str | None:
    """-> TEXT with NEW_SECTION above the first version section; None when a section for VERSION is there already."""
    if has_section(text, version):
        return None
    at = text.find("\n" + SECTION_HEADING)
    if at < 0:
        return text.rstrip("\n") + "\n\n" + new_section
    return text[: at + 1] + new_section + "\n" + text[at + 1 :]
