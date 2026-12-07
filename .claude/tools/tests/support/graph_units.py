"""Shared fixtures of the graph merge tests: the TASKS table, flag strings, dispatch-event helpers and the Base test case."""

import json
import os
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from pipeline import pr_mode
from tests.support.tmpdirs import tracked_mkdtemp

TASKS = """| task | what | owner | price | review |
|---|---|---|---|---|
| task-1 | a | dev | 1 | wave W1, haiku |
| task-2 | b | dev | 1 | wave W2, haiku |

## Graph
wave 1: task-1
wave 2: task-2
flags: {flags}
PRE-APPROVED: master merge
"""
NOFLAGS = "no-test no-audit no-retro no-push no-clean"


def ev(kind, task, **kw):
    return {"ev": kind, "task": task, **kw}


def done(task, i, role="dev", verdict="DONE", file="f.md"):
    return [ev("dispatch", task, id=i, agent=role, role=role, model="haiku"), ev("report", task, id=i, role=role, verdict=verdict, file=file)]


def passed(task, i):
    return done(task, i) + done(task, i + "r", "reviewer", "PASS")


class Base(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"PIPELINE_NO_LEADS": "1"})  # no lead dispatch in these tests; restored at cleanup
        env.start()
        self.addCleanup(env.stop)
        self.d = tracked_mkdtemp()
        self.w = Path(self.d, ".work", "s")
        self.w.mkdir(parents=True)
        self.a = SimpleNamespace(stage="s", dir=self.d)
        for name, val in (
            ("has_origin", True),
            ("pr_active", False),
            ("gh_down", False),
            ("direct_flow", True),
            ("sweep_active", False),
        ):  # legacy flow: an origin, no PR; tests never call gh
            pa = mock.patch.object(pr_mode, name, return_value=val)
            pa.start()
            self.addCleanup(pa.stop)
        self.evs = []
        self.cfg()

    def cfg(self, **kw):
        Path(self.d, "pipeline.json").write_text(
            json.dumps({"gate": False, "testrun": False, "qualityrun": False, "worktrees": True, **kw}),
            encoding="utf-8",
        )

    def tasks(self, flags=NOFLAGS):
        (self.w / "TASKS.md").write_text(TASKS.format(flags=flags), encoding="utf-8")

    def log(self, *events):
        self.evs.extend(events)
        (self.w / "orch.jsonl").write_text("".join(json.dumps(e) + "\n" for e in self.evs), encoding="utf-8")

    def patch(self, *a, **kw):
        p = mock.patch.object(*a, **kw)
        m = p.start()
        self.addCleanup(p.stop)
        return m
