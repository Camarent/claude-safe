"""What a dev and a reviewer start with: the task and guideline text, the code map and the handoff notes, through the real brief builder, the driver's own
dispatch log and `cs-report write`."""

import contextlib
import io
import json
import os
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import cs_report
from pipeline import briefs, cli_orch, steps_dispatch, vibe_prompt
from pipeline.configuration import BASE_GUIDELINE, DEV, ENV_AGENT_KIND, ENV_NO_LEADS, ENV_REPORT_FILE, ENV_REPORT_STEP, GUIDELINES_DIR, report_input_path
from pipeline.configuration.handoff import (
    CODE_MAP_CHARS,
    HANDOFF_ASKED_KEY,
    HANDOFF_DEPENDS_HEAD,
    HANDOFF_LINE_CHARS,
    HANDOFF_MAX_LINES,
    HANDOFF_REVIEW_HEAD,
    TASK_TEXT_END,
    TASK_TEXT_MARK,
)
from pipeline.util import read_jsonl
from search import leadparts
from tests.support.tmpdirs import tracked_mkdtemp

TASK = "# {id}: {title}\nPredicted paths: src/{title}.py, docs/{title}.md\nTest: runner {title}\nDone: the {title} works, MARK-{title}\n"
ROWS = (("task-1", "alpha", ""), ("task-2", "beta", ""), ("task-3", "gamma", " - depends: task-1,task-2"), ("task-4", "delta", " - depends: task-3"))


class _Stage(unittest.TestCase):
    def setUp(self):
        self.root = Path(tracked_mkdtemp()).resolve()
        self.stage = self.root / ".work" / "s"
        (self.stage / "reports").mkdir(parents=True)
        (self.root / "pipeline.json").write_text('{"worktrees": false, "testrun": false, "qualityrun": false}', encoding="utf-8")
        bullets = "".join(f"- {tid} {title} - review: task{dep}\n" for tid, title, dep in ROWS)
        (self.stage / "TASKS.md").write_text(f"# s\nGraph: depends\n\n## Tasks\n{bullets}\n## Graph\n", encoding="utf-8")
        for tid, title, _ in ROWS:
            (self.stage / f"{tid}.md").write_text(TASK.format(id=tid, title=title), encoding="utf-8")
        self.log = self.stage / "orch.jsonl"
        self.log.touch()
        self.count = 0

    def dispatch(self, tid, role=DEV, rework=None):
        """-> the dispatch of ROLE for task TID, logged as the driver logs it."""
        self.count += 1
        a = types.SimpleNamespace(dir=str(self.root), stage="s", orch_events=read_jsonl(str(self.log)))
        d = steps_dispatch.dispatch_task(a, {"id": tid}, f"a{self.count}", role, rework=rework)
        cli_orch._record_dispatch(a, str(self.log), a.orch_events, d)
        return d

    def write(self, d, verdict="DONE", **fields):
        """-> (exit code, error text) of `cs-report write` in the session of dispatch D; a written report is logged."""
        report = self.stage / "reports" / f"report-{d['id']}.md"
        Path(report_input_path(str(report))).write_text(json.dumps({"verdict": verdict, **fields}) + "\nESCALATE: tried it\n", encoding="utf-8")
        env = {ENV_AGENT_KIND: d["role"], ENV_REPORT_FILE: str(report), ENV_REPORT_STEP: d["task"]}
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = cs_report.main(["write"], env, self.root)
        if code == 0:
            self.add_event({"ev": "report", "id": d["id"], "task": d["task"], "role": d["role"], "verdict": verdict, "file": str(report)})
        return code, err.getvalue()

    def add_event(self, event):
        with self.log.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event) + "\n")

    def done(self, tid, *lines):
        self.assertEqual(self.write(self.dispatch(tid), handoff=list(lines) or "none"), (0, ""))


class HandoffReport(_Stage):
    def test_a_done_without_the_note_is_refused_and_none_is_an_answer(self):
        d = self.dispatch("task-1")
        code, err = self.write(d)
        self.assertEqual(code, 1)
        self.assertIn("`handoff` is missing", err)
        self.assertEqual(self.write(d, handoff="none"), (0, ""))

    def test_a_note_over_the_limits_is_refused(self):
        d = self.dispatch("task-1")
        for bad in (["x"] * (HANDOFF_MAX_LINES + 1), ["x" * (HANDOFF_LINE_CHARS + 1)], ["a\nb"], [], [" "], "a text", 3):
            with self.subTest(note=str(bad)[:20]):
                code, err = self.write(d, handoff=bad)
                self.assertEqual(code, 1)
                self.assertIn(f"at most {HANDOFF_MAX_LINES} lines", err)
        self.assertEqual(self.write(d, handoff=["x" * HANDOFF_LINE_CHARS] * HANDOFF_MAX_LINES), (0, ""))

    def test_a_session_of_an_older_version_owes_no_note(self):
        d = self.dispatch("task-1")
        events = read_jsonl(str(self.log))
        self.assertTrue(events[-1].pop(HANDOFF_ASKED_KEY))
        self.log.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
        self.assertEqual(self.write(d), (0, ""))

    def test_an_escalate_owes_no_note(self):
        self.assertEqual(self.write(self.dispatch("task-1"), "ESCALATE"), (0, ""))

    def test_a_reviewer_is_not_asked(self):
        self.dispatch("task-1", "reviewer")
        self.assertNotIn(HANDOFF_ASKED_KEY, read_jsonl(str(self.log))[-1])

    def test_a_rework_keeps_the_earlier_note_until_it_writes_a_new_one(self):
        self.done("task-1", "first note")
        self.assertEqual(self.write(self.dispatch("task-1")), (0, ""))
        self.assertIn("- first note", self.dispatch("task-3")["prompt"])
        self.done("task-1")  # none
        self.assertIn("- first note", self.dispatch("task-3")["prompt"])
        self.done("task-1", "second note")
        prompt = self.dispatch("task-3")["prompt"]
        self.assertIn("- second note", prompt)
        self.assertNotIn("first note", prompt)


class HandoffBrief(_Stage):
    def test_the_brief_carries_the_notes_of_the_direct_depends_only(self):
        self.done("task-1", "renamed a to b in src/alpha.py")
        self.done("task-2", "src/beta.py keeps the old key")
        self.assertIn(f"{HANDOFF_DEPENDS_HEAD}\ntask-1:\n- renamed a to b in src/alpha.py\ntask-2:\n- src/beta.py keeps", self.dispatch("task-3")["prompt"])
        self.done("task-3", "gamma note")
        prompt = self.dispatch("task-4")["prompt"]
        self.assertIn("- gamma note", prompt)
        self.assertNotIn("renamed a to b", prompt)

    def test_a_task_without_notes_gets_no_heading(self):
        self.done("task-1")
        self.done("task-2")
        self.assertNotIn(HANDOFF_DEPENDS_HEAD, self.dispatch("task-3")["prompt"])

    def test_the_reviewer_gets_the_note_of_the_task_itself(self):
        self.done("task-1", "alpha note")
        self.assertIn(f"{HANDOFF_REVIEW_HEAD}\ntask-1:\n- alpha note", self.dispatch("task-1", "reviewer")["prompt"])


class BriefText(_Stage):
    def prompts(self, role):
        return [self.dispatch(tid, role)["prompt"] for tid in ("task-1", "task-2")]

    def test_the_whole_task_and_guideline_text_is_in_both_briefs(self):
        rules = Path(self.root, "rules")
        rules.mkdir()
        (rules / BASE_GUIDELINE).write_text("BASE-RULE\n", encoding="utf-8")
        (rules / "python.md").write_text("PYTHON-RULE\n", encoding="utf-8")
        (rules / "rust.md").write_text("RUST-RULE\n", encoding="utf-8")
        files = [str(rules / BASE_GUIDELINE), str(rules / "python.md")]
        task = (self.stage / "task-1.md").read_text(encoding="utf-8").strip()
        for role in (DEV, "reviewer"):
            with self.subTest(role=role), mock.patch("pipeline.briefs_notes.served", return_value=files):
                prompt = self.dispatch("task-1", role)["prompt"]
                self.assertIn(f"\n{task}\n{TASK_TEXT_END}\n", prompt)
                places = [prompt.index(mark) for mark in ("BASE-RULE", "PYTHON-RULE", TASK_TEXT_MARK, "Then reply with exactly: REPORT")]
                self.assertEqual(places, sorted(places))
                self.assertNotIn("RUST-RULE", prompt)

    def test_two_tasks_of_one_project_share_the_start_up_to_the_end_of_the_guidelines(self):
        for role in (DEV, "reviewer"):
            with self.subTest(role=role):
                one, two = self.prompts(role)
                shared = os.path.commonprefix([one, two])
                self.assertIn(os.path.join(GUIDELINES_DIR, BASE_GUIDELINE), shared)
                self.assertTrue(one[len(shared) :].startswith("1"), one[len(shared) :][:40])
                self.assertTrue(shared.endswith("\nStage s, task-"), shared[-40:])

    def test_a_missing_task_file_is_named(self):
        (self.stage / "task-1.md").unlink()
        self.assertIn("the task file is missing or empty", self.dispatch("task-1")["prompt"])

    def test_the_vibe_prompt_does_not_repeat_the_guidelines(self):
        prompt, _ = vibe_prompt.render("---\nname: dev\n---\nrules\n", self.dispatch("task-1")["prompt"], str(self.root), ["src/alpha.py"])
        self.assertNotIn("Guidelines for the changed files:", prompt)
        plain, _ = vibe_prompt.render("---\nname: dev\n---\nrules\n", "do it", str(self.root), ["src/alpha.py"])
        self.assertIn("Guidelines for the changed files:", plain)


SYMBOLS = {
    "load": "src/a.py:3  unknown load\nsrc/a.py:9  function load\nsrc/b.py:4  member Box::load\nsrc/c.py:1  function load_all\n",
    "gone": "(none)\n",
}


class CodeMap(unittest.TestCase):
    def setUp(self):
        self.d = tracked_mkdtemp()
        os.makedirs(os.path.join(self.d, "src"))
        for n in range(12):
            Path(self.d, "src", f"m{n}.py").write_text("x\n", encoding="utf-8")
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop(ENV_NO_LEADS, None)

    def map(self, text, outline="3:1  function run\n1:1  variable os\n"):
        calls = []

        def lp(_repo, *args, **_):
            calls.append(args)
            return outline if args[1] == "outline" else SYMBOLS.get(args[2], "")

        with mock.patch.object(leadparts, "lp", lp):
            out = briefs.code_map(self.d, text)
        self.assertLessEqual({args[:2] for args in calls}, {("nav", "outline"), ("nav", "symbols")})  # no free-text search, no model
        return out

    def test_names_are_listed_where_they_are_defined_and_files_with_their_definitions(self):
        out = self.map("Predicted paths: src/m0.py, src/new.py\nDone: `load()` and `gone` work\n")
        self.assertIn("- `load`: src/a.py:9  function load; src/b.py:4  member Box::load\n", out)
        self.assertIn("src/m0.py: run@3\n", out)
        for absent in ("unknown", "load_all", "gone", "src/new.py", "os@"):
            self.assertNotIn(absent, out)

    def test_every_predicted_file_is_listed(self):
        out = self.map("Predicted paths: " + ", ".join(f"src/m{n}.py" for n in range(12)) + "\n")
        self.assertEqual(out.count("run@3"), 12)

    def test_the_map_is_cut_at_whole_rows(self):
        long = "".join(f"{n}:1  function {'f' * 60}{n}\n" for n in range(1, 30))
        out = self.map("Predicted paths: " + ", ".join(f"src/m{n}.py" for n in range(12)) + "\n", long)
        self.assertLess(len(out), CODE_MAP_CHARS + 200)
        self.assertTrue(all(row.endswith("@29") for row in out.strip().splitlines()[1:]))

    def test_nothing_found_gives_no_heading(self):
        self.assertEqual(self.map("Done: x\n"), "")


if __name__ == "__main__":
    unittest.main()
