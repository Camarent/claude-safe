"""leadparts: pieces of code context from `lp nav`, any language. Shared by plan_context (planner and auditors) and pipeline/briefs_leads (briefs)."""

import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # -I drops the script dir
from codenames import code_name, hit_file
from pipeline.configuration import CODE_MARK_MAX_CHARS, CODE_MARK_MIN_CHARS, OUTLINE_FIELDS, OUTLINE_IN, VALUE_KINDS

from search.lpcall import lp


def is_test(path):
    """True for a test file: `test_*`, `*_test.*`, `*.test.*`, `*.spec.*` by basename, or a file below tests/ or __tests__/ (not a substring match: latest.py is no test)."""
    p = path.lower()
    b = os.path.basename(p)
    return b.startswith("test_") or "_test." in b or ".test." in b or ".spec." in b or "/tests/" in "/" + p or "/__tests__/" in "/" + p


def marked_names(text, limit=10):
    """Identifiers the text marks as code with backticks, in order, no repeats."""
    names = []
    for tok in text.split("`")[1::2]:
        n = code_name(tok) if CODE_MARK_MIN_CHARS <= len(tok) <= CODE_MARK_MAX_CHARS else None
        if n and n not in names:
            names.append(n)
    return names[:limit]


def symbol_lines(repo, text, limit=10):
    """`- `name`: where it is defined` for every marked name `lp nav symbols` knows."""
    out = []
    for n in marked_names(text, limit):
        r = [x for x in lp(repo, "nav", "symbols", n).splitlines() if x.strip() and x.strip() != "(none)"]
        if r:
            out.append(f"- `{n}`: " + "; ".join(r[:3]))
    return out


IMPORT_KIND = "unknown"  # what the symbol search calls a name that a file only imports


def _defines(row, name):
    """True when the symbol hit ROW (`path:line  kind scope::name`) defines NAME itself: no import, no longer name that holds it."""
    parts = row.split()
    return len(parts) == SYMBOL_FIELDS and parts[1] != IMPORT_KIND and code_name(parts[2]) == name


def definition_lines(repo, text, limit=10):
    """`- `name`: path:line  kind name` for every marked name that is defined in the repo, at most three places each."""
    out = []
    for n in marked_names(text, limit):
        hits = [row.strip() for row in lp(repo, "nav", "symbols", n).splitlines() if _defines(row, n)]
        if hits:
            out.append(f"- `{n}`: " + "; ".join(hits[:3]))
    return out


SYMBOL_FIELDS = 3  # of a symbol hit: place, kind, name
DEF_KINDS = {"function", "method", "class", "struct", "enum", "interface", "trait", "module", "namespace", "type", "constructor", "impl"}


GO_RECEIVER_RE = re.compile(r"^\([^()]*\)\.")  # `(*Store).Load`


def _outline_rows(lines):
    """`lp nav outline` lines `LINE:COL  kind name[OUTLINE_IN container]` -> [(line, kind, name without its Go receiver, at the top of the file)]."""
    out = []
    for x in lines:
        row, inside, _ = x.partition(OUTLINE_IN)
        parts = row.split(None, 2)
        if len(parts) == OUTLINE_FIELDS and parts[0].partition(":")[0].isdigit():
            out.append((int(parts[0].partition(":")[0]), parts[1], GO_RECEIVER_RE.sub("", parts[2].strip()), not inside))
    return out


def parse_outline(lines):
    """`lp nav outline` lines -> [(line, kind, name)]; anything that does not parse is skipped."""
    return [row[:3] for row in _outline_rows(lines)]


def definitions(outline, only=None, values=False):
    """[(line, name)] of real definitions: no locals, properties, anonymous or callback entries; `only(line)` narrows to some lines.
    VALUES: then the variables and constants at the top of the file (`export const load = () => ...` is one; below the top they are locals), so that a
    limit drops them first."""
    seen: set[str] = set()
    out: list[tuple[int, str]] = []
    tail: list[tuple[int, str]] = []
    for ln, kind, name, top in _outline_rows(outline):
        known = kind in DEF_KINDS or (values and top and kind in VALUE_KINDS)
        if known and "(" not in name and "<" not in name and "callback" not in name and name not in seen and (only is None or only(ln)):
            seen.add(name)
            (out if kind in DEF_KINDS else tail).append((ln, name))
    return out + tail


def outline_lines(repo, files, limit=12, values=False):
    """One packed line per existing file: `path: name@line name@line ...` (definitions only, see there for VALUES). Directories, globs and unknown files are
    skipped."""
    out = []
    for f in files:
        if not os.path.isfile(os.path.join(repo, f)):
            continue
        d = definitions(lp(repo, "nav", "outline", f).splitlines(), values=values)
        if d:
            out.append(f"{f}: " + " ".join(f"{n}@{ln}" for ln, n in d[:limit]) + (f" +{len(d) - limit}" if len(d) > limit else ""))
    return out


def uses_of(repo, f, sym):
    """-> (files that use `sym` besides `f`, word_search_only). Exact refs when the language server knows the symbol, else a word search (flagged)."""
    raw = [r for r in lp(repo, "nav", "refs", f, sym).splitlines() if r.strip()]
    text = any("word-match" in r for r in raw)
    used = [hit_file(r) for r in raw if not r.startswith("#") and r != "(none)" and hit_file(r) and not r.startswith(f + ":")]
    return list(dict.fromkeys(used)), text
