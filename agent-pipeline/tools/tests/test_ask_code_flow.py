"""Characterization tests for ask_code: index refresh, embedding, retrieval, ask and main, on a synthetic repo.
No model, no fastembed, no numpy: the embedder and numpy are small stubs."""

import contextlib
import fcntl
import hashlib
import io
import json
import os
import shutil
import sqlite3
import struct
import sys
import tempfile
import types
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from localmodel import askmodel
from search import ask_code, ask_index, chunks

PY_SRC = (
    "# compute the daily cap for new items\n"
    "def daily_cap(user):\n"
    "    limit = 20\n"
    "    return min(limit, user.quota)\n"
    "\n"
    "\n"
    "def refreshQueue(items):\n"
    "    return [i for i in items if i]\n"
    "\n"
    "class Billing:\n"
    "    def charge(self):\n"
    "        return 1\n"
)

NO_ANSWER = {"answer": [], "idk": True, "closest": [], "queries": [], "reindexed": 0}


class _Vec:
    def __init__(self, xs):
        self.xs = list(xs)

    def tobytes(self):
        return struct.pack(f"{len(self.xs)}f", *self.xs)

    def reshape(self, n, _):
        k = len(self.xs) // n
        return _Mat([self.xs[i * k : (i + 1) * k] for i in range(n)])

    def __neg__(self):
        return _Vec([-x for x in self.xs])

    def __getitem__(self, s):
        return self.xs[s]


class _Mat:
    def __init__(self, rows):
        self.rows = rows

    def __matmul__(self, q):
        return _Vec([sum(a * b for a, b in zip(r, q.xs, strict=False)) for r in self.rows])


def _fake_numpy():
    np: Any = types.ModuleType("numpy")  # Any: the stub gets its functions set as attributes at runtime

    def asarray(v, **_kw):  # numpy.asarray(dtype=): the keyword is accepted and ignored
        return _Vec(v.xs if isinstance(v, _Vec) else v)

    def frombuffer(b, **_kw):  # numpy.frombuffer(dtype=): the keyword is accepted and ignored
        return _Vec(struct.unpack(f"{len(b) // 4}f", b))

    np.asarray = asarray
    np.frombuffer = frombuffer
    np.argsort = lambda v: sorted(range(len(v.xs)), key=lambda i: v.xs[i])
    return np


class _Emb:
    """Stub fastembed model: deterministic 3-dim vectors."""

    def __init__(self):
        self.calls = 0

    def embed(self, texts, **_kw):  # fastembed embed(batch_size=): the keyword is accepted and ignored
        for t in texts:
            self.calls += 1
            yield [float(len(t) % 7), float(t.count("daily")), 1.0]

    def query_embed(self, qs):
        for _ in qs:
            yield [0.0, 1.0, 0.0]


CTAGS = (  # name, line, kind of the symbols ctags finds in app.py
    ("daily_cap", 2, "function"),
    ("refreshQueue", 7, "function"),
    ("Billing", 10, "class"),
    ("limit", 3, "variable"),
    ("AnonymousFunction123", 8, "function"),
)


class Base(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.root, True)
        Path(self.root, "app.py").write_text(PY_SRC, encoding="utf-8")
        Path(self.root, "notes.md").write_text("# Notes\nthe daily cap lives in the app module\n", encoding="utf-8")
        os.makedirs(os.path.join(self.root, "node_modules"))
        Path(self.root, "node_modules", "skip.js").write_text("function skipped() {}\n", encoding="utf-8")
        cache = os.path.join(self.root, "cache", "vectors.db")
        p = mock.patch.dict(os.environ, {"CODE_INDEX_CACHE": cache})
        p.start()
        self.addCleanup(p.stop)
        saved = dict(ask_index._emb)
        ask_index._emb.clear()
        ask_index._emb["m"] = None
        self.addCleanup(lambda: (ask_index._emb.clear(), ask_index._emb.update(saved)))
        ask_index.LAST.clear()
        self.ctags_calls = []
        r = mock.patch.object(ask_index.ctags, "tags", side_effect=self._ctags)
        r.start()
        self.addCleanup(r.stop)

    def _ctags(self, files, _cwd):
        self.ctags_calls.append("\n".join(files))
        return iter([{"name": n, "path": os.path.join(self.root, "app.py"), "line": line, "kind": kind} for n, line, kind in CTAGS])

    def use_embedder(self):
        emb = _Emb()
        ask_index._emb["m"] = emb
        p = mock.patch.dict(sys.modules, {"numpy": _fake_numpy()})
        p.start()
        self.addCleanup(p.stop)
        return emb

    def count(self, table):
        con = ask_index.connect(self.root)
        try:
            return con.execute(f"select count(*) from {table}").fetchone()[0]
        finally:
            con.close()


class RefreshTests(Base):
    def test_first_refresh_indexes_and_skips_junk(self):
        self.assertEqual(ask_index.refresh(self.root), (2, 0))
        con = ask_index.connect(self.root)
        files = sorted(r[0] for r in con.execute("select path from files"))
        self.assertEqual(files, ["app.py", "notes.md"])
        syms = {r[0] for r in con.execute("select name from symbols")}
        self.assertEqual(syms, {"daily_cap", "refreshQueue", "Billing", "limit"})  # Anonymous dropped
        self.assertEqual(self.count("spans"), 2)  # one chunk per file: slivers join
        self.assertEqual(self.count("chunks"), self.count("spans"))
        self.assertEqual(len(self.ctags_calls), 1)
        self.assertEqual(self.ctags_calls[0], os.path.join(self.root, "app.py"))  # only code files go to ctags
        self.assertTrue(os.path.exists(os.path.join(self.root, ".code-index", ".gitignore")))

    def test_second_refresh_is_a_noop(self):
        ask_index.refresh(self.root)
        self.assertEqual(ask_index.refresh(self.root), (0, 0))
        self.assertEqual(len(self.ctags_calls), 1)

    def test_touch_same_content_does_not_reparse(self):
        ask_index.refresh(self.root)
        os.utime(os.path.join(self.root, "app.py"), (1_000_000_000, 1_000_000_000))
        self.assertEqual(ask_index.refresh(self.root), (0, 0))
        con = ask_index.connect(self.root)
        self.assertEqual(con.execute("select mtime from files where path='app.py'").fetchone()[0], 1_000_000_000)
        self.assertEqual(len(self.ctags_calls), 1)

    def test_changed_and_deleted(self):
        ask_index.refresh(self.root)
        Path(self.root, "app.py").write_text(PY_SRC + "\ndef extra_thing():\n    return 2\n\n\n", encoding="utf-8")
        os.remove(os.path.join(self.root, "notes.md"))
        self.assertEqual(ask_index.refresh(self.root), (1, 1))
        con = ask_index.connect(self.root)
        self.assertEqual([r[0] for r in con.execute("select path from files")], ["app.py"])
        self.assertEqual(con.execute("select count(*) from spans where path='notes.md'").fetchone()[0], 0)

    def test_big_file_skipped(self):
        Path(self.root, "huge.md").write_text("x\n" * 600_000, encoding="utf-8")
        self.assertEqual(ask_index.refresh(self.root), (2, 0))
        con = ask_index.connect(self.root)
        self.assertNotIn("huge.md", [r[0] for r in con.execute("select path from files")])

    @unittest.skipIf(os.geteuid() == 0, "root reads anything")
    def test_unreadable_file_skipped(self):
        p = Path(self.root, "secret.md")
        p.write_text("hidden\n", encoding="utf-8")
        p.chmod(0)
        self.addCleanup(p.chmod, 0o600)
        self.assertEqual(ask_index.refresh(self.root), (2, 0))

    def test_fresh_rebuilds(self):
        ask_index.refresh(self.root)
        self.assertEqual(ask_index.refresh(self.root, fresh=True), (2, 0))

    def test_no_wait_busy_returns_zero(self):
        os.makedirs(os.path.join(self.root, ".code-index"))
        with open(os.path.join(self.root, ".code-index", "lock"), "w", encoding="utf-8") as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)
            self.assertEqual(ask_index.refresh(self.root, patience=0), (0, 0))
            self.assertTrue(ask_index.LAST["busy"])
        self.assertEqual(ask_index.refresh(self.root, patience=0), (2, 0))
        self.assertFalse(ask_index.LAST["busy"])

    def test_refresh_embeds_nothing(self):
        emb = self.use_embedder()
        ask_index.refresh(self.root)
        self.assertEqual((emb.calls, self.count("vecs")), (0, 0))

    def test_schema_mismatch_rebuilds(self):
        ask_index.refresh(self.root)
        con = sqlite3.connect(os.path.join(self.root, ".code-index", "index.db"))
        con.execute("pragma user_version=1")
        con.commit()
        con.close()
        self.assertEqual(ask_index.refresh(self.root), (2, 0))


class EmbedTests(Base):
    def test_no_embedder(self):
        ask_index.refresh(self.root)
        con = ask_index.connect(self.root)
        self.assertEqual(ask_index.embed_pending(con, self.root), (0, self.count("spans")))

    def test_nothing_pending(self):
        emb = self.use_embedder()
        ask_index.refresh(self.root)
        con = ask_index.connect(self.root)
        ask_index.embed_pending(con, self.root)
        calls = emb.calls
        self.assertEqual((ask_index.embed_pending(con, self.root), emb.calls), ((0, 0), calls))

    def test_chunk_replaced_during_the_build_gets_no_vector(self):
        root = self.root

        class Editing(_Emb):
            def embed(self, texts, **kw):
                Path(root, "app.py").write_text("\n" + PY_SRC, encoding="utf-8")
                ask_index.refresh(root)
                return super().embed(texts, **kw)

        self.use_embedder()
        ask_index._emb["m"] = Editing()
        ask_index.refresh(root)
        con = ask_index.connect(root)
        ask_index.embed_pending(con, root)
        self.assertEqual([r[0] for r in con.execute("select s.path from vecs v join spans s on s.id = v.id")], ["notes.md"])
        self.assertEqual(ask_index.pending(con), 1)

    def test_embeds_all_and_fills_cache_then_reuses_it(self):
        emb = self.use_embedder()
        ask_index.refresh(self.root)
        con = ask_index.connect(self.root)
        n = con.execute("select count(*) from spans").fetchone()[0]
        self.assertEqual(ask_index.embed_pending(con, self.root), (n, 0))
        self.assertEqual(emb.calls, n)
        self.assertEqual(con.execute("select count(*) from vecs").fetchone()[0], n)
        # same text again, vectors dropped: all come from the shared cache
        con.execute("delete from vecs")
        con.commit()
        self.assertEqual(ask_index.embed_pending(con, self.root), (0, 0))
        self.assertEqual(emb.calls, n)
        self.assertEqual(con.execute("select count(*) from vecs").fetchone()[0], n)

    def test_stops_between_batches_and_goes_on_later(self):
        emb = self.use_embedder()
        ask_index.refresh(self.root)
        con = ask_index.connect(self.root)
        n = self.count("spans")
        with mock.patch.object(ask_index, "EMBED_BATCH", 1):
            self.assertEqual(ask_index.embed_pending(con, self.root, lambda: emb.calls < 1), (1, n - 1))
        self.assertEqual(ask_index.embed_pending(con, self.root), (n - 1, 0))

    def test_unwritable_cache(self):
        self.use_embedder()
        ask_index.refresh(self.root)
        con = ask_index.connect(self.root)
        n = con.execute("select count(*) from spans").fetchone()[0]
        with mock.patch.object(ask_index, "vcache", return_value=None):
            self.assertEqual(ask_index.embed_pending(con, self.root), (n, 0))

    def test_unreadable_file_gets_no_vector(self):
        emb = self.use_embedder()
        ask_index.refresh(self.root)
        con = ask_index.connect(self.root)
        gone = con.execute("select count(*) from spans where path='notes.md'").fetchone()[0]
        total = con.execute("select count(*) from spans").fetchone()[0]
        self.assertGreater(gone, 0)
        os.remove(os.path.join(self.root, "notes.md"))
        self.assertEqual(ask_index.embed_pending(con, self.root), (total - gone, 0))
        self.assertEqual(emb.calls, total - gone)
        self.assertEqual(con.execute("select count(*) from vecs").fetchone()[0], total - gone)

    def test_vcache_unwritable_returns_none(self):
        with mock.patch.dict(os.environ, {"CODE_INDEX_CACHE": "/proc/nope/x/vectors.db"}):
            self.assertIsNone(ask_index.vcache())

    def test_cache_path_follows_workspace(self):
        ws = os.path.join(self.root, "ws")
        wt = os.path.join(ws, ".wt", "feat", "sub")
        os.makedirs(wt)
        Path(ws, "pipeline.json").write_text("{}", encoding="utf-8")
        with mock.patch.dict(os.environ):
            os.environ.pop("CODE_INDEX_CACHE")
            want = os.path.join(ws, ".code-index", "vectors.db")
            self.assertEqual(ask_index.cache_path(ws), want)
            self.assertEqual(ask_index.cache_path(wt), want)  # a worktree shares the project's cache
            self.assertEqual(ask_index.cache_path(self.root), os.path.join(ask_index.HOME, ".code-cache", "vectors.db"))  # no workspace above
            cc = ask_index.vcache(wt)
            self.assertIsNotNone(cc)
            cc.close()
            self.assertEqual(Path(ws, ".code-index", ".gitignore").read_text(encoding="utf-8"), "*\n")
        with mock.patch.dict(os.environ, {"CODE_INDEX_CACHE": "/x/v.db"}):
            self.assertEqual(ask_index.cache_path(ws), "/x/v.db")

    def test_embedder_without_library_is_none(self):
        ask_index._emb.clear()
        with mock.patch.dict(sys.modules, {"fastembed": None}):
            self.assertIsNone(ask_index.embedder())
        self.assertIsNone(ask_index.embedder())  # cached

    def test_embedder_with_library(self):
        ask_index._emb.clear()
        fake: Any = types.ModuleType("fastembed")  # Any: the stub gets TextEmbedding set at runtime
        fake.TextEmbedding = lambda name, cache_dir=None, **_kw: ("model", name, cache_dir)
        with mock.patch.dict(sys.modules, {"fastembed": fake}):
            self.assertEqual(ask_index.embedder()[:2], ("model", ask_index.ASK_EMBED_MODEL))

    def test_vector_ranked(self):
        ask_index.refresh(self.root)
        con = ask_index.connect(self.root)
        with mock.patch.object(ask_index, "vectors_usable", return_value=True):
            self.assertEqual(ask_index.vector_ranked(con, "q"), [])  # no embedder
        self.use_embedder()
        self.assertEqual(ask_index.vector_ranked(con, "q"), [])  # no vectors yet
        ask_index.embed_pending(con, self.root)
        self.assertEqual(len(ask_index.vector_ranked(con, "daily cap", n=2)), 2)


class RetrieveTests(Base):
    def setUp(self):
        super().setUp()
        Path(self.root, "tests").mkdir()
        Path(self.root, "tests", "test_app.py").write_text("def test_daily_cap():\n    assert daily_cap(1)\n", encoding="utf-8")
        ask_index.refresh(self.root)

    def test_symbol_hit_ranks_first(self):
        out = ask_code.retrieve(self.root, ["daily_cap"], [], "")
        self.assertEqual(out[0]["path"], "app.py")
        self.assertEqual(out[0]["score"], 100)
        self.assertEqual(out[0]["why"], "symbol function daily_cap")
        self.assertEqual(set(out[0]), {"path", "start", "end", "score", "why"})

    def test_partial_symbol_scores_40(self):
        out = ask_code.retrieve(self.root, ["daily"], [], "")
        top = [c for c in out if c["why"].startswith("symbol")]
        self.assertTrue(top)
        self.assertEqual(top[0]["score"], 40)

    def test_keywords_and_question_only(self):
        out = ask_code.retrieve(self.root, [], ["billing"], "who charges billing")
        self.assertEqual(out[0]["why"], "keyword")
        self.assertLessEqual(out[0]["score"], 20)
        self.assertIn("app.py", [c["path"] for c in out])

    def test_noise_ranks_below_source(self):
        paths = [c["path"] for c in ask_code.retrieve(self.root, [], ["daily", "cap"], "")]
        self.assertLess(paths.index("app.py"), paths.index("tests/test_app.py"))

    def test_limit_and_empty(self):
        self.assertEqual(len(ask_code.retrieve(self.root, [], ["daily"], "", limit=1)), 1)
        self.assertEqual(ask_code.retrieve(self.root, [], [], ""), [])

    def test_vector_fusion_adds_meaning_hits(self):
        self.use_embedder()
        con = ask_index.connect(self.root)
        ask_index.embed_pending(con, self.root)
        con.close()
        out = ask_code.retrieve(self.root, [], ["zzzunmatched"], "zzz", limit=10)
        self.assertTrue(out)
        self.assertTrue(all(c["why"] == "meaning" for c in out))
        out2 = ask_code.retrieve(self.root, ["daily_cap"], [], "daily cap", limit=10)
        self.assertEqual(out2[0]["why"], "symbol function daily_cap")

    def test_partly_embedded_index_ranks_as_without_vectors(self):
        plain = ask_code.retrieve(self.root, [], ["billing"], "who charges billing")
        self.use_embedder()
        with contextlib.closing(ask_index.connect(self.root)) as con:
            ask_index.embed_pending(con, self.root)
            full = ask_code.retrieve(self.root, [], ["billing"], "who charges billing")
            con.execute("delete from vecs where id = (select min(id) from vecs)")
            con.commit()
            self.assertFalse(ask_index.vectors_usable(con))
            self.assertEqual(ask_code.retrieve(self.root, [], ["billing"], "who charges billing"), plain)
            self.assertNotEqual(full, plain)
            with mock.patch.object(ask_index, "ASK_MAX_PENDING_SHARE", 0.9):  # nearly complete: the vectors count again
                self.assertTrue(ask_index.vector_ranked(con, "who charges billing"))

    def test_build_order_favours_no_length(self):
        items = [((n,), "x" * n, hashlib.sha1(str(n).encode(), usedforsecurity=False).hexdigest()) for n in range(1, 2001)]
        order = chunks.build_order(items)
        self.assertEqual(sorted(order), sorted(items))
        first = [len(t) for _, t, _ in order[: chunks.ORDER_WINDOW]]
        self.assertGreater(max(first), 1900)
        self.assertLess(abs(sum(first) / len(first) - 1000), 150)

    def test_vocabulary_and_seen_names(self):
        names, stems = ask_code.vocabulary(self.root)
        self.assertIn("daily", names)
        self.assertIn("billing", names)
        self.assertNotIn("test", stems)
        self.assertIn("app", stems)
        out = ask_code.retrieve(self.root, ["daily_cap"], [], "")
        self.assertIn("daily_cap", ask_code.seen_names(self.root, out))


class AskTests(Base):
    def test_no_model(self):
        r = ask_code.ask(self.root, "daily cap", model=False)
        self.assertEqual(r["answer"][0]["path"], "app.py")
        self.assertFalse(r["idk"])
        self.assertEqual(r["reindexed"], 2)
        self.assertEqual(r["queries"], [{"symbols": [], "keywords": ["daily", "cap"]}])
        self.assertLessEqual(len(r["answer"]), 3)

    def test_no_model_idk(self):
        r = ask_code.ask(self.root, "zzzqqq", model=False)
        self.assertEqual((r["answer"], r["idk"], r["closest"]), ([], True, []))

    def test_model_hit_first_batch(self):
        with (
            mock.patch.object(askmodel, "translate", return_value=(["daily_cap"], ["quota"])) as tr,
            mock.patch.object(askmodel, "judge", side_effect=lambda root, q, part: [0]),
        ):
            r = ask_code.ask(self.root, "daily cap", model=True, rounds=2)
        tr.assert_called_once()
        self.assertFalse(r["idk"])
        self.assertEqual(len(r["answer"]), 1)
        self.assertEqual(r["closest"], [])
        self.assertEqual(r["queries"][0]["symbols"], ["daily_cap"])
        self.assertTrue(ask_index.LAST["all"])

    def test_model_hit_dropped_without_query_term(self):
        with (
            mock.patch.object(askmodel, "translate", return_value=(["zzz"], ["qqq"])),
            mock.patch.object(askmodel, "judge", side_effect=lambda root, q, part: list(range(len(part)))),
            mock.patch.object(askmodel, "snippet", return_value="nothing relevant"),
        ):
            r = ask_code.ask(self.root, "unrelated words", model=True, rounds=1)
        self.assertTrue(r["idk"])
        self.assertEqual(r["answer"], [])

    def test_second_round_uses_seen_names(self):
        calls = []

        def tr(q, vocab=None, seen=None):
            calls.append((q, vocab, seen))
            return (["daily_cap"], []) if len(calls) > 1 else (["nothing"], [])

        with (
            mock.patch.object(askmodel, "translate", side_effect=tr),
            mock.patch.object(askmodel, "judge", side_effect=lambda root, q, part: [0] if len(calls) > 1 else []),
        ):
            r = ask_code.ask(self.root, "daily cap", model=True, rounds=2, batch=1, depth=3)
        self.assertEqual(len(calls), 2)
        self.assertIn("first attempt found nothing", calls[1][0])
        self.assertIsNotNone(calls[1][1])
        self.assertEqual(len(r["queries"]), 2)

    def test_model_idk_returns_closest(self):
        with (
            mock.patch.object(askmodel, "translate", return_value=(["daily_cap"], [])),
            mock.patch.object(askmodel, "judge", return_value=[]),
        ):
            r = ask_code.ask(self.root, "daily cap", model=True, rounds=1)
        self.assertTrue(r["idk"])
        self.assertTrue(r["closest"])
        self.assertLessEqual(len(r["closest"]), 3)


class MainTests(Base):
    def run_main(self, args, **env):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = ask_code.main(args)
        return rc, out.getvalue(), err.getvalue()

    def test_help_exits_with_doc(self):
        for a in ([], ["-h"], ["--help"]):
            with self.assertRaises(SystemExit) as cm:
                ask_code.main(a)
            self.assertEqual(cm.exception.code, ask_code.__doc__)

    def test_plain_answer(self):
        rc, out, err = self.run_main(["daily cap", "--root", self.root, "--no-model"])
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("app.py:"), out)
        self.assertEqual(err, "")

    def test_json(self):
        rc, out, _ = self.run_main(["--root", self.root, "daily cap", "--no-model", "--json"])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["answer"][0]["path"], "app.py")

    def test_idk(self):
        rc, out, _ = self.run_main(["zzzqqq", "--root", self.root, "--no-model"])
        self.assertEqual((rc, out.splitlines()[0]), (1, "IDK: nothing in the index answers this with confidence."))

    def test_idk_lists_closest(self):
        fake = {**NO_ANSWER, "closest": [{"path": "a.py", "start": 1, "end": 5, "why": "keyword"}]}
        with mock.patch.object(ask_code, "ask", return_value=fake):
            rc, out, _ = self.run_main(["q", "--root", self.root, "--no-model"])
        self.assertEqual(rc, 1)
        self.assertIn("  closest (unverified): a.py:1-5  keyword", out)

    def test_index_mode(self):
        rc, out, _ = self.run_main(["--index", "--root", self.root])
        self.assertEqual(rc, 0)
        self.assertRegex(out, r"^indexed \d+ chunks, 0 embedded, in \d+s\n$")
        rc, _, _ = self.run_main(["--index", "--reindex", "--root", self.root])
        self.assertEqual(rc, 0)

    def test_reindex_then_query(self):
        rc, _, _ = self.run_main(["daily", "--root", self.root, "--no-model", "--reindex"])
        self.assertEqual(rc, 0)

    def test_careful_sets_judge_think_and_env_think_is_per_call(self):
        with mock.patch.object(askmodel, "strata_up", return_value=True), mock.patch.object(ask_code, "ask", return_value=NO_ANSWER):
            self.run_main(["x", "--root", self.root, "--careful"], ASK_CODE_THINK="translate")
            self.assertEqual(askmodel.THINK, {"translate", "judge"})
            self.run_main(["x", "--root", self.root], ASK_CODE_THINK="")
            self.assertEqual(askmodel.THINK, set())

    def test_no_model_never_loads_the_client(self):
        with mock.patch.dict(sys.modules, {"localmodel.askmodel": None}):
            rc, out, _ = self.run_main(["daily cap", "--root", self.root, "--no-model"])
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("app.py:"))

    def test_no_root_uses_find_root(self):
        with mock.patch.object(ask_code, "find_root", return_value=self.root) as fr:
            rc, _, _ = self.run_main(["daily", "--no-model"])
        fr.assert_called_once()
        self.assertEqual(rc, 0)

    def test_no_model_reachable_falls_back(self):
        with (
            mock.patch.object(askmodel, "strata_up", return_value=False),
            mock.patch.object(ask_code.os.path, "exists", side_effect=lambda p: False if p == "/data/state" else os.path.lexists(p)),
        ):
            rc, _, err = self.run_main(["daily", "--root", self.root], STRATA_URL="")
        self.assertEqual(rc, 0)
        self.assertIn("(no local model reachable: no model checked these results)", err)

    def test_model_expected_waits(self):
        with (
            mock.patch.object(askmodel, "strata_up", return_value=False),
            mock.patch.object(askmodel, "wait_strata", return_value=True) as ws,
            mock.patch.object(ask_code, "ask", return_value=NO_ANSWER) as ak,
        ):
            rc, _, err = self.run_main(["daily", "--root", self.root], STRATA_URL="http://x", STRATA_WAIT_TRIES="5")
        ws.assert_called_once_with(5)
        self.assertTrue(ak.call_args.kwargs["model"])
        self.assertEqual((rc, err), (1, ""))

    def test_model_up_uses_model(self):
        with mock.patch.object(askmodel, "strata_up", return_value=True), mock.patch.object(ask_code, "ask", return_value=NO_ANSWER) as ak:
            self.run_main(["daily", "--root", self.root])
        self.assertTrue(ak.call_args.kwargs["model"])

    def test_busy_and_pending_notices(self):
        def fake_ask(*a, **k):
            ask_index.LAST["busy"] = True
            ask_index.LAST["pending"] = 7
            ask_index.LAST["build"] = "being built in the background"
            return {**NO_ANSWER, "idk": False, "answer": [{"path": "a.py", "start": 1, "end": 2, "why": "keyword"}]}

        with mock.patch.object(ask_code, "ask", side_effect=fake_ask):
            rc, out, err = self.run_main(["q", "--root", self.root, "--no-model"])
        self.assertEqual(out, "a.py:1-2  keyword\n")
        self.assertIn("being built right now by another process", err)
        self.assertIn("semantic index incomplete: 7 chunks not embedded yet, being built in the background", err)
        self.assertEqual(rc, 0)

    def test_question_skips_root_value(self):
        with mock.patch.object(ask_code, "ask", return_value=NO_ANSWER) as ak:
            self.run_main(["--root", self.root, "--no-model", "my question"])
        self.assertEqual(ak.call_args.args[1], "my question")
        with mock.patch.object(ask_code, "ask", return_value=NO_ANSWER) as ak:
            self.run_main(["--root", self.root, "--no-model"])
        self.assertEqual(ak.call_args.args[1], "")


class SmallHelperTests(Base):
    def test_find_root(self):
        sub = os.path.join(self.root, "a", "b")
        os.makedirs(sub)
        os.makedirs(os.path.join(self.root, ".code-index"))
        self.assertEqual(ask_code.find_root(sub), self.root)

    def test_embedder_reports_a_load_failure_but_not_a_missing_library(self):  # audit: broad except reports through swallowed
        fake: Any = types.ModuleType("fastembed")  # Any: the stub gets TextEmbedding set at runtime
        fake.TextEmbedding = mock.Mock(side_effect=RuntimeError("model files unreadable"))
        with mock.patch.dict(sys.modules, {"fastembed": fake}), mock.patch.dict(ask_index._emb, clear=True), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertIsNone(ask_index.embedder())
        self.assertIn("swallowed in ask_code.embedder: RuntimeError", err.getvalue())
        with mock.patch.dict(sys.modules, {"fastembed": None}), mock.patch.dict(ask_index._emb, clear=True), contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertIsNone(ask_index.embedder())
        self.assertEqual(err.getvalue(), "")

    def test_words_and_spans(self):
        self.assertEqual(ask_index.words("refreshQueue the daily_cap"), ["refresh", "queue", "daily", "cap"])
        self.assertEqual(ask_index.spans_for(["x"] * 65, None), [(1, 30), (31, 60), (61, 65)])
        lines = ["# c", "def a():", "    pass", "", "", "", "", "", "def b():", "    pass"]
        self.assertEqual(ask_index.spans_for(lines, {2, 9}), [(1, 10)])  # 2-line tail joins the previous chunk

    def test_jsonobj_and_snippet(self):
        self.assertEqual(askmodel.jsonobj('noise {"a": 1} tail'), {"a": 1})
        self.assertEqual(askmodel.jsonobj("{bad"), {})
        self.assertEqual(askmodel.jsonobj("none"), {})
        Path(self.root, "f.txt").write_text("\n".join(f"l{i}" for i in range(1, 30)), encoding="utf-8")
        s = askmodel.snippet(self.root, {"path": "f.txt", "start": 2, "end": 3})
        self.assertEqual(s.splitlines()[0], "l2")
        self.assertEqual(len(s.splitlines()), 12)
        self.assertEqual(askmodel.snippet(self.root, {"path": "nope.txt", "start": 1, "end": 2}), "")


class BrokenFileTests(unittest.TestCase):
    def test_broken_symlink_is_skipped_by_scan(self):  # a dangling x.py must not crash the indexer
        with tempfile.TemporaryDirectory() as root:
            open(os.path.join(root, "ok.py"), "w").close()
            os.symlink(os.path.join(root, "gone"), os.path.join(root, "x.py"))
            now, _, _ = ask_index._scan_files(None, root, {})
        self.assertIn("ok.py", now)
        self.assertNotIn("x.py", now)

    def test_missing_ctags_degrades_to_no_symbols(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(ask_index.ctags, "tags", side_effect=FileNotFoundError("ctags")):
            self.assertEqual(ask_index._store_symbols(None, root, ["a.py"]), {})


if __name__ == "__main__":
    unittest.main()
