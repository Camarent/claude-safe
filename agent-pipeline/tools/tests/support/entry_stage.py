"""A stage made from two backlog entries, run by the phase harness up to its audits, and the report text of a stub examiner."""

import json
from pathlib import Path

from tests.orch_harness import PhaseHarness

L7 = "- L7 2026-12-30 [bug] a cut run loses its rows | done: a cut run keeps every row | src: docs/a.md | from: demo"
L8 = "- L8 2026-12-30 [bug] the total is wrong | done: the total counts each row | from: demo"
FAULT = {"severity": "high", "how": "ran", "scope": "entry", "new": True, "kind": "code", "text": "store.py save: 3 rows in, 1 row out"}


def report(status, *findings, word="CLEAN", **extra):
    block = json.dumps({"verdict": word, "examination": {"status": status, "findings": list(findings), "unchecked": [], **extra}})
    return f"# examiner, b (abcdef1)\nVERDICT: {word}\n- cut after row 2: ran\n\n```json status\n{block}\n```\n"


class EntryStage(PhaseHarness):
    def setUp(self):
        super().setUp()
        tasks = "# s\n\n## Tasks\n- task-1 a - review: task\n\nGraph: depends\nflags: no-docs no-index no-retro\n"
        Path(self.d, ".work/s/TASKS.md").write_text(tasks, encoding="utf-8")
        entries = Path(self.d, ".work/s/feedback/entries.md")
        entries.parent.mkdir()
        entries.write_text(f"{L7}\n{L8}\n", encoding="utf-8")

    def flags(self, old, new):
        tasks = Path(self.d, ".work/s/TASKS.md")
        tasks.write_text(tasks.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")

    def setting(self, **values):
        path = Path(self.d, "pipeline.json")
        path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), **values}), encoding="utf-8")

    def to_audits(self):
        """Runs the stage up to the batch that holds its audits. -> {step id: dispatch} of that batch."""
        self.base()
        while True:
            r = self.go("next")
            self.assertEqual(r["action"], "dispatch", r)
            if any(d["agent"] in ("examiner", "arch-auditor") for d in r["dispatches"]):
                return {self.step_of(d): d for d in r["dispatches"]}
            for d in r["dispatches"]:
                self.answer(d, f"VERDICT: {'PASS' if d['agent'] == 'tester' else 'DONE'}")

    def step_of(self, d):
        log = Path(self.d, ".work/s/orch.jsonl").read_text(encoding="utf-8").splitlines()
        return next(e["task"] for e in map(json.loads, log) if e["ev"] == "dispatch" and e["id"] == d["id"])

    def finish_audits(self, steps, l7):
        got = self.answer(steps["audit-exam-L7"], l7)
        self.answer(steps["audit-exam-L8"], report("met"))
        for d in steps.values():
            if d["agent"] != "examiner":
                self.answer(d, "VERDICT: CLEAN")
        return got
