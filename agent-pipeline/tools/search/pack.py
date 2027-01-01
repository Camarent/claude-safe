"""The answer pack of `lp find`: for the best code files the definition that fits (signature and first lines), who uses it, its tests and its doc section;
then one line for each further code file, the test files, and the doc sections. Everything comes from the search index and the files;
uses are a word match, not a language server's answer."""

import os
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from codenames import hit_file

from search.ask_index import CODE_EXT, FUNC_KINDS
from search.chunks import leading_comment_start
from search.leadparts import is_test

DOC_EXT = ".md"
COMMON_NAME = 3  # a name with more definitions than this has no uses listed: nobody can tell whose they are
USE_CHUNKS = 60  # chunks that are looked at for the uses of one name
USES_SHOWN = 4
TESTS_SHOWN = 3
NAMES_SHOWN = 4  # definitions in the line of a file that gets no slice
LINE_CHARS = 160  # longest code line shown whole


@dataclass(frozen=True, slots=True)
class Size:
    """How much a pack may hold: characters, definitions with their code, lines of each, and files of each group."""

    chars: int
    slices: int
    slice_lines: int
    code: int
    tests: int
    docs: int


@dataclass(frozen=True, slots=True)
class Definition:
    name: str
    kind: str
    line: int


def _lines(root, path) -> list[str]:
    try:
        return Path(root, path).read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:  # removed since it was indexed: no lines to show
        return []


def is_code(path) -> bool:
    return os.path.splitext(path)[1].lower() in CODE_EXT


def _definitions(con, path) -> list[Definition]:
    """The functions, classes and the like of PATH, top to bottom."""
    rows = con.execute("select name, kind, line from symbols where path=? order by line", (path,))
    return [Definition(*r) for r in rows if r[1] in FUNC_KINDS]


def _definition_at(defs, start, stop) -> Definition | None:
    """The first definition that begins in lines START..STOP, else the one these lines lie in, else None (the head of a file)."""
    inside = next((d for d in defs if start <= d.line <= stop), None)
    return inside or next((d for d in reversed(defs) if d.line < start), None)


def uses(con, name, path, line) -> list[tuple[str, int]]:
    """[(path, line)] where NAME, defined at PATH:LINE, stands in other places: one per file, a line inside a definition before an import line."""
    if con.execute("select count(*) from symbols where name=?", (name,)).fetchone()[0] > COMMON_NAME:
        return []
    phrase = " ".join(re.findall(r"[^\W_]+", name))
    if not phrase:
        return []
    word = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)")
    found: dict[str, tuple[bool, int]] = {}  # (above every definition of its file, line)
    rows = con.execute(
        "select s.path, s.start, c.body, (select min(line) from symbols y where y.path = s.path) from chunks c join spans s on s.id = c.rowid "
        "where chunks match ? limit ?",
        (f'"{phrase}"', USE_CHUNKS),
    )
    for p, start, body, first in rows:
        if is_code(p):
            lines = enumerate(body.split("\n")[:-1], start)  # the last line holds the search words the index added
            places = [(n < (first or 0), n) for n, text in lines if word.search(text) and (p, n) != (path, line)]
            if places:
                found[p] = min([*places, found.get(p, places[0])])
    return [(p, n) for p, (_, n) in sorted(found.items(), key=lambda x: (x[1][0], x[0] != path))]


def _heading(root, path, line) -> str:
    """`PATH:LINE heading` of the doc section that holds LINE; above the first heading that one, without any heading only the place."""
    heads = [(n, text) for n, text in enumerate(_lines(root, path), 1) if text.startswith("#")]
    at, title = next((h for h in reversed(heads) if h[0] <= line), heads[0] if heads else (line, ""))
    return f"{path}:{at}  {title.strip('# ')[:LINE_CHARS]}".rstrip()


def _doc_of(con, root, name, docs) -> str:
    """The section that names NAME in the best of the ranked DOCS; "" when none of them does."""
    phrase = " ".join(re.findall(r"[^\W_]+", name))
    if not phrase or not docs:
        return ""
    rows = con.execute("select s.path, s.start, c.body from chunks c join spans s on s.id = c.rowid where chunks match ? order by s.id", (f'"{phrase}"',))
    found: dict[str, int] = {}
    for path, start, body in rows:
        if path in docs and path not in found:
            at = next((n for n, text in enumerate(body.split("\n")[:-1], start) if name in text), None)
            if at:
                found[path] = at
    best = min(found, key=docs.index, default=None)
    return _heading(root, best, found[best]) if best else ""


def _slice(lines, start, stop, count) -> list[str]:
    """Lines START..STOP, at most COUNT, numbered, without blank lines at the end."""
    stop = min(stop, start + count - 1, len(lines))
    while stop > start and not lines[stop - 1].strip():
        stop -= 1
    return [f"  {n}: {lines[n - 1][:LINE_CHARS]}" for n in range(start, stop + 1)]


def _around(con, root, path, found, docs) -> list[str]:
    """The lines under the code of the definition FOUND in PATH: who uses it, its tests, its doc section; each only when there is one."""
    used = uses(con, found.name, path, found.line)
    out = []
    for label, in_tests, shown in (("used in", False, USES_SHOWN), ("tests", True, TESTS_SHOWN)):
        places = [f"{p}:{n}" for p, n in used if is_test(p) == in_tests]
        if places:
            out.append(f"  {label}: " + ", ".join(places[:shown]) + (f" +{len(places) - shown}" if len(places) > shown else ""))
    if doc := _doc_of(con, root, found.name, docs) or _doc_of(con, root, os.path.basename(path), docs):
        out.append(f"  docs: {doc}")
    return out


def _code_block(con, root, hit, spans, lines_shown, docs) -> str | None:
    """The block of a code file, for the first of SPANS that lies in a definition; None when none does (the head of a file: imports and comments)."""
    defs, lines = _definitions(con, hit.path), _lines(root, hit.path)
    fits = ((d, s) for s in spans if (d := _definition_at(defs, *s)) and d.line <= len(lines))
    found, (start, stop) = next(fits, (None, (0, 0)))
    if found is None:
        return None
    first = max(leading_comment_start(lines, found.line), 1)
    if found.line < start:  # a later piece of a long definition: its signature, then the piece
        body = [*_slice(lines, found.line, found.line, 1), "  ...", *_slice(lines, start, stop, lines_shown - 2)]
        first = start
    else:
        body = _slice(lines, first, stop, lines_shown)
    return "\n".join([f"{hit.path}:{first}-{stop}  {found.kind} {found.name}", *body, *_around(con, root, hit.path, found, docs)])


def _file_line(con, hit, span) -> str:
    """One line for a file: the place that fits and the definitions there, else the first ones of the file."""
    defs = _definitions(con, hit.path)
    start, stop = span
    near = [d for d in defs if start <= d.line <= stop] or defs
    names = ", ".join(f"{d.name}@{d.line}" for d in near[:NAMES_SHOWN])
    return f"{hit.path}:{start}-{stop}" + (f"  {names}" if names else "")


def _spans(con, hit) -> list[tuple[int, int]]:
    """The line ranges of the chunks of HIT; for a file that fits only as a whole, its first chunk. Empty for an empty file."""
    got = [con.execute("select start, stop from spans where id=?", (i,)).fetchone() for i in hit.spans]
    return [s for s in got if s] or con.execute("select start, stop from spans where path=? order by start limit 1", (hit.path,)).fetchall()


def _test_lines(tests) -> list[str]:
    """One line per folder: `folder/: file, file`."""
    folders: dict[str, list[str]] = {}
    for p in tests:
        folders.setdefault(os.path.dirname(p) or ".", []).append(os.path.basename(p))
    return [f"  {d}/: {', '.join(names)}" for d, names in folders.items()]


def _code_parts(con, root, hits, size, docs) -> Iterator[str]:
    """SIZE.slices of the code files HITS with their code, then one line for each other one."""
    shown, others = 0, []
    for hit in hits:
        spans = _spans(con, hit)
        block = _code_block(con, root, hit, spans, size.slice_lines, docs) if shown < size.slices and is_code(hit.path) else None
        if block:
            shown += 1
            yield block
        else:
            others.append(_file_line(con, hit, spans[0]) if spans else f"{hit.path}:1  (named in the text; not in the search index)")
    if others:
        yield "more files:"
        yield from others


def blocks(con, root, hits, size) -> Iterator[str]:
    """The parts of the pack: the code files, the tests, the docs."""
    groups: dict[str, list] = {"code": [], "tests": [], "docs": []}
    for hit in hits:
        groups["docs" if hit.path.endswith(DOC_EXT) else "tests" if is_test(hit.path) else "code"].append(hit)
    yield from _code_parts(con, root, groups["code"][: size.code], size, [h.path for h in groups["docs"]])
    if groups["tests"]:
        yield "\n".join(["tests:", *_test_lines([h.path for h in groups["tests"][: size.tests]])])
    sections = [(h.path, spans[0][0]) for h in groups["docs"][: size.docs] if (spans := _spans(con, h))]
    if sections:
        yield "\n".join(["docs:", *("  " + _heading(root, path, line) for path, line in sections)])


def listed_files(text) -> list[str]:
    """Every file that the pack TEXT names, each once: the inverse of `pack`."""
    out: list[str | None] = []
    for line in text.splitlines():
        label, _, rest = line.strip().partition(": ")
        if label in ("used in", "tests", "docs"):
            out += [hit_file(place) for place in rest.split(", ")]
        elif label.endswith("/"):
            out += [os.path.normpath(label + name) for name in rest.split(", ")]
        elif not label.isdigit():  # a numbered line is code
            out.append(hit_file(line))
    return [p for p in dict.fromkeys(out) if p]


def pack(con, root, hits, size) -> str:
    """The parts of HITS that fit in SIZE.chars, each whole; a part that does not fit is left out."""
    out: list[str] = []
    room = size.chars
    for block in blocks(con, root, hits, size):
        if len(block) < room:
            out.append(block)
            room -= len(block) + 1
    return "\n".join(out)
