import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pipeline import changed_select


class UntrackedDirTest(unittest.TestCase):
    def test_import_in_new_untracked_dir_is_seen(self):
        # without -uall git lists the new dir as "?? pkg/" and the file inside is never opened
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "init", "-q", d], check=True)
            os.makedirs(os.path.join(d, "pkg"))
            with open(os.path.join(d, "pkg", "m.py"), "w", encoding="utf-8") as f:
                f.write("import foo_missing\n")
            self.assertTrue(changed_select._imported_by_changes(d, "foo_missing"))


class RunnerWordsTest(unittest.TestCase):
    def test_a_redirect_or_a_pipe_tail_is_no_argument_of_the_changed_test_run(self):
        want = [(["pytest"], True, "python", ["-q", "-m", "browser"])]
        for tail in (
            "",
            " > out/x.log",
            " >out/x.log 2>&1",
            " 2>> e.log",
            " &> all.log",
            " | tail -5",
            " |& grep -v x/y",
            " > out/x.log | tail -5",
            "|tail -5",
            "; echo x",
            ";echo x",
            ">out/x.log|tail -5",
        ):
            with self.subTest(tail=tail):
                self.assertEqual(changed_select.runner_prefixes(["pytest tests/test_a.py -q -m browser" + tail], "/nowhere"), want)
        self.assertEqual(changed_select.runner_prefixes(["pytest tests/test_a.py > out/x.log -q"], "/nowhere")[0][3], ["-q"])


if __name__ == "__main__":
    unittest.main()
