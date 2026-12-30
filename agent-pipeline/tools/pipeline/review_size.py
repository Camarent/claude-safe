"""The size of a change for the session that reads it: its changed lines, without the files the project or git marks as generated."""

import subprocess
from collections.abc import Iterator

from . import gitx
from .configuration import project
from .configuration.publish import REGENERATE_KEY
from .configuration.turn_limits import GENERATED_ATTRIBUTE
from .generated import generated_among, marker


def _rows(repo: str, spec: str) -> Iterator[tuple[str, int]]:
    """(path, added plus deleted lines) of each file in the diff SPEC. A file git shows no text diff for (binary, or `-diff` in .gitattributes) has none."""
    fields = iter(gitx.try_text(repo, "diff", "-M", "--numstat", "-z", spec).split("\0"))
    for field in fields:
        added, _, rest = field.partition("\t")
        deleted, _, path = rest.partition("\t")
        if added and not path:  # a renamed file: its old and its new path follow
            next(fields, "")
            path = next(fields, "")
        if added.isdigit() and deleted.isdigit():
            yield path, int(added) + int(deleted)


def _attributed(repo: str, paths: list[str]) -> set[str]:
    """-> the PATHS that .gitattributes marks with GENERATED_ATTRIBUTE."""
    try:
        done = gitx.run(repo, "check-attr", "--stdin", "-z", GENERATED_ATTRIBUTE, stdin_text="".join(f"{path}\0" for path in paths))
    except (OSError, subprocess.SubprocessError):
        return set()
    fields = done.stdout.split("\0")
    return {path for path, value in zip(fields[::3], fields[2::3], strict=False) if value in ("set", "true")}


def changed_lines(workspace: str, repo: str, spec: str) -> int:
    """-> the added and deleted lines of the diff SPEC (`base...head`) in REPO of the project at WORKSPACE; 0 when git cannot make it. Left out: a file with
    the generated attribute, one whose header has the project's `generated_marker` (read in the checkout), and one under a `regenerate_after_merge` path."""
    rows = dict(_rows(repo, spec))
    if not rows:
        return 0
    made = [path.rstrip("/") for row in project(workspace)[REGENERATE_KEY] for path in row["paths"]]
    skip = _attributed(repo, list(rows)) | set(generated_among(repo, rows, marker(workspace)))
    return sum(n for path, n in rows.items() if path not in skip and not any(path == m or path.startswith(f"{m}/") for m in made))
