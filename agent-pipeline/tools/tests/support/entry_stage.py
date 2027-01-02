"""A stage made from two backlog entries, run by the phase harness up to its audits, and the report text of a stub examiner."""

import contextlib
import hashlib
import io
import json
import shlex
from pathlib import Path
from unittest import mock

from pipeline import exam_again, exam_blocks, exam_rerun, util
from pipeline.configuration.exam_batches import EXAM_LOOKS_KEY, EXAM_PACK_STEP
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


RAN = [{"does": "cut after row 2: 3 rows in, 3 out", "ran": "python3 store.py --cut 2", "covers": ["store.py save"]}]  # the scenarios of a clean report


def report(status, *findings, word="CLEAN", earlier=(), **extra):
    exam = {"status": status, "findings": list(findings), "unchecked": [], "scenarios": RAN, **extra}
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
        """Runs the stage until the looks at its entries wait for their reports, beside the other audits. -> {step id: dispatch} of all of them."""
        self.base()
        held: dict[str, dict] = {}
        while not any(k.startswith("audit-exam-") for k in held):
            r = self.go("next")
            self.assertEqual(r["action"], "dispatch", r)
            for d in r["dispatches"]:
                step = self.step_of(d)
                if step.startswith("audit-") and not step.startswith("audit-context"):
                    held[step] = d
                    util.write_live_dispatch_ids(f"{self.d}/.work/s", [x["id"] for x in held.values()])  # they run: the next steps do not wait for them
                elif self.looks(d):
                    self.examine(d, {})
                else:
                    self.answer(d, f"VERDICT: {'PASS' if d['agent'] == 'tester' else 'DONE'}")
        util.clear_live_dispatch_ids(f"{self.d}/.work/s")
        return held

    def event_of(self, d):
        """-> the dispatch event of D in the stage log."""
        log = Path(self.d, ".work/s/orch.jsonl").read_text(encoding="utf-8").splitlines()
        return next(e for e in map(json.loads, log) if e["ev"] == "dispatch" and e["id"] == d["id"])

    def step_of(self, d):
        return self.event_of(d)["task"]

    def asked(self, d):
        """-> the findings the stage log says dispatch D must answer."""
        return self.event_of(d).get("findings_asked") or []

    def looks(self, d):
        """-> {look step id: the findings it must answer} of the examiner session D; {} for another dispatch."""
        return self.event_of(d).get(EXAM_LOOKS_KEY) or {}

    def examine(self, d, answers, reached=None):
        """The examiner session D writes a block for each of its looks (only those in REACHED when given): the next of ANSWERS for it, else met."""
        for look, asked in self.looks(d).items():
            if reached is None or look in reached:
                queue = answers.get(look)
                text = queue.pop(0) if queue else report("met", earlier=fixed(asked))
                Path(exam_blocks.block_path(f"{self.d}/.work/s", d["id"], look)).write_text(text, encoding="utf-8")
        return self.answer(d, "VERDICT: DONE")

    def take(self, d):
        """The script step D takes the block of its look, by its real command."""
        with contextlib.redirect_stdout(io.StringIO()) as out:
            exam_blocks.main(shlex.split(d["prompt"])[3:])
        return self.answer(d, out.getvalue())

    def next_looks(self, answers=None):
        """Runs the packs and sessions of the next looks. -> the batch that holds the steps of those looks."""
        while True:
            ds = self.batch()
            own = [d for d in ds if self.step_of(d) == EXAM_PACK_STEP or self.looks(d)]
            if not own:
                return ds
            for d in own:
                self.examine(d, answers or {}) if self.looks(d) else self.answer(d, "VERDICT: DONE")

    def finish_audits(self, steps, l7):
        got = self.answer(steps["audit-exam-L7"], l7)
        self.answer(steps["audit-exam-L8"], report("met"))
        for step, d in steps.items():
            if not step.startswith("audit-exam-"):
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
        if self.step_of(d).startswith("audit-exam-"):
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
                if self.looks(d):
                    self.examine(d, answers or {})
                elif "exam_blocks.py" in d["prompt"]:
                    self.take(d)
                else:
                    queue = (answers or {}).get(step)
                    self.answer(d, queue.pop(0) if queue else self.plain_answer(d))
        raise AssertionError(f"no end: {order}")


LOOK = "audit-exam-L7"
PROVED = {**FAULT, "script_sha256": sha_of(THERE)}  # as `cs-report write` leaves it in the report


class LookDrive(FixRoundDrive):
    """A stage whose L7 gets a proved finding; the script steps of the later looks run their real command."""

    def setUp(self):
        super().setUp()
        self.stage = Path(self.d, ".work/s")
        self.ran: dict[str, dict] = {}
        scripts = self.stage / "exam" / "L7"
        scripts.mkdir(parents=True)
        (scripts / "E1.sh").write_text(THERE, encoding="utf-8")
        off = mock.patch.object(exam_again, "_off_branch", return_value="")  # the stage is no repo
        off.start()
        self.addCleanup(off.stop)

    def answer(self, d, text):
        judged = [look for look in self.looks(d) or [self.step_of(d)] if "exam_blocks.py" not in d["prompt"]]
        self.ran |= dict.fromkeys(judged, d)
        if "exam_rerun.py" in d["prompt"] and d["agent"] == "script":
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                exam_rerun.main(shlex.split(d["prompt"])[3:])
            text = out.getvalue()
        return super().answer(d, text)

    def look(self, finding=None, answers=None):
        return self.drive({LOOK: [report("partly met", finding or PROVED, word="FIXES")], **(answers or {})})

    def event(self, step):
        """-> the newest report event of STEP."""
        log = (self.stage / "orch.jsonl").read_text(encoding="utf-8").splitlines()
        return next(e for e in map(json.loads, reversed(log)) if e["ev"] == "report" and e["task"] == step)
