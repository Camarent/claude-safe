"""One ranking of the files for a question, out of several: words of the code, meaning, words of the path, names of definitions, and what earlier tasks edited.
Each signal gives an ordered list; the lists are merged by reciprocal rank fusion, so no score of one signal is compared with a score of another."""

import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from pipeline.prompt_move import is_prompt_note_path

from search import history
from search.ask_index import SKIP_DIRS, nearest, words

CHUNKS = 200  # chunks one signal gives
FILE_CHUNKS = 3  # best chunks of a file that count for the file
CHUNK_K = 60  # fusion constant over chunks: a file with several good chunks beats one with a single better one
FILE_K = 20  # fusion constant over files: the top of a list counts clearly more than its tail
PATH_HITS = 60  # files the path signal gives
COMMON_NAME = 8  # definitions of one name that are looked at; with more, the name says little
SAME_NAME_FILES = 3  # a file name in the question that fits more files than this names none of them
MATCH_WORDS = 100  # words of one full-text query: the time of a query grows with them, and a long text repeats the words of its subject
WHOLE_TEXT_WEIGHT = 2.0  # of a text of several parts, beside 1 for each part

FILE_RE = re.compile(r"[\w.@/-]+")
LEAD_RE = re.compile(r"^(?:\.?/)+")
NAME_RE = re.compile(r"[A-Za-z_]\w{3,}")


@dataclass(frozen=True, slots=True)
class Hit:
    """A file and the chunks of it that fit the question, best first (none: only the file as a whole fits)."""

    path: str
    spans: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class Place:
    """Where is searched: the project folder, {chunk: its file}, and the time up to which earlier tasks are known."""

    root: str
    path_of: dict[int, str]
    before: float


def any_word(tokens) -> str:
    """Full-text query: any of TOKENS, of many the MATCH_WORDS most repeated ones."""
    return " OR ".join(f'"{t}"' for t, _ in Counter(tokens).most_common(MATCH_WORDS))


def code_names(text) -> list[str]:
    """The words of TEXT written the way code writes names: snake_case or camelCase."""
    return [t for t in dict.fromkeys(NAME_RE.findall(text)) if "_" in t.strip("_") or re.search(r"[a-z][A-Z]", t)]


def _on_disk(root, name) -> bool:
    """True for a file of ROOT that the index leaves out for its type (a workflow, a Dockerfile, SQL). A plain lower-case word is not taken for a file."""
    parts = name.split("/")
    looks_like_file = len(parts) > 1 or "." in name or name[:1].isupper()
    hidden = ".." in parts or not SKIP_DIRS.isdisjoint(parts) or is_prompt_note_path(name)
    return looks_like_file and not hidden and os.path.isfile(os.path.join(root, name))


def _named_files(root, question, files) -> list[str]:
    """The files that QUESTION names: of FILES by path, by the end of the path or by a file name that few files share; any other file of ROOT by its path."""
    by_name = defaultdict(list)
    for p in files:
        by_name[os.path.basename(p)].append(p)
    out: list[str] = []
    for token in dict.fromkeys(FILE_RE.findall(question)):
        name = LEAD_RE.sub("", token).rstrip(".")
        fits = [p for p in by_name.get(os.path.basename(name), []) if p == name or p.endswith("/" + name)]
        exact = [name] if name in fits else fits
        if not exact and _on_disk(root, name):
            exact = [name]
        if len(exact) <= SAME_NAME_FILES:
            out += exact
    return list(dict.fromkeys(out))


def _path_hits(con, match) -> list[str]:
    """Files whose path holds words of the question."""
    con.execute("create virtual table if not exists temp.path_words using fts5(path unindexed, body, tokenize='porter unicode61')")
    if not con.execute("select 1 from temp.path_words limit 1").fetchone():
        paths = con.execute("select path from files order by path").fetchall()
        con.executemany("insert into temp.path_words values (?,?)", [(p, " ".join(words(p))) for (p,) in paths])
    rows = con.execute("select path from temp.path_words where path_words match ? order by bm25(path_words), rowid limit ?", (match, PATH_HITS))
    return [p for (p,) in rows]


def _name_hits(con, names) -> list[int]:
    """Chunks that define one of NAMES."""
    out = []
    for n in names:
        rows = con.execute("select path, line from symbols where name=? limit ?", (n, COMMON_NAME)).fetchall()
        for path, line in rows:
            row = con.execute("select id from spans where path=? and start<=? and stop>=? limit 1", (path, line, line)).fetchone()
            out += [row[0]] if row else []
    return list(dict.fromkeys(out))


def _by_file(chunks, path_of) -> list[str]:
    """The files of the ranked CHUNKS, ordered by their best FILE_CHUNKS chunks."""
    parts = defaultdict(list)
    for r, i in enumerate(chunks):
        parts[path_of[i]].append(1 / (CHUNK_K + r))
    return sorted(parts, key=lambda p: -sum(parts[p][:FILE_CHUNKS]))


def fuse(lists, k=FILE_K) -> list:
    """Reciprocal rank fusion of [(weight, ranked items)]."""
    score: dict = defaultdict(float)
    for weight, items in lists:
        for r, x in enumerate(items):
            score[x] += weight / (k + r)
    return sorted(score, key=lambda x: -score[x])


def _rank(con, place, question, terms, by_meaning) -> list[Hit]:
    """The files that fit one QUESTION, best first. TERMS: (names, words) to look for too; BY_MEANING: the chunks closest to it."""
    path_of, (symbols, keywords) = place.path_of, terms
    names = list(dict.fromkeys([*symbols, *code_names(question)]))
    tokens = [*words(question), *(w for text in (*symbols, *keywords) for w in words(text))]
    files = dict.fromkeys(path_of.values())
    match = any_word(tokens)
    by_words = [r[0] for r in con.execute("select rowid from chunks where chunks match ? order by bm25(chunks) limit ?", (match, CHUNKS))] if match else []
    by_name = _name_hits(con, names)
    lists = [
        (1.0, _by_file(by_words, path_of)),
        (1.0, _by_file(by_meaning, path_of)),
        (1.0, _path_hits(con, match) if match else []),
        (1.0, list(dict.fromkeys(path_of[i] for i in by_name))),
        (1.0, [p for p in history.files_of_similar_tasks(con, match, place.before) if p in files] if match else []),
    ]
    named = _named_files(place.root, question, files)
    so_far = list(dict.fromkeys(named + fuse(lists)))
    lists.append((1.0, [p for p in history.edited_together(con, so_far, place.before) if p in files]))
    best = defaultdict(list)
    for i in fuse([(1.0, by_name), (1.0, by_words), (1.0, by_meaning)], CHUNK_K):
        best[path_of[i]].append(i)
    return [Hit(p, tuple(best.get(p, ())[:FILE_CHUNKS])) for p in dict.fromkeys(named + fuse(lists))]


def rank(con, root, questions, terms=((), ()), before=history.ALWAYS) -> list[Hit]:
    """The files of ROOT that fit QUESTIONS, best first; the first one, the whole text, counts double.
    TERMS: (names, words) to look for beside the ones of the questions. BEFORE: only the records of tasks done before this time count (unix seconds)."""
    place = Place(root, dict(con.execute("select id, path from spans")), before)
    rankings = [_rank(con, place, q, terms, near) for q, near in zip(questions, nearest(con, questions, CHUNKS), strict=True)]
    spans = defaultdict(list)
    for hits in rankings:
        for h in hits:
            spans[h.path].append((1.0, h.spans))
    order = fuse([(1.0 if n else WHOLE_TEXT_WEIGHT, [h.path for h in hits]) for n, hits in enumerate(rankings)])
    return [Hit(p, tuple(fuse(spans[p])[:FILE_CHUNKS])) for p in order]
