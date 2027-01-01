"""The Chrome argv of ux_shots.js."""

import json
import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # -I drops the script dir

import ux_run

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


if __name__ == "__main__":
    unittest.main()
