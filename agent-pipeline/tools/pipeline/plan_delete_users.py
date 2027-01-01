"""plan.py check, cross-task part: a task that deletes or renames a file F while a later-wave task still edits a test file or docs markdown that names F. `delete-split:` is an error: the deletion and the test or docs removal belong in one task. `delete-test:` is an error too: a task deletes a test file that the Test line of another task still runs."""

import os
import re

from . import plan_files as pf
from .plan_check_doc_links import links, removed_paths
from .plan_check_task_rules import TEST_FILE_RE
from .plan_files import PATH_FILE, paths_in
from .task_text import field_block
from .util import read_text

DELETE_SPLIT_KIND = "delete-split"
DELETE_TEST_KIND = "delete-test"
# a delete or rename verb and the paths right after it: only filler words, `and` and commas may stand between them
DELETE_OBJECTS_RE = re.compile(
    rf"\b(?:(?:delet|remov|renam)(?:e|es|ing)|drop(?:s|ping)?)\b(?P<objects>(?:[\s,]+(?:(?:the|both|old|stale|obsolete|whole|its|test|tests|file|files|module|and)\b(?![/.])|(?:{PATH_FILE})(?![\w/])))+)",
    re.IGNORECASE,
)
DELETED_RE = re.compile(
    rf"(?P<path>{PATH_FILE})\s+(?:(?:is|are|gets?|was|were|ha(?:s|ve) been|(?:must|shall|should|will) be)\s+(?:deleted|removed|renamed|dropped|gone)"
    r"|no longer exists?|do(?:es)? not exist)\b",
    re.IGNORECASE,
)
NEGATED_RE = re.compile(
    r"(?:\bnot|n't|\bnever|\bwithout|\bno)\s+(?:\w+\s+)?$", re.IGNORECASE
)  # the words before the verb: `do not delete`, `never again remove`
# `remove tests/test_a.py from the slow list`: an entry of a list goes, the file stays
FROM_LIST_RE = re.compile(
    r"\s+from\s+(?:\S+\s+){0,3}?(?:\w*lists?|lines?|config\w*|settings?|baseline|table|matrix|index|\S+\.(?:json|toml|ya?ml|ini|cfg|md|txt))\b", re.IGNORECASE
)
ABSENCE_RE = re.compile(r"!\s+(?:test\s+)?-[ef]\s+\S+|\[\s+!\s+-[ef]\s+\S+")  # `test ! -e FILE`: this command passes only when the file is gone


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


def deleted_tests(text) -> list[str]:
    """-> the test files the Goal or Done of a task TEXT deletes or renames, sorted: only a path that is the object of the verb
    (`delete the old tests/test_a.py`, `tests/test_a.py is removed`), so `remove a case from tests/test_a.py`,
    `do not delete tests/test_a.py` and `remove tests/test_a.py from the slow list` name none.
    A `test ! -e tests/test_a.py` in the Done line counts as a deletion too."""
    prose = " ".join(value for name in ("Goal", "Done") for value in field_block(text, name)).replace("`", "")
    verbs = [m for m in DELETE_OBJECTS_RE.finditer(prose) if not NEGATED_RE.search(prose[: m.start()]) and not FROM_LIST_RE.match(prose, m.end())]
    found = {path for m in verbs for path in re.findall(PATH_FILE, m.group("objects"))}
    found |= {m.group("path") for m in DELETED_RE.finditer(prose)}
    done = " ".join(field_block(text, "Done")).replace("`", "")
    found |= {path for m in ABSENCE_RE.finditer(done) for path in re.findall(PATH_FILE, m.group(0))}
    return sorted(p for p in found if TEST_FILE_RE.search(p))


def delete_test_problems(d, ents) -> list[str]:
    """-> one `delete-test:` error per (task X, other task Y, test file F) where X deletes or renames F and the Test line of Y names it.
    The order of X and Y does not matter: the merged test run repeats every Test line after both. A `test ! -e F` in the line is no use of F."""
    texts = {e["id"]: read_text(os.path.join(d, f"{e['id']}.md")) for e in ents}
    runs = {tid: ABSENCE_RE.sub("", " ".join(field_block(text, "Test"))) for tid, text in texts.items()}
    return [
        f"{DELETE_TEST_KIND}: {tid} deletes or renames {gone}, but the Test line of {other} runs it, and the merged test run repeats that line: "
        f"take {gone} out of the Test line of {other}, or move the deletion into {other}"
        for tid, text in texts.items()
        for gone in deleted_tests(text)
        for other, run in runs.items()
        if other != tid and (links(gone, run) or links(os.path.basename(gone), run))
    ]
