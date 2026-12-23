"""Field lines of a task file (`Goal:`, `Done:`, `Test:`, `Outputs:`...): a field counts only at the start of a line and outside fenced code blocks, so prose or a code sample that quotes `Done:` is never read as a field."""

import os
import re

from .configuration import ORIGIN_FIX_PLAN, ORIGIN_HEADER, TASK_FILE_RE
from .configuration.planning import COVERS_E2E, COVERS_FIELD, COVERS_NONE, COVERS_VALUES, E2E_DONE_RE
from .util import read_text, write_text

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


CRITERION_RE = re.compile(r"^C\d+:")  # a criterion line under a field block: a field-like line that stays in the block
FIELD_RE = re.compile(r"^[A-Za-z][\w ]*:")  # any other field line ends a field block
TURNS_RE = re.compile(r"^turns <=")  # the turns field ends a field block


def field_block(text, name) -> list[str]:
    """-> the lines of every `NAME:` block of TEXT, outside fences: the NAME line's value, then its continuation lines up to a blank line, the turns field or the next field line. A `C1:` / `C2:` criterion line stays in the block."""
    head = re.compile(rf"^{re.escape(name)}:")
    out, on = [], False
    for line in _outside_fences(text).splitlines():
        if head.match(line):
            on = True
            out.append(line[len(name) + 1 :])
        elif not on:
            continue
        elif not line.strip() or TURNS_RE.match(line) or (FIELD_RE.match(line) and not CRITERION_RE.match(line)):
            on = False
        else:
            out.append(line)
    return out


def done_block(text) -> list[str]:
    """-> the lines of every Done block of TEXT, outside fences (see field_block)."""
    return field_block(text, "Done")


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


def _counted_ents(texts, ents, skip_fix):
    """-> ENTS without, when SKIP_FIX, the tasks whose text has an `Audit-fix: yes` header."""
    if skip_fix:
        ents = [e for e in ents if not _is_audit_fix(texts[e["id"]])]
    return ents


def covers(text) -> set[str] | None:
    """-> the set of Covers values of TEXT's `Covers:` header lines (outside fences; comma separated), or None when the header is absent, empty, names a value outside COVERS_VALUES, or mixes `none` with another value. `none` alone gives an empty set. Never raises."""
    values = field(text, COVERS_FIELD)
    if not values:
        return None
    tokens = [tok.strip() for value in values for tok in value.split(",")]
    if any(tok not in COVERS_VALUES for tok in tokens):
        return None
    if COVERS_NONE in tokens:
        return set() if set(tokens) == {COVERS_NONE} else None
    return set(tokens)


def declared(text, value) -> bool | None:
    """-> True when the Covers header of TEXT names VALUE, False when it names other values, None when covers(TEXT) is None (the reader then reads prose)."""
    names = covers(text)
    if names is None:
        return None
    return value in names


def e2e_task(text) -> bool:
    """-> the Covers e2e fact of TEXT when its header decides (declared), else True when a Done line of TEXT matches E2E_DONE_RE."""
    decided = declared(text, COVERS_E2E)
    if decided is not None:
        return decided
    return bool(_E2E_RE.search(" ".join(value for _, value in lines(text, "Done"))))


def has_e2e_task(stage_dir, ents, skip_fix=False) -> bool:
    """-> True when a task of ENTS, in any wave, is an e2e task (e2e_task). ENTS are dicts with `id` and `wave`; their task files sit in STAGE_DIR. SKIP_FIX ignores every task whose file has an `Audit-fix: yes` header line. An audit fix task never counts as the e2e task."""
    texts = {e["id"]: read_text(os.path.join(stage_dir, e["id"] + ".md")) for e in ents}
    ents = _counted_ents(texts, ents, skip_fix)
    return any(e2e_task(texts[e["id"]]) for e in ents)


def task_ids(stage_dir) -> list:
    """-> the sorted ids (file names without .md) of the task files of STAGE_DIR; [] when the folder is missing."""
    if not os.path.isdir(stage_dir):
        return []
    return sorted(name[: -len(".md")] for name in os.listdir(stage_dir) if re.fullmatch(TASK_FILE_RE, name))


ORIGIN_LINE = f"{ORIGIN_HEADER}: {ORIGIN_FIX_PLAN}"  # header a fix-plan round writes into each task file it adds


def has_fix_origin(text) -> bool:
    """-> True when TEXT has the header line `Origin: fix-plan` outside its fenced code blocks (the one predicate both the writer and the fix task reader use)."""
    return any(v == ORIGIN_FIX_PLAN for _, v in lines(text, ORIGIN_HEADER))


def mark_fix_origin(stage_dir, known) -> list:
    """Add the header ORIGIN_LINE after the title line (the first line, when it starts with `#`) of every task file of STAGE_DIR whose id is not in KNOWN. A file that already has the header is left alone, and so is a file in KNOWN. -> the ids written."""
    written = []
    for tid in task_ids(stage_dir):
        if tid in known:
            continue
        path = os.path.join(stage_dir, tid + ".md")
        text = read_text(path)
        if has_fix_origin(text):
            continue
        lines_ = text.splitlines(keepends=True)
        at = 1 if lines_ and lines_[0].startswith("#") else 0
        if at and not lines_[0].endswith("\n"):
            lines_[0] += "\n"
        lines_.insert(at, ORIGIN_LINE + "\n")
        write_text(path, "".join(lines_))
        written.append(tid)
    return written
