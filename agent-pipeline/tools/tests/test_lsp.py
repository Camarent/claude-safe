import contextlib
import io
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from search import lsp, lsp_client
from tests.support.lsp_settle import short_settle
from tests.support.tmpdirs import tracked_mkdtemp

LSP = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "search", "lsp.py")
FAKE = str(Path(__file__).parent / "support" / "fake_lsp.py")


def diag(name, text):
    d = tracked_mkdtemp()
    Path(os.path.join(d, name)).write_text(text, encoding="utf-8")
    r = subprocess.run([sys.executable, LSP, "diag", name], cwd=d, capture_output=True, text=True, timeout=90, check=False)
    return r.returncode, r.stdout


def diag_fake(lang, target, files):
    """Run the diag op in-process on TARGET, served by the fake LSP (ERR marks an error line). Tests the diagnostic plumbing, not the real tool."""
    d = tracked_mkdtemp()
    for rel, body in files.items():
        p = Path(d, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")
    buf = io.StringIO()
    server = ([sys.executable, "-I", FAKE], lsp_client.SERVERS[lang][1])
    with mock.patch.dict(lsp_client.SERVERS, {lang: server}), mock.patch.dict(os.environ, {"FAKE_DIAG": "1"}), contextlib.redirect_stdout(buf):
        rc = lsp.main(["diag", os.path.join(d, target)])
    return rc, buf.getvalue()


class DiagTest(unittest.TestCase):
    def test_error_found(self):
        _rc, out = diag("bad.py", "def f(:\n    pass\n")
        self.assertIn("error", out)
        self.assertNotIn("(no diagnostics)", out)

    def test_clean_file(self):
        rc, out = diag_fake("py", "ok.py", {"ok.py": "print(1)\n"})
        self.assertEqual(rc, 0)
        self.assertIn("(no diagnostics)", out)

    def test_js_undefined_name_found(self):
        rc, out = diag_fake("js", "u.js", {"u.js": "function f(){ return ERR undefinedVar + 1; }\n"})
        self.assertEqual(rc, 0)
        self.assertIn("undefinedVar", out)
        self.assertNotIn("(no diagnostics)", out)

    def test_js_syntax_error_found(self):
        rc, out = diag_fake("js", "s.js", {"s.js": "function f( { ERR\n"})
        self.assertEqual(rc, 0)
        self.assertIn("error", out)

    def test_ts_type_error_found_and_clean_file(self):
        rc, out = diag_fake("ts", "t.ts", {"t.ts": "export const x: number = ERR 'a';\n"})
        self.assertEqual(rc, 0)
        self.assertIn("error", out)
        rc, out = diag_fake("ts", "ok.ts", {"ok.ts": "export const y: number = 1;\n"})
        self.assertEqual(rc, 0)
        self.assertIn("(no diagnostics)", out)

    def test_esm_js_undefined_name_found(self):
        rc, out = diag_fake("js", "src/undef.js", {"src/undef.js": "export function g(){ return ERR missingVar + 1 }\n"})
        self.assertEqual(rc, 0)
        self.assertIn("missingVar", out)

    def test_rust_error_found(self):
        files = {"Cargo.toml": '[package]\nname="t"\nversion="0.1.0"\nedition="2021"\n', "src/main.rs": 'fn main(){ let x: i32 = ERR "a"; }\n'}
        with short_settle():
            rc, out = diag_fake("rs", "src/main.rs", files)
        self.assertEqual(rc, 0)
        self.assertIn("error", out)
        self.assertNotIn("(no diagnostics)", out)

    def test_go_error_found(self):
        rc, out = diag_fake("go", "main.go", {"go.mod": "module example.com/t\n", "main.go": 'package main\n\nfunc main() { var x int = ERR "a" }\n'})
        self.assertEqual(rc, 0)
        self.assertIn("error", out)
        self.assertNotIn("(no diagnostics)", out)

    def test_unknown_type_is_not_checked(self):
        rc, out = diag("x.zzz", "hi\n")
        self.assertEqual(rc, 3)
        self.assertIn("NOT CHECKED", out)

    def test_no_server_falls_back_to_syntax_check(self):
        d = tracked_mkdtemp()
        f = os.path.join(d, "bad.py")
        Path(f).write_text("def f(:\n", encoding="utf-8")
        saved = lsp_client.SERVERS["py"]
        lsp_client.SERVERS["py"] = (["no-such-server-binary"], "python")
        try:
            import contextlib
            import io

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = lsp.main(["diag", f])
        finally:
            lsp_client.SERVERS["py"] = saved
        self.assertEqual(rc, 1)
        self.assertIn("syntax error", buf.getvalue())
        self.assertIn("NOT CHECKED", buf.getvalue())

    def test_no_server_valid_file_is_not_checked(self):
        d = tracked_mkdtemp()
        f = os.path.join(d, "ok.py")
        Path(f).write_text("x = 1\n", encoding="utf-8")
        saved = lsp_client.SERVERS["py"]
        lsp_client.SERVERS["py"] = (["no-such-server-binary"], "python")
        try:
            import contextlib
            import io

            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = lsp.main(["diag", f])
        finally:
            lsp_client.SERVERS["py"] = saved
        self.assertEqual(rc, 3)
        self.assertIn("NOT CHECKED", buf.getvalue())


class PollTests(unittest.TestCase):
    def test_returns_early_when_enough(self):
        n = []
        r = lsp_client.poll(lambda: n.append(1) or ([1] if len(n) >= 3 else []), bool, 5, interval=0.01)  # 10 ms between polls, not the 0.25 s default
        self.assertEqual((r, len(n)), ([1], 3))

    def test_gives_up_at_deadline(self):
        t = time.time()
        self.assertEqual(lsp_client.poll(lambda: [], bool, 0.1, interval=0.01), [])  # 0.1 s budget
        self.assertLess(time.time() - t, 1.0)


def _write_tree(root, files):
    for rel, body in files.items():
        p = Path(root, rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(body, encoding="utf-8")


def _run_symbols(root, q):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        lsp.symbols(q, root, "py")
    return buf.getvalue()


def _run_textrefs(root, word):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        lsp.textrefs(word, root, "js", set())
    return buf.getvalue()


class NavSkipTests(unittest.TestCase):
    """symbols and textrefs do not search .work or .wt folders below the root; the folder is judged by its path relative to the root."""

    def test_symbols_skip_work_and_wt_below_root(self):
        root = tracked_mkdtemp()
        _write_tree(
            root,
            {
                "src/a.py": "def navskip_sym():\n    pass\n",
                ".work/w.py": "def navskip_sym():\n    pass\n",
                ".wt/job/t.py": "def navskip_sym():\n    pass\n",
            },
        )
        out = _run_symbols(root, "navskip_sym")
        self.assertIn("src/a.py", out)
        self.assertNotIn(".work", out)
        self.assertNotIn(".wt", out)

    def test_textrefs_skip_work_and_wt_below_root(self):
        root = tracked_mkdtemp()
        _write_tree(
            root,
            {
                "src/a.js": "navskip_word();\n",
                ".work/w.js": "navskip_word();\n",
                ".wt/job/t.js": "navskip_word();\n",
            },
        )
        out = _run_textrefs(root, "navskip_word")
        self.assertIn("src/a.js", out)
        self.assertNotIn(".work", out)
        self.assertNotIn(".wt", out)

    def test_root_inside_wt_is_searched(self):
        job = Path(tracked_mkdtemp(), ".wt", "stage", "task-1", "claude-safe")
        _write_tree(
            job,
            {
                "src/a.py": "def navskip_own():\n    pass\n",
                "src/b.js": "navskip_own();\n",
                ".wt/other/x.py": "def navskip_own():\n    pass\n",
            },
        )
        sym = _run_symbols(str(job), "navskip_own")
        self.assertIn("src/a.py", sym)
        self.assertNotIn(".wt/other", sym)
        self.assertIn("src/b.js", _run_textrefs(str(job), "navskip_own"))

    def test_scanners_never_read_work_and_wt(self):
        # The output filter hides .work/.wt hits, so only what the scanners are given shows the trees are not scanned.
        root = tracked_mkdtemp()
        _write_tree(root, {"src/a.py": "x = 1\n", ".work/w.py": "x = 1\n", ".wt/job/t.py": "x = 1\n"})
        with mock.patch.object(lsp.ctags, "tags", return_value=iter(())) as tags:
            _run_symbols(root, "navskip_argv")
        self.assertEqual(tags.call_args.args[0], [os.path.join(root, "src/a.py")])
        with mock.patch.object(lsp.subprocess, "run", wraps=subprocess.run) as spy:
            _run_textrefs(root, "navskip_argv")
        rg = spy.call_args.args[0]
        self.assertIn("--glob=!.work", rg)
        self.assertIn("--glob=!.wt", rg)


if __name__ == "__main__":
    unittest.main()
