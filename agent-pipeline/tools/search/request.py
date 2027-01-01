"""A long question (a feature request, the findings of an audit) as several short ones: one vector or one word query over the whole text finds only its
main subject. Lines that earlier requests of the project hold too are its standing rules, not its subject; the docs a request names hold its details."""

import glob
import os
import re
import sqlite3
from pathlib import Path

from pipeline.configuration import CONTEXT_SECTION_MIN_WORDS, LARGE_FILE_BYTES, REQUEST_FILE

from search.ask_index import words
from search.history import records_dir
from search.rank import any_word

MAX_PARTS = 40
CITED_PASSAGES = 10  # passages of the named docs that are searched for too
ITEM_RE = re.compile(r"(?:[-*+|]|\d+[.)]|#+)\s+")  # a list item, a table row or a heading
DOC_RE = re.compile(r"[\w.@/-]+\.md\b")


def parts(text) -> list[str]:
    """The list items, headings and paragraphs of TEXT, each on one line, without the ones of a few words."""
    out: list[str] = []
    fresh = True
    for line in text.splitlines():
        s = line.strip()
        item = ITEM_RE.match(s)
        if item or fresh:
            out.append(s[item.end() :] if item else s)
        elif s:
            out[-1] += " " + s
        fresh = not s or s.startswith("#")
    return [p for p in out if len(p.split()) >= CONTEXT_SECTION_MIN_WORDS]


def _key(part) -> str:
    return " ".join(part.lower().split())


def _read(path) -> str:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace") if os.path.getsize(path) < LARGE_FILE_BYTES else ""
    except OSError:  # named, but not there
        return ""


def _standing_rules(root, text) -> set[str]:
    """The parts of the earlier requests of ROOT's project. A copy of TEXT itself among them is no earlier request."""
    folder = records_dir(root)
    files = glob.glob(os.path.join(glob.escape(folder), "*", REQUEST_FILE)) if folder else []
    texts = (_read(f) for f in files)
    return {_key(p) for t in texts if t.strip() != text.strip() for p in parts(t)}


def _cited_passages(root, text) -> list[str]:
    """The parts of the docs TEXT names (relative to ROOT or to its project folder) that share the most telling words with TEXT."""
    folder = records_dir(root)
    bases = [root, *([os.path.dirname(folder)] if folder else [])]
    found = []
    for doc in dict.fromkeys(DOC_RE.findall(text)):
        path = next((p for p in (os.path.realpath(os.path.join(b, doc)) for b in bases) if os.path.isfile(p)), "")
        if any(path.startswith(os.path.realpath(b) + os.sep) for b in bases):
            found += parts(_read(path))
    con = sqlite3.connect(":memory:")
    try:
        con.execute("create virtual table passage using fts5(body, tokenize='porter unicode61')")
        con.executemany("insert into passage(rowid, body) values (?,?)", [(i, " ".join(words(p))) for i, p in enumerate(found)])
        rows = con.execute("select rowid from passage where passage match ? order by bm25(passage) limit ?", (any_word(words(text)), CITED_PASSAGES))
        return [found[i] for (i,) in rows]
    finally:
        con.close()


def questions(root, text) -> list[str]:
    """What to search for TEXT: the text itself, and for a text of several parts each part that is its own, then the matching passages of the docs it names."""
    own = list(dict.fromkeys(parts(text)))
    if len(own) <= 1:  # the text itself
        return [text]
    rules = _standing_rules(root, text)
    return [text, *[p for p in own if _key(p) not in rules][:MAX_PARTS], *_cited_passages(root, text)]
