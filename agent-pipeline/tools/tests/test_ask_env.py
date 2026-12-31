"""ask_env: the host install of the embedding library and model, with the commands replaced by a recorder."""

import contextlib
import io
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration import ASK_EMBED_MODEL, ASK_EMBED_PACKAGES
from search import ask_env

DOCKERFILE = Path(__file__).resolve().parents[3] / "Dockerfile"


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
        self.assertIn(ASK_EMBED_MODEL, self.calls[2])
        self.assertEqual(self.main()[0], 0)
        self.assertEqual(len(self.calls), 3)

    def test_failed_download_says_so_and_the_next_run_tries_again(self):
        self.failing = ASK_EMBED_MODEL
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

    def test_image_and_host_use_the_same_version_and_model(self):
        text = DOCKERFILE.read_text(encoding="utf-8")
        versions = re.findall(r"^ARG FASTEMBED_VERSION=(\S+)$", text, re.MULTILINE)
        self.assertEqual([f"fastembed=={v}" for v in versions], [p for p in ASK_EMBED_PACKAGES if p.startswith("fastembed")])
        self.assertIn(f"TextEmbedding('{ASK_EMBED_MODEL}'", text)
        self.assertRegex(text, r"ENV ASK_CODE_PY=\S+/python FASTEMBED_CACHE_PATH=\S+")


if __name__ == "__main__":
    unittest.main()
