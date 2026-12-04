"""ask_code split: the indexing group moved to search.ask_index; ask_code keeps retrieval, ask and main and re-exports every name it had.

Characterization pins on fixtures (words, spans_for, _interleave, cache_path) and size bounds for both modules.
"""

import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from search import ask_code, ask_index

# every module-level name ask_code had before the split; callers (localdev, codesrv, local, tests) still reach them through ask_code
PUBLIC_NAMES = [
    "SKIP_DIRS",
    "KEEP_DOT_DIRS",
    "NOISE",
    "EXTS",
    "CHUNK",
    "STOP",
    "words",
    "_PerThread",
    "LAST",
    "SCHEMA",
    "CODE_EXT",
    "FUNC_KINDS",
    "COMMENT",
    "GENERIC",
    "connect",
    "source_files",
    "_leading_comment_start",
    "_append_piece",
    "spans_for",
    "EMBED_MODEL",
    "EMBED_CHARS",
    "_emb",
    "embedder",
    "cache_path",
    "vcache",
    "_pending_items",
    "_cached_vectors",
    "embed_pending",
    "vector_ranked",
    "refresh",
    "_scan_files",
    "_drop_files",
    "_store_symbols",
    "_store_chunks",
    "_refresh",
    "find_root",
    "vocabulary",
    "seen_names",
    "_bm25",
    "_symbol_hits",
    "_interleave",
    "_vector_fusion",
    "_rank_boosted",
    "_rank_fused",
    "retrieve",
    "query",
    "_model",
    "_judge_batches",
    "_retry_terms",
    "_ask_result",
    "_ask_setup",
    "ask",
    "_build_index",
    "_use_model",
    "_print_notices",
    "_print_result",
    "main",
]

# the indexing group: lives in ask_index, ask_code re-exports the very same objects
INDEX_NAMES = [
    "_PerThread",
    "LAST",
    "connect",
    "source_files",
    "_leading_comment_start",
    "_append_piece",
    "spans_for",
    "embedder",
    "cache_path",
    "vcache",
    "_pending_items",
    "_cached_vectors",
    "embed_pending",
    "vector_ranked",
    "refresh",
    "_scan_files",
    "_drop_files",
    "_store_symbols",
    "_store_chunks",
    "_refresh",
    "words",
]

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _lines(mod):
    with open(mod.__file__, encoding="utf-8") as fh:
        return len(fh.read().splitlines())


class SplitNamesTest(unittest.TestCase):
    def test_every_old_name_importable_from_ask_code(self):
        missing = [n for n in PUBLIC_NAMES if not hasattr(ask_code, n)]
        self.assertEqual(missing, [])

    def test_index_names_are_the_same_objects(self):
        for n in INDEX_NAMES:
            self.assertIs(getattr(ask_code, n), getattr(ask_index, n), n)

    def test_ask_code_keeps_retrieval_side(self):
        for n in ("query", "retrieve", "ask", "main", "find_root", "_interleave", "seen_names"):
            self.assertEqual(getattr(ask_code, n).__module__, "search.ask_code", n)


class SizeTest(unittest.TestCase):
    def test_both_modules_under_500_lines(self):
        self.assertLess(_lines(ask_code), 500)
        self.assertLess(_lines(ask_index), 500)

    def test_no_new_module_over_500_lines(self):
        for name in os.listdir(os.path.join(TOOLS, "search")):
            if name.endswith(".py"):
                with open(os.path.join(TOOLS, "search", name), encoding="utf-8") as fh:
                    self.assertLess(len(fh.read().splitlines()), 500, name)


class PinsTest(unittest.TestCase):
    def test_words_splits_identifiers_and_drops_stop_words(self):
        self.assertEqual(ask_code.words("refreshQueue"), ["refresh", "queue"])
        self.assertEqual(ask_code.words("daily_cap"), ["daily", "cap"])
        self.assertEqual(ask_code.words("the_cache"), ["cache"])

    def test_spans_for_fixed_windows_without_symbols(self):
        self.assertEqual(ask_code.spans_for(["x"] * 70, []), [(1, 30), (31, 60), (61, 70)])

    def test_spans_for_one_chunk_per_symbol(self):
        self.assertEqual(ask_code.spans_for(["x"] * 20, [1]), [(1, 20)])

    def test_interleave_keeps_order_and_drops_repeats(self):
        self.assertEqual(ask_code._interleave([1, 2, 3], [10, 2, 30]), [1, 10, 2, 3, 30])

    def test_cache_path_env_wins(self):
        with mock.patch.dict(os.environ, {"CODE_INDEX_CACHE": "/x/vec.db"}):
            self.assertEqual(ask_code.cache_path("/anywhere"), "/x/vec.db")

    def test_cache_path_under_workspace_with_pipeline_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            open(os.path.join(tmp, "pipeline.json"), "w", encoding="utf-8").close()
            sub = os.path.join(tmp, "repo", "src")
            os.makedirs(sub)
            with mock.patch.dict(os.environ, {}, clear=False):
                os.environ.pop("CODE_INDEX_CACHE", None)
                self.assertEqual(ask_index.cache_path(sub), os.path.join(tmp, ".code-index", "vectors.db"))


if __name__ == "__main__":
    unittest.main()
