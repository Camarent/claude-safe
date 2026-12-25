"""Move the batch prompt notes of earlier runs into their feature's work folder: the notes file <feature>-prompt.md becomes WORK_DIR/<feature>/BACKLOG_BATCH_PROMPT_FILE, bytes unchanged."""

import os

from .configuration import BACKLOG_BATCH_PROMPT_FILE, SCOPE_NOTES_DIR, WORK_DIR

PROMPT_SUFFIX = "-prompt"  # the stem suffix of a prompt note: <feature>-prompt.md in the notes folder
PROMPT_NOTE_EXT = ".md"  # the extension of a prompt note
DUPLICATE_SUFFIX = "-notes"  # the stem suffix a moved prompt takes when the work folder already holds BACKLOG_BATCH_PROMPT_FILE


def _feature_of(rel: str) -> str:
    """-> the feature name of the prompt note `rel`: its stem without PROMPT_SUFFIX (may be invalid; is_prompt_note checks it)."""
    return os.path.splitext(rel)[0][: -len(PROMPT_SUFFIX)]


def is_prompt_note(rel: str) -> bool:
    """-> True when `rel`, a path relative to the notes folder, names a prompt note: a markdown file directly in that folder, named <feature>-prompt.md where the feature is a plain name (not empty, '.' or '..')."""
    stem, ext = os.path.splitext(rel)
    if os.path.dirname(rel) != "" or ext != PROMPT_NOTE_EXT or not stem.endswith(PROMPT_SUFFIX):
        return False
    feature = _feature_of(rel)
    return feature != "" and feature not in (os.curdir, os.pardir) and os.path.basename(feature) == feature


def is_prompt_note_path(rel: str | None) -> bool:
    """-> True when `rel`, a path relative to the project root, names a prompt note inside the notes folder. A falsy `rel` is False."""
    if not rel:
        return False
    return os.path.dirname(rel) == SCOPE_NOTES_DIR and is_prompt_note(os.path.basename(rel))


def _duplicate_name() -> str:
    """-> the name a prompt takes when the work folder already holds BACKLOG_BATCH_PROMPT_FILE: its stem plus DUPLICATE_SUFFIX."""
    stem, ext = os.path.splitext(BACKLOG_BATCH_PROMPT_FILE)
    return stem + DUPLICATE_SUFFIX + ext


def _move_note(src: str, work: str) -> str:
    """Move the prompt note `src` into the work folder `work` and -> one line: the old and new path, or why it stayed."""
    os.makedirs(work, exist_ok=True)
    dest = os.path.join(work, BACKLOG_BATCH_PROMPT_FILE)
    if os.path.exists(dest):
        dest = os.path.join(work, _duplicate_name())
        if os.path.exists(dest):
            return f"kept {src}: {work} already holds {BACKLOG_BATCH_PROMPT_FILE} and {_duplicate_name()}"
    os.replace(src, dest)
    return f"moved {src} -> {dest}"


def move_prompt_notes(project_dir: str, keep: str | None, queued: frozenset[str] = frozenset()) -> list[str]:
    """Move each prompt note of the project's notes folder into its feature's work folder, never the file `keep` (the prompt of the current run, relative paths read from the cwd) nor a note named in `queued` (repo-relative paths of open feature entries whose brief it is). Other notes stay. -> one line per moved or kept note; none when the notes folder is missing."""
    notes = os.path.join(project_dir, SCOPE_NOTES_DIR)
    if not os.path.isdir(notes):
        return []
    keep_path = os.path.realpath(keep) if keep else None
    queued_paths = {os.path.normpath(path) for path in queued}
    lines = []
    for rel in sorted(os.listdir(notes)):
        src = os.path.join(notes, rel)
        if not is_prompt_note(rel) or not os.path.isfile(src) or os.path.realpath(src) == keep_path:
            continue
        if os.path.normpath(os.path.join(SCOPE_NOTES_DIR, rel)) in queued_paths:
            lines.append(f"kept {src}: named by an open feature entry")
            continue
        work = os.path.join(project_dir, WORK_DIR, _feature_of(rel))
        lines.append(_move_note(src, work))
    return lines
