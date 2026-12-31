"""Index side of ask_code: ctags symbols and 30-line chunks in .code-index/index.db, the embedding cache, and the refresh by mtime and size.

Callers import the names from search.ask_index (the owner), not from search.ask_code."""

import hashlib
import os
import re
import sqlite3
import threading
import time
from pathlib import Path

from pipeline.configuration import (
    ASK_EMBED_MODEL,
    ASK_EMBED_THREADS,
    ASK_MODEL_DIR,
    CHUNK_MAX_LINES,
    CHUNK_SLIVER_LINES,
    COMMENT_BLOCK_MAX_LINES,
    HOME,
    LARGE_FILE_BYTES,
    WORK_DIR,
    tool_setting,
)
from pipeline.prompt_move import is_prompt_note_path
from pipeline.util import swallowed

from search import checkouts, ctags

SKIP_DIRS = {
    "node_modules",
    ".git",
    "target",
    "dist",
    "build",
    "__pycache__",
    ".venv",
    ".code-index",
    "vendor",
    "cargo-target",
    WORK_DIR,
    ".audits",
    ".worktrees",
}
KEEP_DOT_DIRS = {".github", ".notes", ".githooks"}  # dot-folders still indexed; every other dot-folder (.cache, .wt, .ruff_cache, ...) is skipped
NOISE = ("/tests/", "/test/", "tests/", "docs/", ".md", "/i18n/", ".json", "/snapshots/", ".css")  # real source should outrank these
EXTS = {
    ".py",
    ".js",
    ".mjs",
    ".cjs",
    ".jsx",
    ".ts",
    ".tsx",
    ".c",
    ".h",
    ".cc",
    ".cpp",
    ".hpp",
    ".cxx",
    ".rs",
    ".go",
    ".md",
    ".json",
    ".html",
    ".css",
    ".toml",
    ".sh",
}
CHUNK = 30
STOP = {
    "the",
    "a",
    "an",
    "and",
    "or",
    "of",
    "to",
    "in",
    "on",
    "for",
    "with",
    "is",
    "are",
    "be",
    "by",
    "as",
    "at",
    "from",
    "that",
    "this",
    "it",
    "its",
    "if",
    "when",
    "then",
    "than",
    "not",
    "no",
    "into",
    "per",
    "each",
    "any",
    "all",
    "only",
    "has",
    "have",
    "do",
    "does",
    "how",
    "what",
    "where",
    "which",
    "who",
    "why",
    "we",
    "our",
    "code",
    "used",
    "use",
}


def words(s):
    """identifier text -> lowercase words: refreshQueue -> refresh queue, daily_cap -> daily cap"""
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", s)
    return [w for w in re.split(r"[^A-Za-z0-9]+", s.lower()) if w and w not in STOP]


class _PerThread:
    """dict-like, one copy per thread: the background server answers several requests at once and their diagnostics must not mix."""

    def __init__(self):
        self._t = threading.local()

    @property
    def d(self):
        if not hasattr(self._t, "d"):
            self._t.d = {}
        return self._t.d

    def __getitem__(self, k):
        return self.d[k]

    def __setitem__(self, k, v):
        self.d[k] = v

    def get(self, k, default=None):
        return self.d.get(k, default)

    def setdefault(self, k, default=None):
        return self.d.setdefault(k, default)

    def clear(self):
        self.d.clear()


LAST = _PerThread()  # last call's diagnostics: candidates judged, chunks still to embed
SCHEMA = 3  # bump when tables change: the index then rebuilds itself once
CODE_EXT = {".py", ".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".c", ".h", ".cc", ".cpp", ".hpp", ".cxx", ".rs", ".go"}
FUNC_KINDS = {"function", "method", "class", "struct", "interface", "enum", "module", "namespace", "trait", "implementation", "generator", "union", "member"}
COMMENT = ("//", "#", "/*", "*", "*/", "///", "--")
GENERIC = {"get", "set", "is", "has", "init", "make", "run", "do", "on", "to", "from", "with", "new_", "add"}


def has_index(root) -> bool:
    """True when ROOT has a search index, of any age."""
    return os.path.exists(os.path.join(root, ".code-index", "index.db"))


def connect(root, fresh=False):
    root = os.path.abspath(root)
    d = os.path.join(root, ".code-index")
    os.makedirs(d, exist_ok=True)
    db = os.path.join(d, "index.db")
    if not os.path.exists(os.path.join(d, ".gitignore")):
        Path(os.path.join(d, ".gitignore")).write_text("*\n", encoding="utf-8")  # index never gets committed, in any project
    if fresh and os.path.exists(db):
        os.remove(db)
    con = sqlite3.connect(db)
    if con.execute("pragma user_version").fetchone()[0] != SCHEMA:
        for t in ("files", "symbols", "spans", "chunks", "vecs"):
            con.execute(f"drop table if exists {t}")
        con.execute(f"pragma user_version={SCHEMA}")
    con.executescript("""create table if not exists files(path text primary key, mtime real, size int, sha text);
        create table if not exists symbols(path text, line int, kind text, name text, scope text);
        create index if not exists sym_name on symbols(name);
        create table if not exists spans(id integer primary key, path text, start int, stop int);
        create index if not exists span_path on spans(path, start);
        create table if not exists vecs(id integer primary key, v blob);
        create virtual table if not exists chunks using fts5(body, tokenize='porter unicode61');""")
    return con


def source_files(root):
    for d, _, ns in checkouts.walk(root, lambda x: x not in SKIP_DIRS and (not x.startswith(".") or x in KEEP_DOT_DIRS)):  # the walk root is never pruned
        for n in ns:
            rel = os.path.relpath(os.path.join(d, n), root)
            if os.path.splitext(n)[1].lower() in EXTS and not n.endswith(".min.js") and not is_prompt_note_path(rel):
                yield rel


def _leading_comment_start(lines, ln):
    """First line of the comment block (at most 12 lines) directly above symbol line `ln`, else `ln`."""
    st, up = ln, 0
    while st > 1 and up < COMMENT_BLOCK_MAX_LINES and lines[st - 2].strip().startswith(COMMENT):
        st -= 1
        up += 1
    return st


def _append_piece(out, piece):
    """Add a 40-line-capped piece to `out`; a sliver under 6 lines joins the previous chunk when that stays within 40 lines."""
    if out and piece[1] - piece[0] + 1 < CHUNK_SLIVER_LINES and piece[1] - out[-1][0] + 1 <= CHUNK_MAX_LINES:
        out[-1] = (out[-1][0], piece[1])  # sliver: join the previous chunk
    else:
        out.append(piece)


def spans_for(lines, symlines):
    """Code files: one chunk per function/class (its leading comment included), tiling the file; pieces over 40 lines are split.
    Other files, or code with no symbols: fixed 30-line windows. Chunks under 6 lines join the previous one."""
    n = len(lines)
    if not symlines:
        return [(i + 1, min(i + CHUNK, n)) for i in range(0, n, CHUNK)]
    starts = sorted({_leading_comment_start(lines, ln) for ln in symlines})
    bounds = ([1] if starts[0] > 1 else []) + starts + [n + 1]
    out: list = []
    for a, b in zip(bounds, bounds[1:], strict=False):
        for x in range(a, b, 40):
            _append_piece(out, (x, min(x + 39, b - 1)))
    return out


EMBED_BATCH = 16  # chunks per model call; a batch is padded to its longest text, so texts of one length go together
EMBED_CHARS = 700  # head of a chunk is enough: path + signature + comment
_emb: dict = {}


def embedder():
    """fastembed model (CPU, ONNX) or None when the library is not installed: search then works on keywords and symbols alone."""
    if "m" not in _emb:
        try:
            from fastembed import TextEmbedding

            _emb["m"] = TextEmbedding(
                ASK_EMBED_MODEL, cache_dir=os.environ.get("FASTEMBED_CACHE_PATH", ASK_MODEL_DIR), threads=ASK_EMBED_THREADS, local_files_only=True
            )
        except ImportError:  # the library is optional
            _emb["m"] = None
        except Exception as ex:  # noqa: BLE001  # KEEP: model files missing or unreadable: keyword search only, but say so
            swallowed("ask_code.embedder", ex)
            _emb["m"] = None
    return _emb["m"]


def cache_path(root=None):
    """Where the shared vector cache lives: CODE_INDEX_CACHE, else <workspace>/.code-index/vectors.db (workspace = nearest folder at or above ROOT holding pipeline.json:
    the project mount, so it survives a container restart and every worktree and nested repo of the project shares it), else ~/.code-cache/vectors.db."""
    if os.environ.get("CODE_INDEX_CACHE"):
        return os.environ["CODE_INDEX_CACHE"]
    d = os.path.abspath(root) if root else ""
    while d:
        if os.path.exists(os.path.join(d, "pipeline.json")):
            return os.path.join(d, ".code-index", "vectors.db")
        up = os.path.dirname(d)
        if up == d:
            break
        d = up
    return os.path.join(HOME, ".code-cache", "vectors.db")


def vcache(root=None):
    """Cache of chunk vectors keyed by hash(model + text), shared by all checkouts of a project: a fresh worktree or clone re-embeds nothing it has seen. None if unwritable."""
    path = cache_path(root)
    try:
        d = os.path.dirname(path)
        os.makedirs(d, exist_ok=True)
        if os.path.basename(d) == ".code-index" and not os.path.exists(os.path.join(d, ".gitignore")):
            Path(d, ".gitignore").write_text("*\n", encoding="utf-8")  # never committed
        c = sqlite3.connect(path, timeout=tool_setting("ASK_DB_TIMEOUT_S"))
        c.execute("pragma journal_mode=wal")
        c.execute("create table if not exists vec(h text primary key, v blob)")
        return c
    except (OSError, sqlite3.Error) as ex:
        swallowed("ask_code.vcache", ex)  # cache is optional: the caller runs without it
        return None


def _pending_items(con, root):
    """[(span id, text to embed, cache key)] for every chunk that has no vector yet and whose file can be read."""
    pend = con.execute(
        "select s.id, s.path, s.start, s.stop from spans s left join vecs v on v.id = s.id where v.id is null order by s.path, s.start"
    ).fetchall()
    lines: dict[str, list[str] | None] = {}
    items: list = []
    for i, path, a, b in pend:
        if path not in lines:
            try:
                with open(os.path.join(root, path), encoding="utf-8", errors="replace") as fh:
                    lines[path] = fh.read().split("\n")
            except OSError:
                lines[path] = None
        got = lines[path]
        if got is None:
            continue  # unreadable file: no vector rather than one cached under the path text
        text = f"{path}\n" + "\n".join(got[a - 1 : b])[:EMBED_CHARS]
        items.append((i, text, hashlib.sha1((ASK_EMBED_MODEL + "\n" + text).encode(), usedforsecurity=False).hexdigest()))
    return items


def _cached_vectors(cc, items):
    """{cache key: blob} for the items whose text the shared cache already holds."""
    hit = {}
    if cc is not None:
        for k in range(0, len(items), 500):
            chunk = [h for _, _, h in items[k : k + 500]]
            hit.update(cc.execute("select h, v from vec where h in ({})".format(",".join("?" * len(chunk))), chunk).fetchall())  # noqa: S608  # nosec B608  # KEEP: only ? placeholders are formatted in
    return hit


def embed_pending(con, root, budget=None):
    """Give every chunk a vector: from the shared cache when its text was embedded before, else by the model (at most `budget` model calls; None = all).
    Returns (done, still_pending)."""
    m = embedder()
    if m is None:
        return 0, 0
    import numpy as np

    items = _pending_items(con, root)
    if not items:
        return 0, 0
    cc = vcache(root)
    hit = _cached_vectors(cc, items)
    for i, _, h in items:
        if h in hit:
            con.execute("insert or replace into vecs values (?,?)", (i, hit[h]))
    miss = [it for it in items if it[2] not in hit]
    todo = sorted(miss[:budget] if budget else miss, key=lambda it: len(it[1]))
    con.commit()
    for k in range(0, len(todo), EMBED_BATCH):  # one commit per batch: an open write of minutes would lock out every search of the project
        part = todo[k : k + EMBED_BATCH]
        rows = [
            (i, h, np.asarray(v, dtype="float32").tobytes())
            for (i, _, h), v in zip(part, m.embed([t for _, t, _ in part], batch_size=EMBED_BATCH), strict=False)
        ]
        con.executemany("insert or replace into vecs values (?,?)", [(i, blob) for i, _, blob in rows])
        con.commit()
        if cc is not None:
            cc.executemany("insert or replace into vec values (?,?)", [(h, blob) for _, h, blob in rows])
            cc.commit()
    if cc is not None:
        cc.close()
    return len(todo), len(miss) - len(todo)


def vector_ranked(con, question, n=80):
    """Span ids by cosine similarity to the question (empty when no embedder or no vectors yet)."""
    m = embedder()
    if m is None:
        return []
    import numpy as np

    rows = con.execute("select id, v from vecs").fetchall()
    if not rows:
        return []
    mat = np.frombuffer(b"".join(r[1] for r in rows), dtype="float32").reshape(len(rows), -1)
    q = np.asarray(next(iter(m.query_embed([question]))), dtype="float32")
    return [rows[j][0] for j in np.argsort(-(mat @ q))[:n]]


def refresh(root, fresh=False, embed=None, wait=True):
    """Incremental: re-parse files whose content changed, drop deleted ones, embed new chunks. Returns (changed, removed).
    One writer per project at a time (file lock). wait=False: if another process is indexing right now, skip and use the index as it is."""
    import fcntl

    root = os.path.abspath(root)
    os.makedirs(os.path.join(root, ".code-index"), exist_ok=True)
    with open(os.path.join(root, ".code-index", "lock"), "w", encoding="utf-8") as lock:
        got = False
        for _ in range(1 if wait else 30):  # no-wait callers still give a short refresh by someone else 3 s to finish
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | (0 if wait else fcntl.LOCK_NB))
                got = True
                break
            except OSError:
                time.sleep(0.1)
        if not got:
            LAST["pending"] = 0
            LAST["busy"] = True
            return 0, 0
        return _refresh(root, fresh, embed)


def _scan_files(con, root, known):
    """-> (now, changed, shas): current (mtime, size) of every source file, the ones whose content changed, their hashes.
    A file only touched (same hash) just gets its mtime/size updated."""
    now, changed, shas = {}, [], {}
    for rel in source_files(root):
        try:
            st = os.stat(os.path.join(root, rel))
        except OSError:  # broken symlink or file removed mid-scan: skip it
            continue
        now[rel] = (st.st_mtime, st.st_size)
        k = known.get(rel)
        if k and (k[0], k[1]) == now[rel] or st.st_size >= LARGE_FILE_BYTES:
            continue
        try:
            with open(os.path.join(root, rel), "rb") as fh:
                shas[rel] = hashlib.sha1(fh.read(), usedforsecurity=False).hexdigest()
        except OSError:  # file removed or unreadable mid-scan: nothing to index, skip it
            continue
        if k and k[2] == shas[rel]:  # touched or checked out again, content identical: no re-parse
            con.execute("update files set mtime=?, size=? where path=?", (*now[rel], rel))
        else:
            changed.append(rel)
    return now, changed, shas


def _drop_files(con, paths):
    for p in paths:
        con.execute("delete from chunks where rowid in (select id from spans where path=?)", (p,))
        con.execute("delete from vecs where id in (select id from spans where path=?)", (p,))
        for t in ("files", "symbols", "spans"):
            con.execute(f"delete from {t} where path=?", (p,))  # noqa: S608  # nosec B608  # KEEP: table name comes from the fixed tuple above


def _store_symbols(con, root, changed):
    """Run ctags on the changed code files, store their symbols; -> {path: {lines where a function/class starts}}."""
    code = [p for p in changed if os.path.splitext(p)[1].lower() in CODE_EXT]
    symlines: dict = {}
    if not code:
        return symlines
    try:
        found = list(ctags.tags([os.path.join(root, p) for p in code], root))
    except OSError:  # ctags not installed: search works without symbols
        return symlines
    for t in found:
        if t["name"].startswith("Anonymous"):
            continue  # ctags names every callback; they only fragment chunks and pollute the vocabulary
        rel = os.path.relpath(t["path"], root)
        con.execute("insert into symbols values (?,?,?,?,?)", (rel, t["line"], t.get("kind", ""), t["name"], t.get("scope", "")))
        if t.get("kind") in FUNC_KINDS:
            symlines.setdefault(rel, set()).add(t["line"])
    return symlines


def _store_chunks(con, root, rel, symlines):
    """Chunk one file into spans + the full-text table; False when it cannot be read."""
    try:
        with open(os.path.join(root, rel), encoding="utf-8", errors="replace") as fh:
            lines = fh.read().split("\n")
    except OSError as ex:
        swallowed("ask_code.store_chunks", ex)  # the file stays unindexed; the scan goes on
        return False
    pathwords = " ".join(words(rel))
    for a, b in spans_for(lines, symlines.get(rel)):
        body = "\n".join(lines[a - 1 : b])
        if not body.strip():
            continue
        sid = con.execute("insert into spans(path, start, stop) values (?,?,?)", (rel, a, b)).lastrowid
        con.execute(
            "insert into chunks(rowid, body) values (?,?)",
            (sid, body + "\n" + pathwords + " " + " ".join(w for t in re.findall(r"[A-Za-z_][A-Za-z0-9_]{3,}", body) for w in words(t))),
        )
    return True


def _refresh(root, fresh, embed):
    con = connect(root, fresh)
    known = {p: (m, s, h) for p, m, s, h in con.execute("select path, mtime, size, sha from files")}
    now, changed, shas = _scan_files(con, root, known)
    gone = [p for p in known if p not in now]
    _drop_files(con, changed + gone)
    symlines = _store_symbols(con, root, changed)
    for rel in changed:
        if _store_chunks(con, root, rel, symlines):
            con.execute("insert into files values (?,?,?,?)", (rel, *now[rel], shas[rel]))
    con.commit()
    LAST["pending"] = embed_pending(con, root, embed)[1] if embed != 0 else 0  # embed: None = everything now, N = at most N chunks, 0 = skip
    con.close()
    return len(changed), len(gone)
