"""ask_env: the host install of the embedding library and model, with the commands replaced by a recorder."""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import ASK_EMBED_PACKAGES, ASK_MODEL_REPO, ASK_MODEL_REVISION
from search import ask_env


class AskEnv(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = os.path.join(tmp.name, "code-search")
        self.python = os.path.join(self.home, "venv", "bin", "python")
        self.calls: list[list[str]] = []
        self.failing = ""  # the step whose command holds this text fails
        env = {k: v for k, v in os.environ.items() if k != "ASK_CODE_PY"}
        for p in (
            mock.patch.multiple(ask_env, ASK_HOME=self.home, ASK_VENV_PY=self.python, ASK_MODEL_DIR=os.path.join(self.home, "models")),
            mock.patch.dict(os.environ, env, clear=True),
        ):
            p.start()
            self.addCleanup(p.stop)

    def run_step(self, cmd):
        self.calls.append(cmd)
        if self.failing and self.failing in cmd:
            return "no route to host"
        if "venv" in cmd:
            os.makedirs(os.path.dirname(self.python), exist_ok=True)
            Path(self.python).touch()
        return ""

    def main(self, uv="uv"):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = ask_env.main(uv, self.run_step)
        return rc, out.getvalue() + err.getvalue()

    def test_installs_the_pinned_packages_and_the_model_once(self):
        self.assertEqual(self.main()[0], 0)
        self.assertEqual(self.calls[1][-len(ASK_EMBED_PACKAGES) :], list(ASK_EMBED_PACKAGES))
        self.assertEqual(self.calls[2][-3:-1], [ASK_MODEL_REPO, ASK_MODEL_REVISION])
        self.assertEqual(self.main()[0], 0)
        self.assertEqual(len(self.calls), 3)

    def test_failed_download_says_so_and_the_next_run_tries_again(self):
        self.failing = ASK_MODEL_REPO
        rc, text = self.main()
        self.assertEqual(rc, 1)
        self.assertIn("could not download the model (needs the network): no route to host", text)
        self.failing = ""
        self.assertEqual(self.main()[0], 0)

    def test_missing_uv_is_named(self):
        rc, text = self.main(uv=None)
        self.assertEqual((rc, self.calls), (1, []))
        self.assertIn("uv is not on PATH", text)

    def test_nothing_happens_where_the_image_provides_the_library(self):
        with mock.patch.dict(os.environ, {"ASK_CODE_PY": "/x/python"}):
            self.assertEqual(self.main(), (0, ""))
        self.assertEqual(self.calls, [])

    def test_all_steps_share_one_time_limit(self):
        run = ask_env.runner(0.2)
        self.assertEqual(run([sys.executable, "-c", "import time; time.sleep(30)"]), "not finished after 0.2 s")
        self.assertEqual(run([sys.executable, "-c", "raise SystemExit('no route')"]), "no route")


if __name__ == "__main__":
    unittest.main()
