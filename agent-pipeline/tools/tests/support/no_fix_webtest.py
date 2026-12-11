"""Shared base for the dev `NO FIX:` and `Type: webtest` tests: a stage dir with a pipeline.json and a task file."""

import json
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from pipeline import steps
from tests.support.tmpdirs import tracked_mkdtemp

TASK = {"id": "task-1", "owner_sonnet": False, "review_sonnet": False}


class _Base(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.d = tracked_mkdtemp()
        Path(self.d, ".work", "s").mkdir(parents=True)
        self.a = SimpleNamespace(stage="s", dir=self.d)
        self.cfg()

    def cfg(self, **kw):
        base = {"worktrees": True, "gate": False, "testrun": True, "qualityrun": False, "prereview": False, "gates": []}
        Path(self.d, "pipeline.json").write_text(json.dumps({**base, **kw}), encoding="utf-8")

    def task_file(self, text):
        Path(self.d, ".work", "s", "task-1.md").write_text(text, encoding="utf-8")

    def report(self, name, text):
        f = Path(self.d, name)
        f.write_text(text, encoding="utf-8")
        return str(f)

    def nxt(self, mine):
        self.a.orch_events = mine
        return steps.next_step(self.a, TASK, mine, "a9")
