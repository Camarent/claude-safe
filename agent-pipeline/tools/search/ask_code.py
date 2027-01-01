#!/usr/bin/env python3
"""Fuzzy code questions for agents: a local model steers a deterministic index. It never browses the repo itself.

  ask_code.py "where do we cap new items per day?" [--root DIR] [--no-model] [--careful] [--short] [--json] [--reindex] | --index [--reindex]
  --careful   model reasons before judging: ~33 s instead of ~7 s, fewer false hits. No local model reachable: falls back to --no-model.
  --short     at most about 35 files, also for a text of several parts (default there: about 80).

Pipeline: (1) model turns the question into symbol names + keywords (skipped with --no-model), (2) code looks them up in
.code-index/ (ctags symbols + BM25 over 30-line chunks, identifiers split into words), (3) model judges the top candidates,
(4) answer = file:line citations, or IDK. Max 2 rounds. Exact questions ("who calls X") belong to lsp.py, not here.

Index: .code-index/index.db under ROOT. Refreshed on every call by file mtime+size (only changed files are re-parsed, deleted
files dropped); --reindex rebuilds from scratch. Add .code-index/ to .gitignore.
Needs the Strata server (run.sh --with strata) unless --no-model."""

import contextlib
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import SEARCH_WORD_MIN_CHARS

from search import pack, rank, request
from search.ask_index import (
    FUNC_KINDS,
    GENERIC,
    LAST,
    NOISE,
    connect,
    has_index,
    pending,
    refresh,
    vectors_usable,
    words,
)
from search.chunks import CHUNK
from search.index_repair import on_sound_index

FIND_PATIENCE_S = 3.0  # how long a question waits for another process that updates the index
NEXT_CHUNK_LATER = 5  # places a further chunk of a file stands behind its best one
ANSWER_SIZE = pack.Size(chars=6000, slices=5, slice_lines=12, code=12, tests=6, docs=3)  # the pack for a question
# The pack for a text of several parts: a planner works from it. About 80 files: of the next 25, one in seven is a file the plan needs (before: one in five).
REQUEST_SIZE = pack.Size(chars=10000, slices=5, slice_lines=8, code=43, tests=28, docs=4)
SHORT_SIZE = pack.Size(chars=6000, slices=5, slice_lines=8, code=14, tests=10, docs=3)  # --short: about 35 files, for a text that names most of its files


def no_build(_root) -> str:
    """The default vector build: none."""
    return ""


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
        for (nm,) in con.execute("select name from symbols where kind in ({})".format(",".join("?" * len(FUNC_KINDS))), tuple(FUNC_KINDS))  # noqa: S608  # nosec B608  # KEEP: only ? placeholders are formatted in
        for w in words(nm)
        if len(w) >= SEARCH_WORD_MIN_CHARS and w not in GENERIC
    )
    stems = Counter(
        w
        for (p,) in con.execute("select path from files")
        if not any(x in p for x in NOISE)
        for w in words(os.path.splitext(os.path.basename(p))[0])
        if len(w) >= SEARCH_WORD_MIN_CHARS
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


def _candidates(con, hits, limit) -> list[dict]:
    """The chunks of HITS as {path, start, end}, best first; the second and third chunk of a file come a little after its best one."""
    places = sorted((place + NEXT_CHUNK_LATER * depth, i) for place, h in enumerate(hits) for depth, i in enumerate(h.spans))
    out = []
    for _, i in places[:limit]:
        path, start, stop = con.execute("select path, start, stop from spans where id=?", (i,)).fetchone()
        out.append({"path": path, "start": start, "end": stop})
    return out


def retrieve(root, symbols, keywords, question="", limit=40):
    """-> [{path, start, end}]: the chunks that fit QUESTION, best first."""
    with contextlib.closing(connect(root)) as con:
        return _candidates(con, rank.rank(con, root, request.questions(root, question), (symbols, keywords)), limit)


def query(root, text, k=3):
    """-> up to k non-overlapping chunk dicts {path, file, start, end, text} for a plain-words TEXT, best first (keyword ranking only, no model).
    Builds the index when there is none; refresh() before a batch of queries to pick up edits."""
    root = os.path.abspath(root)
    if not has_index(root):
        refresh(root)
    out: list = []
    for c in on_sound_index(root, lambda: retrieve(root, [], [text], limit=k * 6)):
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


def _ask_result(answer, idk, closest, tried, changed, text=""):
    return {"answer": answer, "idk": idk, "closest": closest, "queries": tried, "reindexed": changed, "pack": text}


def _verified_pack(root, kept):
    """The pack of the chunks KEPT that the model confirmed, and of nothing else."""
    with contextlib.closing(connect(root)) as con:
        hits: dict[str, rank.Hit] = {}
        for c in kept:
            ids = [i for (i,) in con.execute("select id from spans where path=? and start=?", (c["path"], c["start"]))]
            hits.setdefault(c["path"], rank.Hit(c["path"], tuple(ids)))
        return pack.pack(con, root, list(hits.values()), ANSWER_SIZE)


def _unverified(root, question, terms, short):
    """-> (candidates, pack): the answer without a model, the ranking as it is."""
    with contextlib.closing(connect(root)) as con:
        asked = request.questions(root, question)
        hits = rank.rank(con, root, asked, terms)
        size = ANSWER_SIZE if len(asked) == 1 else SHORT_SIZE if short else REQUEST_SIZE
        return _candidates(con, hits, 6), pack.pack(con, root, hits, size)


def _start_build(root, build):
    """Ask BUILD(root) for the missing vectors -> how many chunks have none. Never waits.
    LAST["build"] = what BUILD says becomes of them ("" when nothing is missing or there is no embedding library)."""
    with contextlib.closing(connect(root)) as con:
        missing = pending(con)
        LAST["keywords_only"] = not vectors_usable(con)
    LAST["build"] = build(root) if missing else ""
    return missing


def _ask_setup(root, question, model, build):
    """Refresh the index (short wait), reset LAST, and translate the question -> (reindexed flag, retry vocabulary, model, symbols, keywords)."""
    changed, _gone = refresh(root, patience=FIND_PATIENCE_S)
    LAST["pending"] = _start_build(root, build)
    LAST["all"] = []
    vocab = (
        vocabulary(root) if model else None
    )  # only for the retry: on round 1 it pulled the model to generic repo words and hurt ranking (6/14 vs 9/14 gold in top 10)
    m = _model() if model else None
    symbols, keywords = m.translate(question) if m else ([], [])
    return changed, vocab, m, symbols, keywords + words(question)


def ask(root, question, build=no_build, **how):
    """`_ask` on an index that is built again when its file is damaged."""
    return on_sound_index(root, lambda: _ask(root, question, build, **how))


def _ask(root, question, build, model=True, short=False, rounds=2, batch=10, depth=40):
    """-> {"answer": [cands], "idk": bool, "closest": [cands], "queries": ...}
    Judges the ranked candidates in batches of `batch` down to `depth`, stopping at the first batch with a verified hit;
    round 2 re-asks the model with names seen in round 1."""
    changed, vocab, m, symbols, keywords = _ask_setup(root, question, model, build)
    tried: list = []
    judged: set = set()
    for rnd in range(rounds):
        tried.append({"symbols": symbols, "keywords": keywords[:12]})
        if not model:
            cands, text = _unverified(root, question, (symbols, keywords), short)
            return _ask_result(cands[:3], not text, cands[3:], tried, changed, text)
        cands = retrieve(root, symbols, keywords, question, depth)
        terms = {w for s in symbols + keywords for w in words(s)}
        keep = _judge_batches(m, root, question, [c for c in cands if (c["path"], c["start"]) not in judged], batch, terms, judged)
        if keep:
            return _ask_result(keep[:3], False, [], tried, changed, _verified_pack(root, keep[:3]))
        if rnd + 1 < rounds and m:
            symbols, keywords = _retry_terms(m, root, question, vocab, cands)
    return _ask_result([], True, retrieve(root, symbols, keywords, question, 3), tried, changed)


def _build_index(root, a, build):
    """--index: bring keywords and symbols up to date now; the missing vectors come from BUILD, in the background."""
    t = time.time()
    refresh(root, fresh="--reindex" in a)
    missing = _start_build(root, build)
    with contextlib.closing(connect(root)) as con:
        chunks = con.execute("select count(*) from spans").fetchone()[0]
    print(f"indexed {chunks} chunks, {chunks - missing} embedded, in {time.time() - t:.0f}s" + (f"; the others: {LAST['build']}" if LAST["build"] else ""))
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
    if LAST.get("build"):
        how = "; ranked on keywords and symbols alone until then" if LAST.get("keywords_only") else ""
        print(f"(semantic index incomplete: {LAST['pending']} chunks not embedded yet, {LAST['build']}{how})", file=sys.stderr)


def _print_result(r):
    if r["idk"]:
        print("IDK: nothing in the index answers this with confidence.")
        for c in r["closest"]:
            print(f"  closest (unverified): {c['path']}:{c['start']}-{c['end']}")
        return 1
    print(r["pack"])
    return 0


def main(a, build=no_build):
    """BUILD(root) starts the background vector build and says what becomes of the missing vectors; only a real run passes vector_build.start."""
    if not a or a[0] in ("-h", "--help"):
        sys.exit(__doc__)
    root = os.path.abspath(a[a.index("--root") + 1]) if "--root" in a else find_root()
    if "--index" in a:
        return on_sound_index(root, lambda: _build_index(root, a, build))
    if "--reindex" in a:
        refresh(root, fresh=True)
    q = next((x for i, x in enumerate(a) if not x.startswith("--") and (i == 0 or a[i - 1] != "--root")), "")
    r = ask(root, q, build, model=_use_model(a), short="--short" in a)
    _print_notices()
    if "--json" in a:
        print(json.dumps(r))
        return 0
    return _print_result(r)


if __name__ == "__main__":
    from search import vector_build

    sys.exit(main(sys.argv[1:], vector_build.start))
