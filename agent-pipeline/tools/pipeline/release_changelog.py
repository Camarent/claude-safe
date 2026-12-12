"""CHANGELOG.md entry for a release (generic mode): a `## [X.Y.Z] - DATE` section built from the merged commit titles."""

import datetime
import re

from .configuration import PUBLIC_HOME_PREFIX, PUBLIC_ROOT_HOME_PREFIX

SECTION_HEADING = "## ["  # a version section starts with this; the new one goes above the first
TITLE_TYPE = re.compile(r"^(?P<type>[a-z]+)(\([^)]*\))?!?: (?P<text>.+)$")
RELEASE_COMMIT_TYPE = "chore(release)"
GROUPS = (("feat", "Added"), ("fix", "Fixed"))
OTHER_GROUP = "Changed"
SKIPPED_TYPES = ("chore", "build", "ci", "test")  # not user-facing; kept out of the notes


def _group(title: str) -> tuple[str, str] | None:
    """-> (group, text) for a title, or None for a title that is not release-note material (a chore, the release commit, or a title with a literal home path: the notes are public)."""
    m = TITLE_TYPE.match(title.strip())
    if not m or title.startswith(RELEASE_COMMIT_TYPE):
        return None
    if PUBLIC_HOME_PREFIX in title or PUBLIC_ROOT_HOME_PREFIX in title:
        return None
    kind = m["type"]
    for prefix, group in GROUPS:
        if kind == prefix:
            return group, m["text"]
    return None if kind in SKIPPED_TYPES else (OTHER_GROUP, m["text"])


def section(titles, version: str, today: datetime.date | None = None) -> str:
    """-> the `## [VERSION] - DATE` section for TITLES (commit subjects, newest first); a single bullet when none qualifies."""
    day = (today or datetime.date.today()).isoformat()
    buckets: dict[str, list[str]] = {}
    for title in titles:
        got = _group(title)
        if got:
            buckets.setdefault(got[0], []).append(got[1])
    order = [g for _, g in GROUPS] + [OTHER_GROUP]
    out = [f"## [{version}] - {day}", ""]
    for group in order:
        if buckets.get(group):
            out += [f"### {group}", ""] + [f"- {t}" for t in buckets[group]] + [""]
    if len(out) == 2:
        out += ["- Maintenance release.", ""]
    return "\n".join(out)


def insert(text: str, new_section: str, version: str) -> str | None:
    """-> TEXT with NEW_SECTION above the first version section; None when a section for VERSION is there already."""
    if re.search(rf"^## \[{re.escape(version)}\]", text, re.M):
        return None
    at = text.find("\n" + SECTION_HEADING)
    if at < 0:
        return text.rstrip("\n") + "\n\n" + new_section
    return text[: at + 1] + new_section + "\n" + text[at + 1 :]
