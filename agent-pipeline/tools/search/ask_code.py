#!/usr/bin/env python3
"""Fuzzy code questions for agents: a local model steers a deterministic index. It never browses the repo itself.

  ask_code.py "where do we cap new items per day?" [--root DIR] [--no-model] [--careful] [--json] [--reindex] | --index [--reindex]
  --careful   model reasons before judging: ~33 s instead of ~7 s, fewer false hits. No local model reachable: falls back to --no-model.

Pipeline: (1) model turns the question into symbol names + keywords (skipped with --no-model), (2) code looks them up in
.code-index/ (ctags symbols + BM25 over 30-line chunks, identifiers split into words), (3) model judges the top candidates,
(4) answer = file:line citations, or IDK. Max 2 rounds. Exact questions ("who calls X") belong to lsp.py, not here.

Index: .code-index/index.db under ROOT. Refreshed on every call by file mtime+size (only changed files are re-parsed, deleted
files dropped); --reindex rebuilds from scratch. Add .code-index/ to .gitignore.
Needs the Strata server (run.sh --with strata) unless --no-model."""

import json
import os
import sys
import time
from itertools import zip_longest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from search.ask_index import (
    CHUNK,
    CODE_EXT,
    COMMENT,
    EMBED_CHARS,
    EMBED_MODEL,
    EXTS,
    FUNC_KINDS,
    GENERIC,
    KEEP_DOT_DIRS,
    LAST,
    NOISE,
    SCHEMA,
    SKIP_DIRS,
    STOP,
    _append_piece,
    _cached_vectors,
    _drop_files,
    _emb,
    _leading_comment_start,
    _pending_items,
    _PerThread,
    _refresh,
    _scan_files,
    _store_chunks,
    _store_symbols,
    cache_path,
    connect,
    embed_pending,
    embedder,
    refresh,
    source_files,
    spans_for,
    vcache,
    vector_ranked,
    words,
)

# re-exported: callers and tests reach the indexing group through search.ask_code
__all__ = [
    "LAST",
    "CHUNK",
    "FUNC_KINDS",
    "GENERIC",
    "NOISE",
    "STOP",
    "SKIP_DIRS",
    "KEEP_DOT_DIRS",
    "EXTS",
    "SCHEMA",
    "CODE_EXT",
    "COMMENT",
    "EMBED_MODEL",
    "EMBED_CHARS",
    "_emb",
    "_PerThread",
    "_leading_comment_start",
    "_append_piece",
    "_pending_items",
    "_cached_vectors",
    "_scan_files",
    "_drop_files",
    "_store_symbols",
    "_store_chunks",
    "_refresh",
    "connect",
    "source_files",
    "spans_for",
    "embedder",
    "cache_path",
    "vcache",
    "embed_pending",
    "vector_ranked",
    "refresh",
    "words",
]


def find_root(start=None):
    """Nearest ancestor of start (default cwd) with .git (dir or worktree file); else nearest with .code-index; else start."""
    start = os.path.abspath(start or os.getcwd())
    for marker in (lambda c: os.path.exists(os.path.join(c, ".git")), lambda c: os.path.isdir(os.path.join(c, ".code-index"))):
        cur = start
        while True:
            if marker(cur):
                return cur
            up = os.path.dirname(cur)
            if up == cur:
                break
            cur = up
    return start


def vocabulary(root, n=100, nfiles=60):
    """The words this codebase uses in function names and file names, most common first: grounds the model's guesses in real names."""
    from collections import Counter

    con = connect(root)
    names = Counter(
        w
        for (nm,) in con.execute("select name from symbols where kind in ({})".format(",".join("?" * len(FUNC_KINDS))), tuple(FUNC_KINDS))  # noqa: S608  # only ? placeholders are formatted in  # nosec  # only ? placeholders are formatted in
        for w in words(nm)
        if len(w) > 2 and w not in GENERIC
    )
    stems = Counter(
        w
        for (p,) in con.execute("select path from files")
        if not any(x in p for x in NOISE)
        for w in words(os.path.splitext(os.path.basename(p))[0])
        if len(w) > 2
    )
    con.close()
    return [w for w, _ in names.most_common(n)], [w for w, _ in stems.most_common(nfiles)]


def seen_names(root, cands, n=25):
    con = connect(root)
    out = []
    for c in cands:
        out += [nm for (nm,) in con.execute("select name from symbols where path=? and line between ? and ?", (c["path"], c["start"], c["end"]))]
    con.close()
    return list(dict.fromkeys(out))[:n]


def _bm25(con, tokens, n=40):
    if not tokens:
        return []
    q = " OR ".join(f'"{t}"' for t in dict.fromkeys(tokens))
    return [r[0] for r in con.execute("select rowid from chunks where chunks match ? order by bm25(chunks) limit ?", (q, n))]


def _symbol_hits(con, symbols):
    """[(span id, score, why)]: exact symbol name 100, partial 40."""
    out = []
    for sy in symbols:
        for path, line, kind, name in con.execute(
            "select path, line, kind, name from symbols where lower(name)=lower(?) or lower(name) like ? limit 20", (sy, f"%{sy.lower()}%")
        ):
            row = con.execute("select id from spans where path=? and start<=? and stop>=? limit 1", (path, line, line)).fetchone()
            if row:
                out.append((row[0], 100 if name.lower() == sy.lower() else 40, f"symbol {kind} {name}"))
    return out


def _interleave(xs, ys):
    order, seen = [], set()
    for x, y in zip_longest(xs, ys):
        for i in (x, y):
            if i is not None and i not in seen:
                seen.add(i)
                order.append(i)
    return order


def _vector_fusion(order, vec):
    """keyword order + meaning order, vector weighted 2: gold chunk in top 3 for 9/14 questions vs 4/14 for keywords alone"""
    sc2: dict = {}
    for w, lst in ((1, order[:80]), (2, vec)):
        for r, i in enumerate(lst):
            sc2[i] = sc2.get(i, 0) + w / (60 + r)
    return [i for i, _ in sorted(sc2.items(), key=lambda x: -x[1])]


def _rank_boosted(con, sh, tokens, noisy):
    """(a) -> ({span id: (score, why)}, ids best first): symbol hits keep their score, keyword hits get 20 minus a rank penalty."""
    a: dict = {}
    for i, sc, why in sh:
        a[i] = max(a.get(i, (0, ""))[0], sc), why
    for r, i in enumerate(_bm25(con, tokens, 60)):
        a.setdefault(i, (20 - r * 0.3, "keyword"))
    return a, [i for i, _ in sorted(a.items(), key=lambda x: -x[1][0] * (0.6 if noisy(x[0]) else 1))]


def _rank_fused(sh, lists, noisy):
    """(b) reciprocal-rank fusion of the symbol-hit list and the separate keyword lists."""
    sc: dict = {}
    for lst in ([i for i, _, _ in sh], *lists):
        for r, i in enumerate(dict.fromkeys(lst)):
            sc[i] = sc.get(i, 0) + (1 / (60 + r)) * (0.6 if noisy(i) else 1)
    return [i for i, _ in sorted(sc.items(), key=lambda x: -x[1])]


def retrieve(root, symbols, keywords, question="", limit=40):
    """-> [{path, start, end, score, why}] best first. Two rankings interleaved (measured: the union finds the gold chunk where either alone often misses):
    (a) one merged OR query with symbol hits boosted, (b) reciprocal-rank fusion of separate lists: symbol names, model keywords, symbol words, question words."""
    con = connect(root)
    info = {}

    def span(i):
        if i not in info:
            info[i] = con.execute("select path, start, stop from spans where id=?", (i,)).fetchone()
        return info[i]

    def noisy(i):
        """Tests, docs, json, css rank below real source."""
        return any(n in span(i)[0] for n in NOISE)

    sw = [w for t in symbols for w in words(t)]
    kw = [w for t in keywords for w in words(t)]
    qw = words(question)
    sh = _symbol_hits(con, symbols)
    a, ranked_a = _rank_boosted(con, sh, list(dict.fromkeys(sw + kw + qw)), noisy)
    ranked_b = _rank_fused(sh, [_bm25(con, kw), _bm25(con, sw), _bm25(con, qw)], noisy)
    order = _interleave(ranked_a, ranked_b)
    vec = vector_ranked(con, question) if question else []
    if vec:
        order = _vector_fusion(order, vec)
    out = [
        {
            "path": span(i)[0],
            "start": span(i)[1],
            "end": span(i)[2],
            "score": a.get(i, (0, "keyword"))[0],
            "why": a.get(i, (0, "keyword"))[1] if i in a else "meaning",
        }
        for i in order[:limit]
    ]
    con.close()
    return out


def query(root, text, k=3):
    """-> up to k non-overlapping chunk dicts {path, file, start, end, text, score, why} for a plain-words TEXT, best first (keyword ranking only, no model).
    Builds the index when there is none; refresh() before a batch of queries to pick up edits."""
    root = os.path.abspath(root)
    if not os.path.exists(os.path.join(root, ".code-index", "index.db")):
        refresh(root, embed=0)
    out: list = []
    for c in retrieve(root, [], [text], limit=k * 6):
        try:
            with open(os.path.join(root, c["path"]), encoding="utf-8", errors="replace") as fh:
                lines = fh.read().splitlines()
        except OSError:  # file removed or unreadable since indexing: no lines to show, skip the chunk
            continue
        end = min(c["end"], len(lines))
        if any(o["path"] == c["path"] and abs(o["start"] - c["start"]) < CHUNK for o in out):
            continue
        out.append(dict(c, file=c["path"], end=end, text="\n".join(lines[c["start"] - 1 : end])))
        if len(out) == k:
            break
    return out


def _model():
    """The model client, imported only when a call wants the model (--no-model never loads it)."""
    from localmodel import askmodel

    return askmodel


def _judge_batches(m, root, question, fresh, batch, terms, judged):
    """First batch of not-yet-judged candidates with a verified hit, else []."""
    for i in range(0, len(fresh), batch):
        part = fresh[i : i + batch]
        LAST["all"].extend(part)
        judged.update((c["path"], c["start"]) for c in part)
        keep = [part[j] for j in m.judge(root, question, part)]
        keep = [c for c in keep if any(t in m.snippet(root, c).lower() for t in terms)]  # cited code must mention a query term
        if keep:
            return keep
    return []


def _retry_terms(m, root, question, vocab, cands):
    """Round 2 search terms: the model re-asked with names seen in the round-1 candidates."""
    symbols, keywords = m.translate(question + " (the first attempt found nothing; try different names and synonyms)", vocab, seen_names(root, cands[:10]))
    return symbols, keywords + words(question)


def _ask_result(answer, idk, closest, tried, changed):
    return {"answer": answer, "idk": idk, "closest": closest, "queries": tried, "reindexed": changed}


def _ask_setup(root, question, model):
    """Refresh the index (no wait), reset LAST, and translate the question -> (reindexed flag, retry vocabulary, model, symbols, keywords)."""
    changed, _gone = refresh(
        root, embed=int(os.environ.get("ASK_CODE_EMBED_BUDGET", "400")), wait=False
    )  # a first call on a big repo must not block for minutes: finish with `local.py index`
    LAST["all"] = []
    vocab = (
        vocabulary(root) if model else None
    )  # only for the retry: on round 1 it pulled the model to generic repo words and hurt ranking (6/14 vs 9/14 gold in top 10)
    m = _model() if model else None
    symbols, keywords = m.translate(question) if m else ([], [])
    return changed, vocab, m, symbols, keywords + words(question)


def ask(root, question, model=True, rounds=2, batch=10, depth=40):
    """-> {"answer": [cands], "idk": bool, "closest": [cands], "queries": ...}
    Judges the ranked candidates in batches of `batch` down to `depth`, stopping at the first batch with a verified hit; round 2 re-asks the model with names seen in round 1."""
    changed, vocab, m, symbols, keywords = _ask_setup(root, question, model)
    tried: list = []
    judged: set = set()
    for rnd in range(rounds):
        cands = retrieve(root, symbols, keywords, question, depth)
        tried.append({"symbols": symbols, "keywords": keywords[:12]})
        if not model:
            return _ask_result(cands[:3], not cands, cands[3:6], tried, changed)
        terms = {w for s in symbols + keywords for w in words(s)}
        keep = _judge_batches(m, root, question, [c for c in cands if (c["path"], c["start"]) not in judged], batch, terms, judged)
        if keep:
            return _ask_result(keep[:3], False, [], tried, changed)
        if rnd + 1 < rounds and m:
            symbols, keywords = _retry_terms(m, root, question, vocab, cands)
    return _ask_result([], True, retrieve(root, symbols, keywords, question, 3), tried, changed)


def _build_index(root, a):
    """--index: build everything now, including all embeddings."""
    t = time.time()
    refresh(root, fresh="--reindex" in a)
    con = connect(root)
    chunks = con.execute("select count(*) from spans").fetchone()[0]
    embedded = con.execute("select count(*) from vecs").fetchone()[0]
    con.close()
    print(f"indexed {chunks} chunks, {embedded} embedded, in {time.time() - t:.0f}s")
    return 0


def _use_model(a):
    """True when the model is wanted and reachable (a notice is printed when it is not); --no-model never loads the client."""
    if "--no-model" in a:
        return False
    m = _model()
    m.set_think("--careful" in a)
    return m.use_model(a)


def _print_notices():
    if LAST.get("busy"):
        print("(the index is being built right now by another process: results may be incomplete, retry in a minute)", file=sys.stderr)
    if LAST.get("pending"):
        print(f"(semantic index still building: {LAST['pending']} chunks not embedded yet; `local.py index` finishes it)", file=sys.stderr)


def _print_result(r):
    if r["idk"]:
        print("IDK: nothing in the index answers this with confidence.")
        for c in r["closest"]:
            print(f"  closest (unverified): {c['path']}:{c['start']}-{c['end']}  {c['why']}")
        return 1
    for c in r["answer"]:
        print(f"{c['path']}:{c['start']}-{c['end']}  {c['why']}")
    return 0


def main(a):
    if not a or a[0] in ("-h", "--help"):
        sys.exit(__doc__)
    root = os.path.abspath(a[a.index("--root") + 1]) if "--root" in a else find_root()
    if "--index" in a:
        return _build_index(root, a)
    if "--reindex" in a:
        refresh(root, fresh=True, embed=0)
    q = next((x for i, x in enumerate(a) if not x.startswith("--") and (i == 0 or a[i - 1] != "--root")), "")
    r = ask(root, q, model=_use_model(a))
    _print_notices()
    if "--json" in a:
        print(json.dumps(r))
        return 0
    return _print_result(r)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
