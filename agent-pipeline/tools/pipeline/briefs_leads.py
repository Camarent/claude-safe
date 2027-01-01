"""Code places for the briefs. The code map of a first dev brief: the definitions of its predicted files and of the names its task text marks. The leads of a
fix-plan brief and of `cs-orch leads`: the answer pack of a code search on free text."""

import hashlib
import os
import re
import sys
from pathlib import Path

from .code_pack import code_pack
from .configuration import (
    ENV_NO_LEADS,
    WORK_DIR,
)
from .configuration.handoff import CODE_MAP_CHARS, CODE_MAP_FILE_NAMES, CODE_MAP_HEAD, CODE_MAP_MARKED_NAMES
from .plan_files import paths_in
from .util import TOOLS, swallowed, work_path, write_text

LEADS_HEAD = " Code this points at, from `lp find` (candidates: about one listed file in eight is one the fix edits; ask `lp nav` or `lp find` for the rest):"


def code_map(d, text) -> str:
    """-> the brief text with the definitions of every predicted file of task TEXT and the place of each name it marks with backticks, as far as it fits;
    no model and no free-text search. "" when there is none. Never raises."""
    if os.environ.get(ENV_NO_LEADS):  # tests
        return ""
    try:
        sys.path.insert(0, TOOLS)
        from search.leadparts import definition_lines, outline_lines

        rows = definition_lines(d, text, CODE_MAP_MARKED_NAMES) + outline_lines(d, paths_in(text), CODE_MAP_FILE_NAMES, values=True)
    except Exception as ex:  # noqa: BLE001  # KEEP: best-effort map; swallowed() logs it and the brief goes on without it
        swallowed("steps.code_map", ex)
        return ""
    kept: list[str] = []
    for row in rows:
        if sum(map(len, kept)) + len(row) <= CODE_MAP_CHARS:
            kept.append(row)
    return "\n".join(["", CODE_MAP_HEAD, *kept, ""]) if kept else ""


def drop_stale_leads(cache, stamp, digest) -> None:
    """Delete the cached leads when the stamp holds another text digest."""
    if os.path.exists(cache) and os.path.exists(stamp) and Path(stamp).read_text(encoding="utf-8").strip() != digest:
        # the text changed (a retry edited task-N.md): the cached leads are for the old text
        os.remove(cache)


def leads_for(a, key, text) -> str:
    """The answer pack of `lp find` for TEXT, cached in .work/<stage>/leads/leads-<key>.md, as the code part of a brief. Never blocks."""
    if os.environ.get(ENV_NO_LEADS):  # tests
        return ""
    d = getattr(a, "dir", ".")
    cache = work_path(os.path.join(d, WORK_DIR, a.stage), f"leads-{key}.md", create=True)
    stamp = work_path(os.path.join(d, WORK_DIR, a.stage), f"leads-{key}.hash", create=True)
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    drop_stale_leads(cache, stamp, digest)
    if os.path.exists(cache):
        out = Path(cache).read_text(encoding="utf-8").strip()
    else:
        out = code_pack(d, text, "--short")
        if out:  # an empty result (nothing found, search failed) is not cached: the next call searches again
            write_text(cache, out)
            write_text(stamp, digest)
    return f"{LEADS_HEAD}\n{out}\n" if out else ""


PATTERN_RE = re.compile(r"(?m)^Pattern:[ \t]*([^\s,:]+)")
