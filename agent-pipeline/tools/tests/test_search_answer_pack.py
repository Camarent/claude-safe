"""The answer pack of `lp find`, the split of a long request and the records of earlier tasks, on the synthetic shop project."""

import contextlib
import io
import json
import os
import sqlite3
import sys
import threading
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from search import ask_code, ask_index, history, pack, rank, request
from tests.support.search_repo import RECORDS_AT, SearchRepoCase, write_records
from tests.support.tmpdirs import tracked_mkdtemp

SIZE = pack.Size(chars=4000, slices=2, slice_lines=6, code=6, tests=4, docs=2)


class PackTest(SearchRepoCase):
    def setUp(self):
        super().setUp()
        ask_index.refresh(self.root)
        self.con = self.enterContext(contextlib.closing(ask_index.connect(self.root)))

    def pack(self, question, size=SIZE):
        return pack.pack(self.con, self.root, rank.rank(self.con, self.root, [question]), size)

    def test_definition_with_uses_tests_and_docs_and_no_import_block(self):
        text = self.pack("what a customer owes: total_due")
        block = text.split("\nshop/", 1)[0]
        self.assertRegex(block, r"^shop/billing/invoice\.py:5-\d+  function total_due\n  5: def total_due\(order\):\n")
        self.assertNotIn("import rate_for", block)
        self.assertIn("  used in: shop/mail/receipt.py:6", block)
        self.assertIn("  tests: tests/test_invoice.py:5", block)
        self.assertIn("  docs: docs/billing.md:3  Totals", block)

    def test_tests_and_docs_stand_in_their_own_part(self):
        text = self.pack("total_due adds the tax")
        self.assertIn("\ntests:\n  tests/: test_invoice.py\n", text)
        self.assertIn("\ndocs:\n  docs/billing.md:", text)

    def test_listed_files_reads_back_what_the_pack_names(self):
        text = self.pack("total_due adds the tax")
        named = pack.listed_files(text)
        self.assertEqual(named[0], "shop/billing/invoice.py")
        self.assertLessEqual({"shop/mail/receipt.py", "tests/test_invoice.py", "docs/billing.md", "shop/tax.py"}, set(named))
        self.assertLessEqual(set(named), set(self.shop["files"]))

    def test_size_is_kept(self):
        for chars in (0, 120, 700):
            with self.subTest(chars=chars):
                self.assertLessEqual(len(self.pack("total_due", pack.Size(chars, 2, 6, 6, 4, 2))), chars)

    def test_a_file_removed_since_the_index_is_no_failure(self):
        os.remove(os.path.join(self.root, "shop/billing/invoice.py"))
        self.assertIn("shop/billing/invoice.py:", self.pack("total_due"))

    def test_a_search_waits_while_the_background_build_writes(self):
        writer = sqlite3.connect(os.path.join(self.root, ".code-index", "index.db"), isolation_level=None, check_same_thread=False)
        self.addCleanup(writer.close)
        writer.execute("begin exclusive")
        with mock.patch.object(ask_index, "tool_setting", return_value=0.05), self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
            ask_index.connect(self.root)
        done = threading.Timer(0.3, writer.execute, ("rollback",))
        done.start()
        self.addCleanup(done.join)
        with mock.patch.object(ask_index, "tool_setting", return_value=20) as limit, contextlib.closing(ask_index.connect(self.root)) as con:
            self.assertTrue(con.execute("select 1 from files").fetchone())
        limit.assert_called_once_with("ASK_DB_TIMEOUT_S")

    def test_a_common_name_lists_no_uses(self):
        self.con.executemany("insert into symbols(path, line, kind, name, scope) values (?, 1, 'function', 'total_due', '')", [("a",), ("b",), ("c",)])
        self.assertEqual(pack.uses(self.con, "total_due", "shop/billing/invoice.py", 5), [])

    def test_a_named_file_comes_first(self):
        for name in ("web/src/theme.ts", "theme.ts"):
            with self.subTest(name=name):
                self.assertEqual(rank.rank(self.con, self.root, [f"the cart, see {name}"])[0].path, "web/src/theme.ts")


class RankTest(SearchRepoCase):
    """Each signal alone: the question fits its file by this signal and by no other one."""

    def setUp(self):
        super().setUp()
        ask_index.refresh(self.root)
        self.con = self.enterContext(contextlib.closing(ask_index.connect(self.root)))

    def paths(self, *questions, **how):
        return [h.path for h in rank.rank(self.con, self.root, list(questions), **how)]

    def near(self, *paths):
        """Stands in for the embedder: the chunks of PATHS[n] are the ones closest in meaning to question n."""
        chunks = [[i for (i,) in self.con.execute("select id from spans where path=?", (p,))] for p in paths]
        return mock.patch.object(rank, "nearest", return_value=chunks)

    def test_fuse_keeps_the_order_of_a_list(self):
        self.assertEqual(rank.fuse([(1.0, ["a", "b", "c"])]), ["a", "b", "c"])

    def test_fuse_counts_the_place_in_a_list(self):
        self.assertEqual(rank.fuse([(1.0, ["first", "second"]), (0.99, ["other"])]), ["first", "other", "second"])

    def test_fuse_counts_the_weight_of_a_list(self):
        self.assertEqual(rank.fuse([(1.0, ["a"]), (2.0, ["b"])]), ["b", "a"])

    def test_fuse_adds_up_what_several_lists_say(self):
        self.assertEqual(rank.fuse([(1.0, ["a", "b"]), (1.0, ["c", "b"])])[0], "b")

    def test_meaning(self):
        with self.near("web/src/theme.ts"):
            self.assertEqual(self.paths("qqq"), ["web/src/theme.ts"])

    def test_meaning_weighs_as_much_as_the_words(self):
        with self.near("web/src/theme.ts"):  # one signal each: the words come first in the list of signals, a heavier meaning would pass them
            self.assertEqual(self.paths("shelves")[:2], ["stock/warehouse.go", "web/src/theme.ts"])

    def test_words_of_the_code(self):
        self.assertEqual(self.paths("shelves")[0], "stock/warehouse.go")

    def test_words_of_the_path(self):
        self.assertIn("web/src/login.ts", self.paths("login"))

    def test_files_edited_together(self):
        self.assertEqual(self.paths("format_address")[0], "label/src/address.rs")
        self.assertIn("stock/warehouse.go", self.paths("format_address"))
        self.assertNotIn("stock/warehouse.go", self.paths("format_address", before=RECORDS_AT))

    def test_the_whole_text_counts_double(self):
        with self.near("web/src/theme.ts", "web/src/cart.ts"):
            self.assertEqual(self.paths("qqq", "qqqq"), ["web/src/theme.ts", "web/src/cart.ts"])
        with self.near("web/src/cart.ts", "web/src/theme.ts", "web/src/theme.ts", "web/src/theme.ts"):  # three parts that agree beat it
            self.assertEqual(self.paths("qqq", "qqqq", "qqqqq", "qqqqqq"), ["web/src/theme.ts", "web/src/cart.ts"])
        with self.near("stock/warehouse.go", "web/src/theme.ts"), mock.patch.object(rank, "_rank") as one:
            one.side_effect = [[rank.Hit("x", ()), rank.Hit("whole", ())], [rank.Hit("part", ())]]
            self.assertEqual(self.paths("a", "b"), ["x", "whole", "part"])  # its second file still passes the first one of a part

    def test_a_named_file_outside_the_index_is_given_when_it_exists(self):
        for path in (".github/workflows/ci.yml", "Dockerfile", "db/schema.sql"):
            full = Path(self.root, path)
            full.parent.mkdir(parents=True, exist_ok=True)
            full.write_text("x\n", encoding="utf-8")
            with self.subTest(path=path):
                self.assertEqual(self.paths(f"Change ./{path}.")[0], path)
                text = pack.pack(self.con, self.root, rank.rank(self.con, self.root, [f"see `{path}`, please"]), SIZE)
                self.assertIn(path, pack.listed_files(text))

    def test_other_words_and_places_are_not_taken_for_a_file(self):
        Path(self.root, "run").write_text("x\n", encoding="utf-8")
        Path(self.root, "node_modules").mkdir()
        Path(self.root, "node_modules", "x.yml").write_text("x\n", encoding="utf-8")
        outside = os.path.join(os.pardir, os.path.basename(self.root), "run")
        self.assertEqual(rank._named_files(self.root, f"run node_modules/x.yml {outside} gone.yml /etc/hosts e.g. web", []), [])


class DamagedIndexTest(SearchRepoCase):
    def setUp(self):
        super().setUp()
        ask_index.refresh(self.root)
        self.db = Path(self.root, ".code-index", "index.db")

    def ask(self):
        with contextlib.redirect_stderr(io.StringIO()) as err:
            return ask_code.ask(self.root, "total_due", model=False)["pack"], err.getvalue()

    def test_a_damaged_index_is_built_again_once(self):
        whole = self.db.read_bytes()
        for name, content in (("no database", b"x" * 8192), ("damaged pages", whole[:4096] + b"\xff" * (len(whole) - 4096)), ("cut off", whole[:5000])):
            with self.subTest(name=name):
                self.db.write_bytes(content)
                text, err = self.ask()
                self.assertIn("shop/billing/invoice.py:", text)
                self.assertIn("was damaged", err)
                self.assertEqual(self.ask()[1], "")

    def test_a_locked_index_is_kept(self):
        writer = sqlite3.connect(self.db, isolation_level=None)
        self.addCleanup(writer.close)
        writer.execute("begin exclusive")
        before = self.db.stat().st_ino
        with mock.patch.object(ask_index, "tool_setting", return_value=0.05), self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
            self.ask()
        self.assertEqual(self.db.stat().st_ino, before)


class RequestTest(SearchRepoCase):
    def test_short_question_stays_whole(self):
        self.assertEqual(request.questions(self.root, "where is the cart"), ["where is the cart"])

    def test_parts_are_items_headings_and_paragraphs_of_some_length(self):
        text = "# One heading of six whole words\nA paragraph that goes on\nover two lines\n\n- short item\n- an item that has enough words here\n"
        self.assertEqual(
            request.parts(text), ["One heading of six whole words", "A paragraph that goes on over two lines", "an item that has enough words here"]
        )

    def test_rules_of_earlier_requests_are_left_out_and_cited_docs_are_read(self):
        rule = "- Every change has a test that fails without it\n"
        Path(self.root, ".work", "first", "request.md").write_text(f"- An earlier wish with six words\n{rule}", encoding="utf-8")
        text = f"- The label shows the barcode, see docs/parcels.md\n- The cart is empty after the payment\n{rule}"
        asked = request.questions(self.root, text)
        self.assertEqual(asked[0], text)
        self.assertNotIn(rule[2:].strip(), asked)
        self.assertIn("A parcel label has an address block and a barcode.", asked)
        self.assertEqual(len(asked), 4)

    def test_the_request_itself_among_the_records_hides_nothing(self):
        text = "- The cart is empty after the payment\n- The theme is kept after a reload\n"
        Path(self.root, ".work", "first", "request.md").write_text(text, encoding="utf-8")
        self.assertEqual(len(request.questions(self.root, text)), 3)

    def test_a_cited_path_outside_the_project_is_not_read(self):
        self.assertEqual(request._cited_passages(self.root, "see ../../../etc/notes.md and /etc/hosts.md"), [])

    def test_a_short_pack_holds_fewer_files(self):
        for size in (ask_code.ANSWER_SIZE, ask_code.SHORT_SIZE, ask_code.REQUEST_SIZE):
            self.assertLessEqual(size.chars, 10000)
        text = "- The cart is empty after the payment\n- Parcels carry a longer barcode than before\n"
        with mock.patch.object(pack, "pack", return_value="x") as made:
            for how in ({}, {"short": True}):
                ask_code.ask(self.root, text, model=False, **how)
        self.assertEqual([c.args[-1] for c in made.call_args_list], [ask_code.REQUEST_SIZE, ask_code.SHORT_SIZE])
        self.assertLess(ask_code.SHORT_SIZE.code, ask_code.REQUEST_SIZE.code)

    def test_a_request_finds_the_files_of_each_part(self):
        r = ask_code.ask(self.root, "- The cart is empty after the payment\n- Parcels carry a longer barcode than before\n", model=False)
        self.assertLessEqual({"web/src/cart.ts", "label/src/barcode.rs"}, set(pack.listed_files(r["pack"])))


class HistoryTest(SearchRepoCase):
    def files_of(self, text):
        ask_index.refresh(self.root)
        with contextlib.closing(ask_index.connect(self.root)) as con:
            return history.files_of_similar_tasks(con, rank.any_word(ask_index.words(text)))

    def test_files_of_similar_tasks(self):
        self.assertEqual(self.files_of("postage"), ["label/src/address.rs", "stock/warehouse.go"])

    def test_changed_and_removed_records_are_followed(self):
        self.files_of("postage")
        write_records(self.root, [{"stage": "first", "tasks": [{"id": "task-1", "title": "Cheaper postage for all", "edited": ["shop/tax.py"]}]}])
        self.assertEqual(self.files_of("postage"), ["shop/tax.py"])
        os.remove(os.path.join(self.root, ".work", "first", "metrics.jsonl"))
        self.assertEqual(self.files_of("postage"), [])

    def test_a_half_written_line_and_a_task_without_title_are_skipped(self):
        with open(os.path.join(self.root, ".work", "first", "metrics.jsonl"), "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ev": "scope", "task": "task-99", "edited": ["shop/tax.py"]}) + '\n{"ev": "scope", "task": "task-1", "edi')
        self.assertEqual(self.files_of("postage"), ["label/src/address.rs", "stock/warehouse.go"])

    def test_records_of_a_project_around_the_repo_are_not_used(self):
        repo = Path(self.root, "nested")
        repo.mkdir()
        self.assertIsNone(history.records_dir(repo))
        repo.joinpath(".git").mkdir()
        self.assertIsNone(history.records_dir(repo))

    def test_a_job_worktree_uses_the_records_of_its_checkout(self):
        tree = Path(tracked_mkdtemp())
        tree.joinpath(".git").write_text(f"gitdir: {self.root}/.git/worktrees/job\n", encoding="utf-8")
        self.assertEqual(history.records_dir(tree), os.path.join(self.root, ".work"))

    def test_edited_together(self):
        ask_index.refresh(self.root)
        with contextlib.closing(ask_index.connect(self.root)) as con:
            self.assertEqual(history.edited_together(con, ["label/src/address.rs"]), ["stock/warehouse.go"])
            self.assertEqual(history.edited_together(con, ["web/src/theme.ts"]), [])
