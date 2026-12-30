"""plan.py check, cross-task part: a task that deletes or renames a file F while a later-wave task still edits a test file or docs markdown that names F. `delete-split:` is an error: the deletion and the test or docs removal belong in one task. Not mounted in plan_check yet; the task that mounts it re-exports delete_split_problems."""

import os

from . import plan_files as pf
from .plan_check_doc_links import links, removed_paths
from .plan_check_task_rules import TEST_FILE_RE
from .plan_files import paths_in
from .util import read_text

DELETE_SPLIT_KIND = "delete-split"


def _is_test_or_doc(path) -> bool:
    return TEST_FILE_RE.search(path) is not None or path.endswith(".md")


def delete_split_problems(d, ents, repo) -> list[str]:
    """-> one `delete-split:` error per (task X, later-wave task Y, test-or-docs path P of Y, removed path F) where X deletes or renames F, Y is in a later wave, P names F in the repo text, and X does not list P in Predicted paths."""
    texts = {e["id"]: read_text(os.path.join(d, f"{e['id']}.md")) for e in ents}
    paths = {e["id"]: paths_in(texts[e["id"]]) for e in ents}
    depths = pf.depth_of(ents)
    out: list[str] = []
    for early in ents:
        removed = removed_paths(texts[early["id"]])
        if not removed:
            continue
        for late in ents:
            if depths[late["id"]] <= depths[early["id"]]:
                continue
            for path in paths[late["id"]]:
                if not _is_test_or_doc(path) or path in paths[early["id"]]:
                    continue
                late_text = read_text(os.path.join(repo, path))
                out.extend(
                    f"{DELETE_SPLIT_KIND}: {early['id']} deletes or renames {gone}, but {late['id']} (depth {depths[late['id']]}) "
                    f"edits {path}, which names {gone}; move the deletion and the {path} removal into one task"
                    for gone in sorted(removed)
                    if links(gone, late_text, path)
                )
    return out
