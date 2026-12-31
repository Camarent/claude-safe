"""The backlog entries the owner dropped: every task of the entry was skipped and left no work, so there is nothing to examine."""

from pathlib import Path

from .acceptance_skips import committed, reported_done, skip_note
from .audit_format import stage_work_branch
from .configuration import ORCH_LOG, PHASES_DIR, repo_dir
from .feature_entries import entries_of_text, feature_folder, folder_entries
from .plan_files import paths_in
from .task_text import task_ids
from .util import read_jsonl, read_text


def dropped_entries(a, cfg: dict) -> set[str]:
    """-> the ids of the entries of A's feature whose every task, in any phase, ends in a skip and left no work on the branch. An entry without a task, a
    skip that accepts finished work, and a task whose work git cannot rule out (it has no predicted path, or git fails) keep their entry."""
    feature = feature_folder(a.dir, a.stage)
    entries = folder_entries(feature)
    empty: dict[str, list[bool]] = {}
    for folder in (Path(feature), *sorted(Path(feature, PHASES_DIR).glob("*/"))):
        evs = read_jsonl(str(folder / ORCH_LOG))
        for tid in task_ids(str(folder)):
            text = read_text(str(folder / f"{tid}.md"))
            for entry in entries_of_text(entries, text):
                empty.setdefault(entry.id, []).append(_left_nothing(a, cfg, folder, evs, tid, text))
    return {entry_id for entry_id, tasks in empty.items() if all(tasks)}


def _left_nothing(a, cfg: dict, folder: Path, evs: list[dict], tid: str, text: str) -> bool:
    """-> True when task TID of FOLDER, with the file TEXT, was skipped and neither a report nor a commit holds work of it."""
    paths = frozenset(paths_in(text))
    if skip_note(evs, tid) is None or reported_done(evs, [tid]) or not paths:
        return False
    return not committed(folder, repo_dir(a.dir, cfg), stage_work_branch(a, cfg), evs, [tid], paths, release=cfg.get("branch_release") or "")
