"""The vectors are built in the background: no query, merge step or planning step embeds a chunk or waits for one."""

import contextlib
import io
import os
import signal
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from search import ask_code, ask_index, vector_build

SLOW_PYTHON = """#!/bin/sh
echo "$$ $(ps -o sid= -p $$) $*" > "$BUILD_SEEN"
exec sleep 60
"""


class NoEmbedding:
    """A model that ranks a question and fails the test when a chunk is embedded."""

    def embed(self, *_a, **_kw):
        raise AssertionError("a query embedded chunks")

    def query_embed(self, _q):
        raise AssertionError("no vectors: nothing to compare")


class VectorBuild(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = os.path.join(tmp.name, "repo")
        os.makedirs(self.root)
        Path(self.root, "a.py").write_text("def daily_cap():\n    return 1\n", encoding="utf-8")
        self.python = os.path.join(tmp.name, "python")
        self.seen = os.path.join(tmp.name, "seen")
        Path(self.python).write_text(SLOW_PYTHON, encoding="utf-8")
        os.chmod(self.python, 0o755)
        self.started: list[str] = []
        self.answer = "being built in the background"
        for p in (
            mock.patch.dict(os.environ, {"ASK_CODE_PY": self.python, "BUILD_SEEN": self.seen, "CODE_INDEX_CACHE": os.path.join(tmp.name, "v.db")}),
            mock.patch.object(vector_build, "ASK_BUILD_LOCK", os.path.join(tmp.name, "home", "build.lock")),
            mock.patch.object(vector_build, "free_mb", return_value=100_000.0),
            mock.patch.dict(ask_index._emb, {"m": NoEmbedding()}),
            mock.patch.dict(sys.modules, {"numpy": mock.Mock()}),
        ):
            p.start()
            self.addCleanup(p.stop)

    def build(self, root):
        self.started.append(root)
        return self.answer

    def run_main(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            ask_code.main([*args, "--root", self.root], self.build)
        return out.getvalue(), err.getvalue()

    def test_a_query_embeds_nothing_and_asks_for_the_build(self):
        out, err = self.run_main("where is the daily cap", "--no-model")
        self.assertIn("a.py:1", out)
        self.assertIn("1 chunks not embedded yet, being built in the background; ranked on keywords and symbols alone until then", err)
        self.assertEqual(self.started, [self.root])

    def test_index_embeds_nothing_and_asks_for_the_build(self):
        out, _ = self.run_main("--index")
        self.assertRegex(out, r"^indexed 1 chunks, 0 embedded, in \d+s; the others: being built in the background\n$")
        self.assertEqual(self.started, [self.root])

    def test_nothing_is_started_when_every_chunk_has_a_vector(self):
        ask_index.refresh(self.root)
        with contextlib.closing(ask_index.connect(self.root)) as con:
            con.execute("insert into vecs select id, x'00' from spans")
            con.commit()
        self.run_main("--index")
        self.assertEqual(self.started, [])

    def test_start_returns_at_once_and_the_build_has_its_own_session(self):
        ask_index.refresh(self.root)
        began = time.monotonic()
        self.assertEqual(vector_build.start(self.root), "being built in the background")
        self.assertLess(time.monotonic() - began, 10)
        deadline = time.monotonic() + 30
        while not (os.path.exists(self.seen) and Path(self.seen).read_text(encoding="utf-8").strip()) and time.monotonic() < deadline:
            time.sleep(0.02)
        pid, sid, args = Path(self.seen).read_text(encoding="utf-8").split(None, 2)
        self.addCleanup(os.waitpid, int(pid), 0)
        self.addCleanup(os.kill, int(pid), signal.SIGKILL)
        self.assertEqual(pid, sid)
        self.assertIn(f"vector_build.py {self.root}", args)

    def test_no_start_with_little_memory_beside_another_build_or_without_the_library(self):
        ask_index.refresh(self.root)
        with mock.patch.object(vector_build, "free_mb", return_value=2_900.0):
            self.assertIn("too little free memory", vector_build.start(self.root))
        with vector_build._only_build() as mine:
            self.assertTrue(mine)
            self.answer = vector_build.start(self.root)
        self.assertEqual(self.answer, "a build is already running on this host")
        self.assertIn(self.answer, self.run_main("where is the daily cap", "--no-model")[1])
        self.assertIn(self.answer, self.run_main("--index")[0])
        with mock.patch.dict(os.environ, {"ASK_CODE_PY": "/nonexistent/python"}):
            self.assertEqual(vector_build.start(self.root), "")
        self.assertFalse(os.path.exists(self.seen))

    def test_build_runs_at_the_lowest_priority_and_leaves_a_missing_index_alone(self):
        with mock.patch.object(vector_build.os, "nice") as nice:
            self.assertEqual(vector_build.main(self.root), 0)
        nice.assert_called_once_with(vector_build.LOWEST_PRIORITY)
        self.assertFalse(os.path.exists(os.path.join(self.root, ".code-index")))


if __name__ == "__main__":
    unittest.main()
