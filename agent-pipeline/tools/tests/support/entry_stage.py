"""A stage made from two backlog entries, run by the phase harness up to its audits, and the report text of a stub examiner."""

import hashlib
import json
from pathlib import Path

from tests.orch_harness import PhaseHarness

L7 = "- L7 2026-12-30 [bug] a cut run loses its rows | done: a cut run keeps every row | src: docs/a.md | from: demo"
L8 = "- L8 2026-12-30 [bug] the total is wrong | done: the total counts each row | from: demo"
FAULT = {"id": "E1", "severity": "high", "how": "ran", "scope": "entry", "new": True, "kind": "code", "text": "store.py save: 3 rows in, 1 row out"}


# a proof script for FAULT: the file `broken` in the repo is the fault
THERE = "#!/bin/sh\ntest -f broken && { echo 'FAULT: 3 rows in, 1 out'; exit 1; }\necho 'GONE: 3 rows out'\n"
ANSWERS_FAULT = "Answers: audit-exam-L7/E1\n"  # the header of a fix task for FAULT


def sha_of(text):
    """-> the hash `cs-report write` notes for a script with TEXT and no helper folder."""
    return hashlib.sha256(text.encode()).hexdigest()


def fixed(rows, answer="fixed"):
    """-> the answers of a re-audit to the findings ROWS it was asked about."""
    return [{"id": row["id"], "answer": answer, "reason": "seen in the code"} for row in rows]


def audit_report(word, *findings, **keys):
    """-> an auditor's report whose status block lists FINDINGS, each (id, severity, text); an empty id leaves the field out."""
    rows = [{**({"id": i} if i else {}), "severity": severity, "file": "a.py", "line": 3, "text": text} for i, severity, text in findings]
    block = json.dumps({"verdict": word, "findings": rows, **keys})
    return f"# arch-auditor, b (abcdef1)\nVERDICT: {word}\nsummary\n\n```json status\n{block}\n```\n"


def report(status, *findings, word="CLEAN", earlier=(), **extra):
    exam = {"status": status, "findings": list(findings), "unchecked": [], **extra}
    block = json.dumps({"verdict": word, "examination": exam, "earlier": list(earlier)})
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
        path = Path(self.d, "pipeline.local.json")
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

    def asked(self, d):
        """-> the findings the stage log says dispatch D must answer."""
        log = Path(self.d, ".work/s/orch.jsonl").read_text(encoding="utf-8").splitlines()
        return next(e.get("findings_asked") or [] for e in map(json.loads, log) if e["ev"] == "dispatch" and e["id"] == d["id"])

    def finish_audits(self, steps, l7):
        got = self.answer(steps["audit-exam-L7"], l7)
        self.answer(steps["audit-exam-L8"], report("met"))
        for d in steps.values():
            if d["agent"] != "examiner":
                self.answer(d, "VERDICT: CLEAN")
        return got


class FixRoundDrive(EntryStage):
    """An entry stage driven to its end, where each run of a fix-plan step writes the next task of PLANS for it."""

    def setUp(self):
        super().setUp()
        self.plans = {}

    def add_task(self, tid, title, head):
        tasks = Path(self.d, ".work/s/TASKS.md")
        text = tasks.read_text(encoding="utf-8")
        if f"- {tid} " not in text:
            tasks.write_text(text.replace("\n\nGraph:", f"\n- {tid} {title} - review: task\n\nGraph:"), encoding="utf-8")
        Path(self.d, f".work/s/{tid}.md").write_text(f"# {tid}: {title}\n{head}\nTest: x\nDone: y\n", encoding="utf-8")

    def plain_answer(self, d):
        agent = d["agent"]
        if agent == "examiner":
            return report("met", earlier=fixed(self.asked(d)))
        if "audit" in agent and self.asked(d):
            return audit_report("CLEAN", earlier=fixed(self.asked(d)))
        return f"VERDICT: {'PASS' if agent in ('tester', 'reviewer') else 'CLEAN' if 'audit' in agent else 'DONE'}"

    def drive(self, answers=None):
        """Run the stage on; PLANS holds the task each run of a fix-plan step writes. -> the steps in order, then the last decision."""
        order: list[str] = []
        for _ in range(60):
            r = self.go("next")
            if r["action"] != "dispatch":
                return [*order, r["action"]], r.get("message", "")
            for d in r["dispatches"]:
                step = self.step_of(d)
                order.append(step)
                if self.plans.get(step):
                    tasks = self.plans[step].pop(0)
                    for task in tasks if isinstance(tasks, list) else [tasks]:
                        self.add_task(*task)
                queue = (answers or {}).get(step)
                self.answer(d, queue.pop(0) if queue else self.plain_answer(d))
        raise AssertionError(f"no end: {order}")
