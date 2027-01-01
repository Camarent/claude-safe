"""The Chrome argv of ux_shots.js, and the browser it starts."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # -I drops the script dir

import ux_run
from pipeline.configuration import BROWSER_BINARIES

SHOTS_JS = os.path.join(ux_run.HERE, "ux_shots.js")


def node_json(expr):
    """-> the JSON value of EXPR evaluated in node with `m` = the ux_shots.js exports."""
    script = f"const m = require(process.argv[1]); console.log(JSON.stringify({expr}));"
    r = subprocess.run(["node", "-e", script, SHOTS_JS], capture_output=True, text=True, check=True, timeout=60)
    return json.loads(r.stdout)


class ChromeArgsTest(unittest.TestCase):
    def test_chrome_runs_headless_on_an_empty_page(self):
        args = node_json("m.chromeArgs(9222, '/tmp/uxs')")
        self.assertIn("--headless=new", args)
        self.assertEqual(args[-1], "about:blank")


class FindChromeTest(unittest.TestCase):
    def test_it_looks_for_the_browsers_the_pipeline_looks_for(self):
        self.assertEqual(tuple(node_json("m.CHROME_NAMES")), BROWSER_BINARIES)

    def test_a_browser_is_an_executable_file_in_one_of_the_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Path(tmp, "a"), Path(tmp, "b")
            for folder in (first / "google-chrome", second):  # a folder of that name is no browser
                folder.mkdir(parents=True)
            (first / "chromium").write_text("", encoding="utf-8")  # not executable
            find = f"m.findChrome({json.dumps([str(first), str(second)])})"
            wrapper = BROWSER_BINARIES[0] if os.path.exists(BROWSER_BINARIES[0]) else ""  # of a host that is set up for a non-root browser
            self.assertEqual(node_json(find), wrapper)
            (second / "chromium").write_text("", encoding="utf-8")
            (second / "chromium").chmod(0o755)
            self.assertEqual(node_json(find), wrapper or str(second / "chromium"))


if __name__ == "__main__":
    unittest.main()
