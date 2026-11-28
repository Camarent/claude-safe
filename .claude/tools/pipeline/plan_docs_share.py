"""Same-wave tasks must not cite one docs file: plan_check's path rule (plan_files.wave_conflict) only sees Predicted paths, so a docs file named in a Done or Test step slipped past it and two docs edits landed in one wave. An error (`docs-shared:`), checked on the whole text of each task file."""

import os
import re

from .util import read_text

DOCS_SHARED_PREFIX = "docs-shared: "
# A Do-not-touch line names files a task must leave alone: a mention there is not a citation.
DO_NOT_TOUCH_RE = re.compile(r"(?im)^[ \t]*[-*]?[ \t]*do[ -]not[ -]touch\b.*$")
READ_ONLY_NAMES = {"CLAUDE.md"}  # files every task reads as context
READ_ONLY_DIRS = (".notes/", ".work/")  # run notes and task files: context, never a docs edit
TOKEN_RE = re.compile(r"[\w.\-/]+")


def _is_docs_path(tok) -> bool:
    # Read-only context (CLAUDE.md, run notes, the work folder) is cited freely; any other .md, bare or in a folder, is a doc a task may edit.
    if tok.rsplit("/", 1)[-1] in READ_ONLY_NAMES or tok.startswith(READ_ONLY_DIRS):
        return False
    return tok.startswith("docs/") or "/docs/" in tok or tok.endswith(".md")


def docs_cited(text) -> set[str]:
    """-> the docs paths (a token under docs/ or ending .md; CLAUDE.md, .notes/ and .work/ paths are read-only context and exempt) named anywhere in a task file's text, except on Do-not-touch lines."""
    body = DO_NOT_TOUCH_RE.sub("", text)
    toks = (t.rstrip(".") for t in TOKEN_RE.findall(body))
    return {t for t in toks if _is_docs_path(t)}


def shared_docs_problems(d, ents) -> list[str]:
    """-> one `docs-shared:` error per docs file cited by two tasks of one wave (whole text of each task file: Goal, Done, Test, paths). Tasks of different waves, or a docs file only one task cites, are not listed."""
    cites = {e["id"]: docs_cited(read_text(os.path.join(d, f"{e['id']}.md"))) for e in ents}
    waves: dict = {}
    for e in ents:
        waves.setdefault(e["wave"], []).append(e)
    out = []
    for peers in waves.values():
        for i, x in enumerate(peers):
            for y in peers[i + 1 :]:
                for doc in sorted(cites[x["id"]] & cites[y["id"]]):
                    out.append(f"{DOCS_SHARED_PREFIX}{x['id']} and {y['id']} both cite {doc} in wave {x['wave']}: move the shared doc to one later docs task")
    return out
