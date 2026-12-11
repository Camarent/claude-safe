"""cs-ux-shots --load-extension: the Chrome argv of ux_shots.js, the named setting and its wiring in ux_run."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # -I drops the script dir

import ux_run
from pipeline.configuration import ux_extension_dir

SHOTS_JS = os.path.join(ux_run.HERE, "ux_shots.js")


def node_json(expr):
    """-> the JSON value of EXPR evaluated in node with `m` = the ux_shots.js exports."""
    script = f"const m = require(process.argv[1]); console.log(JSON.stringify({expr}));"
    r = subprocess.run(["node", "-e", script, SHOTS_JS], capture_output=True, text=True, check=True, timeout=60)
    return json.loads(r.stdout)


class ChromeArgsTest(unittest.TestCase):
    def test_extension_flags_added_when_dir_given(self):
        args = node_json("m.chromeArgs(9222, '/tmp/uxs', '/ext/unpacked')")
        self.assertIn("--disable-extensions-except=/ext/unpacked", args)
        self.assertIn("--load-extension=/ext/unpacked", args)
        self.assertIn("--headless=new", args)  # the headless setup stays with the extension
        self.assertEqual(args[-1], "about:blank")

    def test_no_extension_flags_without_dir(self):
        args = node_json("m.chromeArgs(9222, '/tmp/uxs', '')")
        self.assertFalse([a for a in args if a.startswith("--load-extension") or a.startswith("--disable-extensions-except")])
        self.assertIn("--headless=new", args)
        self.assertEqual(args[-1], "about:blank")

    def test_parse_args_keeps_load_extension(self):
        opts = node_json("m.parseArgs(['--url', 'http://x/', '--out', '/o', '--load-extension', '/ext'])")
        self.assertEqual(opts["load-extension"], "/ext")


class ExtensionSettingTest(unittest.TestCase):
    def test_named_setting_reads_key(self):
        self.assertEqual(ux_extension_dir({"ux_extension_dir": "ext/unpacked"}), "ext/unpacked")
        self.assertEqual(ux_extension_dir({}), "")
        self.assertEqual(ux_extension_dir(None), "")


class ServeAndShootWiringTest(unittest.TestCase):
    def _shoot(self, ext):
        """-> the argv that _serve_and_shoot hands to node (ux_shots.js)."""
        with (
            mock.patch.object(ux_run, "_wait_up", return_value=True),
            mock.patch.object(ux_run.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="", stderr="")) as run,
            redirect_stdout(StringIO()),
        ):
            ux_run._serve_and_shoot({"url": "http://127.0.0.1:1/"}, "/repo", "/repo", "/repo/out", "", ext)
        return run.call_args.args[0]

    def test_load_extension_passed_when_set(self):
        argv = self._shoot("/repo/ext")
        self.assertEqual(argv[argv.index("--load-extension") + 1], "/repo/ext")

    def test_no_load_extension_when_unset(self):
        self.assertNotIn("--load-extension", self._shoot(""))


class MainExtensionTest(unittest.TestCase):
    def test_main_passes_configured_extension_dir(self):
        with tempfile.TemporaryDirectory() as d:
            with (
                mock.patch.object(ux_run, "_ux_block", return_value={"url": "http://127.0.0.1:1/"}),
                mock.patch.object(ux_run, "project", return_value={"ux_extension_dir": "ext"}),
                mock.patch.object(ux_run, "_serve_and_shoot", return_value=0) as serve,
                redirect_stdout(StringIO()),
            ):
                self.assertEqual(ux_run.main(["--stage", "s", "--dir", d]), 0)
            self.assertEqual(serve.call_args.args[-1], os.path.abspath(os.path.join(d, "ext")))


if __name__ == "__main__":
    unittest.main()
