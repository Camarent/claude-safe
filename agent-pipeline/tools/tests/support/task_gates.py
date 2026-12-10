"""Shared helpers for the task-gate and step-sequence tests: event builders and a one-stage sequence base."""

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from pipeline import steps

TASK: dict[str, Any] = {"id": "task-1", "owner_sonnet": False, "review_sonnet": False}
GATE_WHY = "task gates: full gate set in the job worktree; FAIL goes back to the dev"


def ev(kind, **kw):
    return {"ev": kind, "task": "task-1", **kw}


def dev(i, model="haiku", free=False):
    return ev("dispatch", id=i, agent="dev", role="dev", model=model, why=None, free=free)


def done(i):
    return ev("report", id=i, role="dev", verdict="DONE", file="d.md")


def gate(i):
    return ev("dispatch", id=i, agent="script", role="script", model=None, why=GATE_WHY)


def gate_rep(i, verdict, file="g.md"):
    return ev("report", id=i, role="script", verdict=verdict, file=file)


class _SeqBase(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"})
        env.start()
        self.addCleanup(env.stop)
        self.d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.d, True)
        self.a = SimpleNamespace(stage="s", dir=self.d)
        self.cfg()

    def cfg(self, **kw):
        base = {"worktrees": True, "gate": False, "testrun": False, "qualityrun": False, "prereview": True, "gates": [{"name": "lint", "cmd": "true"}]}
        Path(self.d, "pipeline.json").write_text(json.dumps({**base, **kw}), encoding="utf-8")

    def nxt(self, mine, task=TASK):
        self.a.orch_events = mine
        return steps.next_step(self.a, task, mine, "a9")

    def who(self, r):
        return (r["action"], r.get("role"), r.get("model"))
