"""Symbol, text and index searches never enter another checkout of the same repo; `nav symbols` answers from the index; ctags leaves no file behind."""

import contextlib
import fcntl
import io
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import ENV_SCRATCH_DIR
from search import ask_index, checkouts, ctags, lsp, lsp_client

TOOLS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def git(cwd, *args):
    ident = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "-c", "protocol.file.allow=always")
    subprocess.run(["git", *ident, *args], cwd=cwd, check=True, capture_output=True, timeout=30)


def new_repo(top, name, body):
    """A repo at TOP with one commit of file NAME."""
    os.makedirs(top)
    git(top, "init", "-q")
    Path(top, name).write_text(body, encoding="utf-8")
    git(top, "add", "-A")
    git(top, "commit", "-qm", name)


def printed(fn, *args):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn(*args)
    return buf.getvalue()


class Sandbox(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = os.path.realpath(tmp.name)
        self.repo = os.path.join(self.tmp, "repo")
        new_repo(self.repo, "own.js", "function shared_name() {}\n")


class NestedCheckouts(Sandbox):
    """Each copy lies in a folder with an ordinary name, so only git can tell what it is."""

    def paths(self, root=None):
        return set(ask_index.source_files(root or self.repo))

    def assert_only_own_file_is_searched(self):
        self.assertEqual(self.paths(), {"own.js"})
        self.assertEqual(lsp_client.sources(self.repo, "js"), [os.path.join(self.repo, "own.js")])
        self.assertEqual(printed(lsp.symbols, "shared_name", self.repo, None), "own.js:1  function shared_name\n")
        self.assertNotIn("copies", printed(lsp.textrefs, "shared_name", self.repo, "js", set()))

    def test_linked_worktree_is_not_searched(self):
        git(self.repo, "worktree", "add", "-q", "copies/job", "-b", "job")
        self.assert_only_own_file_is_searched()

    def test_clone_with_commits_of_its_own_is_not_searched(self):
        git(self.repo, "clone", "-q", self.repo, "copies/clone")
        Path(self.repo, "copies/clone/more.js").write_text("function shared_name() {}\n", encoding="utf-8")
        git(os.path.join(self.repo, "copies/clone"), "add", "-A")
        git(os.path.join(self.repo, "copies/clone"), "commit", "-qm", "more")
        self.assert_only_own_file_is_searched()

    def test_folder_name_with_glob_characters_is_not_searched(self):
        git(self.repo, "worktree", "add", "-q", "copies/[a]*{b}", "-b", "job")
        self.assert_only_own_file_is_searched()

    def test_unrelated_nested_repo_and_submodule_are_searched(self):
        other = os.path.join(self.tmp, "other")
        new_repo(other, "lib.js", "function lib() {}\n")
        new_repo(os.path.join(self.repo, "nested"), "n.js", "function n() {}\n")
        git(self.repo, "submodule", "add", "-q", other, "sub")
        self.assertEqual(self.paths(), {"own.js", "nested/n.js", "sub/lib.js"})

    def test_search_from_a_worktree_reads_that_worktree(self):
        git(self.repo, "worktree", "add", "-q", "copies/job", "-b", "job")
        self.assertEqual(self.paths(os.path.join(self.repo, "copies/job")), {"own.js"})

    def test_workspace_folder_reads_the_main_checkout_and_not_its_worktree(self):
        git(self.repo, "worktree", "add", "-q", os.path.join(self.tmp, "job"), "-b", "job")
        self.assertEqual(self.paths(self.tmp), {"repo/own.js"})
        self.assertEqual(checkouts.nested(self.tmp, lambda n: n != ".git"), ["job"])


class SymbolsFromIndex(Sandbox):
    def test_index_answers_without_a_scan_and_sees_an_edit(self):
        ask_index.refresh(self.repo)
        Path(self.repo, "own.js").write_text("\nfunction shared_name() {}\nfunction new_name() {}\n", encoding="utf-8")
        with mock.patch.object(lsp, "_scan_hits", side_effect=AssertionError("scanned")):
            self.assertEqual(printed(lsp.symbols, "shared_name", self.repo, None), "own.js:2  function shared_name\n")
            self.assertEqual(printed(lsp.symbols, "NAME", self.repo, "js").count("\n"), 2)

    def test_unchanged_tree_is_not_parsed_again(self):
        ask_index.refresh(self.repo)
        with mock.patch.object(ctags, "tags", side_effect=AssertionError("parsed")):
            self.assertIn("own.js:1", printed(lsp.symbols, "shared_name", self.repo, None))

    def test_index_that_another_process_updates_is_not_trusted(self):
        ask_index.refresh(self.repo)
        Path(self.repo, "new.js").write_text("function shared_name() {}\n", encoding="utf-8")
        with open(os.path.join(self.repo, ".code-index", "lock"), "w", encoding="utf-8") as holder:
            fcntl.flock(holder, fcntl.LOCK_EX)
            self.assertIn("new.js:1  function shared_name", printed(lsp.symbols, "shared_name", self.repo, None))

    def test_name_the_index_does_not_hold_is_scanned_for(self):
        os.makedirs(os.path.join(self.repo, "vendor"))
        Path(self.repo, "vendor", "v.js").write_text("function vendored() {}\n", encoding="utf-8")
        ask_index.refresh(self.repo)
        self.assertEqual(printed(lsp.symbols, "vendored", self.repo, None), "vendor/v.js:1  function vendored\n")

    def test_project_without_an_index_is_scanned_and_gets_none(self):
        self.assertIn("own.js:1", printed(lsp.symbols, "shared_name", self.repo, None))
        self.assertFalse(os.path.exists(os.path.join(self.repo, ".code-index")))

    def test_subfolder_sees_only_its_own_files(self):
        os.makedirs(os.path.join(self.repo, "a"))
        Path(self.repo, "a", "x.js").write_text("function shared_name() {}\n", encoding="utf-8")
        ask_index.refresh(self.repo)
        self.assertEqual(printed(lsp.symbols, "shared_name", os.path.join(self.repo, "a"), None), "x.js:1  function shared_name\n")

    def test_lang_filter_and_underscore_are_literal(self):
        Path(self.repo, "p.py").write_text("def sharedXname(): pass\n", encoding="utf-8")
        ask_index.refresh(self.repo)
        self.assertEqual(printed(lsp.symbols, "shared_name", self.repo, None), "own.js:1  function shared_name\n")
        self.assertEqual(printed(lsp.symbols, "shared", self.repo, "py"), "p.py:1  function sharedXname\n")


HANGING_CTAGS = """#!/bin/sh
while [ "$1" != -f ]; do shift; done
echo partial > "$2"
echo $$ > "$CTAGS_PID"
exec sleep 60
"""


class NoFileLeftBehind(Sandbox):
    def test_killed_search_leaves_no_file(self):
        scratch, bin_dir, pid_file = (os.path.join(self.tmp, n) for n in ("scratch", "bin", "pid"))
        os.makedirs(scratch)
        os.makedirs(bin_dir)
        Path(bin_dir, "ctags").write_text(HANGING_CTAGS, encoding="utf-8")
        os.chmod(os.path.join(bin_dir, "ctags"), 0o755)
        env = {**os.environ, "PATH": bin_dir + os.pathsep + os.environ["PATH"], "TMPDIR": scratch, ENV_SCRATCH_DIR: scratch, "CTAGS_PID": pid_file}
        p = subprocess.Popen([sys.executable, "-I", os.path.join(TOOLS, "search", "lsp.py"), "symbols", "x"], cwd=self.repo, env=env, start_new_session=True)
        try:
            deadline = time.time() + 30
            while not (os.path.exists(pid_file) and Path(pid_file).read_text(encoding="utf-8").strip()) and time.time() < deadline:
                time.sleep(0.02)
            self.assertTrue(os.path.exists(pid_file), "ctags did not start")
        finally:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait(timeout=30)
        self.assertEqual(os.listdir(scratch), [])

    def test_the_file_lives_in_the_scratch_folder_when_one_is_set(self):
        with mock.patch.dict(os.environ, {ENV_SCRATCH_DIR: self.tmp}), mock.patch.object(ctags.tempfile, "TemporaryFile", wraps=tempfile.TemporaryFile) as made:
            self.assertEqual([t["name"] for t in ctags.tags([os.path.join(self.repo, "own.js")], self.repo)], ["shared_name"])
        self.assertEqual(made.call_args.kwargs["dir"], self.tmp)


class EmbeddingKeepsTheIndexReadable(Sandbox):
    def test_another_reader_works_between_batches(self):
        seen: list[int] = []

        class Model:
            def embed(self, texts, **_kw):
                con = ask_index.connect(repo)
                seen.append(con.execute("select count(*) from vecs").fetchone()[0])
                con.close()
                return [b"\0\0\0\0"] * len(texts)

        repo = self.repo
        for n in range(3):
            Path(repo, f"f{n}.js").write_text(f"function f{n}() {{}}\n", encoding="utf-8")
        numpy = mock.Mock(asarray=lambda v, **_kw: mock.Mock(tobytes=lambda: v))
        with (
            mock.patch.dict(sys.modules, {"numpy": numpy}),
            mock.patch.dict(ask_index._emb, {"m": Model()}),
            mock.patch.dict(os.environ, {"CODE_INDEX_CACHE": os.path.join(self.tmp, "vectors.db")}),
            mock.patch.object(ask_index, "EMBED_BATCH", 1),
        ):
            ask_index.refresh(repo)
            with contextlib.closing(ask_index.connect(repo)) as con:
                ask_index.embed_pending(con, repo)
        self.assertEqual(seen, [0, 1, 2, 3])


if __name__ == "__main__":
    unittest.main()
