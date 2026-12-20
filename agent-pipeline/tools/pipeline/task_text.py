"""Field lines of a task file (`Goal:`, `Done:`, `Test:`, `Outputs:`...): a field counts only at the start of a line and outside fenced code blocks, so prose or a code sample that quotes `Done:` is never read as a field."""

import os
import re

from .configuration.planning import E2E_DONE_RE
from .util import read_text

_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
_E2E_RE = re.compile(E2E_DONE_RE)
TOKEN_RE = re.compile(r"[\w.\-/]+")  # a word of a Done or Test line; a path when plan_done_exist._is_path accepts it


def _outside_fences(text) -> str:
    """-> TEXT without its fenced code blocks (``` or ~~~; a block closes on a fence of the same character, at least as long as its opening run)."""
    kept = []
    fence = None
    for line in text.splitlines():
        if fence:
            close = re.match(rf"^ {{0,3}}({re.escape(fence[0])}+)\s*$", line)
            if close and len(close[1]) >= len(fence):
                fence = None
            continue
        if m := _FENCE_RE.match(line):
            fence = m[1]
            continue
        kept.append(line)
    return "\n".join(kept)


def field(text, name) -> list[str]:
    """-> the values of every `NAME:` field line of TEXT, in file order (the value is stripped; an empty field gives "")."""
    pat = re.compile(rf"^{re.escape(name)}:[ \t]*(.*?)[ \t]*$", re.M)
    return pat.findall(_outside_fences(text))


def lines(text, *names) -> list[tuple[str, str]]:
    """-> (NAME, value) for every field line of TEXT whose name is one of NAMES, in file order."""
    if not names:
        return []
    alt = "|".join(re.escape(n) for n in names)
    pat = re.compile(rf"^({alt}):[ \t]*(.*?)[ \t]*$", re.M)
    return [(m[1], m[2]) for m in pat.finditer(_outside_fences(text))]


def _raw_field(text, name) -> list[str]:
    """-> the values of every `NAME:` line of TEXT, fenced code blocks included (the read the generated rule always made)."""
    return re.findall(rf"^{re.escape(name)}:[ \t]*(.*?)[ \t]*$", text, re.M)


def done_tokens(text, fields, *, include_fences=False) -> list[str]:
    """-> the word tokens (TOKEN_RE) of the values of the FIELDS (task field names such as `Done`) of TEXT, in file order. Fenced code blocks are skipped unless INCLUDE_FENCES."""
    read = _raw_field if include_fences else field
    return [tok for name in fields for value in read(text, name) for tok in TOKEN_RE.findall(value)]


def _is_audit_fix(text) -> bool:
    """-> True when TEXT has an `Audit-fix: yes` header line."""
    return any(v.lower() == "yes" for _, v in lines(text, "Audit-fix"))


def _counted_ents(texts, ents, skip_fix, skip_ids):
    """-> ENTS without the recorded audit fix ids (SKIP_IDS) and, when SKIP_FIX, without the tasks whose text has an `Audit-fix: yes` header."""
    if skip_ids:
        ents = [e for e in ents if e["id"] not in skip_ids]
    if skip_fix:
        ents = [e for e in ents if not _is_audit_fix(texts[e["id"]])]
    return ents


def has_e2e_task(stage_dir, ents, skip_fix=False, skip_ids=()) -> bool:
    """-> True when a task of ENTS, in any wave, has a Done line matching E2E_DONE_RE. ENTS are dicts with `id` and `wave`; their task files sit in STAGE_DIR. SKIP_FIX ignores every task whose file has an `Audit-fix: yes` header line; SKIP_IDS ignores the recorded audit fix task ids. An audit fix task never counts as the e2e task."""
    texts = {e["id"]: read_text(os.path.join(stage_dir, e["id"] + ".md")) for e in ents}
    ents = _counted_ents(texts, ents, skip_fix, skip_ids)
    return any(_E2E_RE.search(" ".join(value for _, value in lines(texts[e["id"]], "Done"))) for e in ents)
