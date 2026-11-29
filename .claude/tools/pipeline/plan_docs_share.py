"""Same-wave tasks must not write one docs file: plan_check's path rule (plan_files.wave_conflict) only sees Predicted paths, and two docs edits landed in one wave. A task's write set is the docs paths on its Predicted paths and Outputs fields; a Goal, Done or Test mention is a citation, not a write. An error (`docs-shared:`), checked per wave on those fields."""

import os
import re

from .task_text import field
from .util import read_text

DOCS_SHARED_PREFIX = "docs-shared: "
READ_ONLY_NAMES = {"CLAUDE.md"}  # files every task reads as context
READ_ONLY_DIRS = (".notes/", ".work/")  # run notes and task files: context, never a docs edit
TOKEN_RE = re.compile(r"[\w.\-/]+")


def _is_docs_path(tok) -> bool:
    # Read-only context (CLAUDE.md, run notes, the work folder) is cited freely; any other .md, bare or in a folder, is a doc a task may edit.
    if tok.rsplit("/", 1)[-1] in READ_ONLY_NAMES or tok.startswith(READ_ONLY_DIRS):
        return False
    return tok.startswith("docs/") or "/docs/" in tok or tok.endswith(".md")


def docs_written(text) -> set[str]:
    """-> the docs paths (a token under docs/ or ending .md; CLAUDE.md, .notes/ and .work/ paths are read-only context and exempt) on the Predicted paths and Outputs fields of a task file's TEXT."""
    lines = field(text, "Predicted paths") + field(text, "Outputs")
    toks = (t.rstrip(".") for line in lines for t in TOKEN_RE.findall(line))
    return {t for t in toks if _is_docs_path(t)}


def shared_docs_problems(d, ents) -> list[str]:
    """-> one `docs-shared:` error per docs file written by two tasks of one wave (their Predicted paths and Outputs fields). Tasks of different waves, or a docs file only one task writes, are not listed."""
    writes = {e["id"]: docs_written(read_text(os.path.join(d, f"{e['id']}.md"))) for e in ents}
    waves: dict = {}
    for e in ents:
        waves.setdefault(e["wave"], []).append(e)
    out = []
    for peers in waves.values():
        for i, x in enumerate(peers):
            for y in peers[i + 1 :]:
                for doc in sorted(writes[x["id"]] & writes[y["id"]]):
                    out.append(f"{DOCS_SHARED_PREFIX}{x['id']} and {y['id']} both write {doc} in wave {x['wave']}: move the shared doc to one later docs task")
    return out
