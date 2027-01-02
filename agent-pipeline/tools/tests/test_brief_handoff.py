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
from pipeline import briefs, claude, cli_orch, steps_dispatch, turn_caps, vibe_prompt
from pipeline.configuration import (
    BASE_GUIDELINE,
    DEV,
    ENV_AGENT_KIND,
    ENV_AGENTS_DIR,
    ENV_NO_LEADS,
    ENV_REPORT_FILE,
    ENV_REPORT_STEP,
    REVIEWER,
    SYSTEM_FLAG,
    report_input_path,
)
from pipeline.configuration.handoff import (
    CODE_MAP_CHARS,
    CODE_MAP_HEAD,
    HANDOFF_ASKED_KEY,
    HANDOFF_DEPENDS_HEAD,
    HANDOFF_LEFT_OUT,
    HANDOFF_LINE_CHARS,
    HANDOFF_MAX_LINES,
    HANDOFF_NOTES_CHARS,
    HANDOFF_REVIEW_HEAD,
    SYSTEM_KEY,
    TASK_TEXT_END,
    TASK_TEXT_MARK,
)
from pipeline.util import read_jsonl
from pipeline.verdicts import status_block
from search import leadparts, lsp
from tests.support.tmpdirs import tracked_mkdtemp

PIPELINE_DIR = Path(__file__).resolve().parents[2]
TASK = "# {id}: {title}\nPredicted paths: src/{title}.py, docs/{title}.md\nTest: runner {title}\nDone: the {title} works, MARK-{title}\n"
ROWS = (("task-1", "alpha", ""), ("task-2", "beta", ""), ("task-3", "gamma", " - depends: task-1,task-2"), ("task-4", "delta", " - depends: task-3"))


class _Stage(unittest.TestCase):
    def setUp(self):
        self.root = Path(tracked_mkdtemp()).resolve()
        self.stage = self.root / ".work" / "s"
        (self.stage / "reports").mkdir(parents=True)
        (self.root / "pipeline.local.json").write_text('{"worktrees": false, "testrun": false, "qualityrun": false}', encoding="utf-8")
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

    def test_a_note_over_the_limits_is_cut_with_a_mark(self):
        d = self.dispatch("task-1")
        report = self.stage / "reports" / f"report-{d['id']}.md"
        self.assertEqual(self.write(d, handoff=["y" * (HANDOFF_LINE_CHARS + 1), *["x"] * (HANDOFF_MAX_LINES + 1)]), (0, ""))
        note = (status_block(report.read_text(encoding="utf-8")) or {})["handoff"]
        self.assertEqual([len(note), len(note[0]), note[-1]], [HANDOFF_MAX_LINES, HANDOFF_LINE_CHARS, "[3 more lines cut]"])
        self.assertTrue(note[0].endswith("y [cut]"))
        code, _ = self.write(d, "PASS", handoff=["x"] * (HANDOFF_MAX_LINES + 1))
        self.assertEqual(code, 1)  # the verdict is checked as before

    def test_a_note_of_another_shape_is_refused(self):
        d = self.dispatch("task-1")
        for bad in (["a\nb"], [], [" "], "a text", 3):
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
        self.assertEqual(self.write(self.dispatch("task-1"), "ESCALATE", escalate_kind="stuck"), (0, ""))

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


class ManyNotes(_Stage):
    def test_a_task_that_depends_on_a_whole_stage_gets_whole_notes_up_to_the_limit(self):
        tids = [f"task-{n}" for n in range(1, 39)]
        bullets = "".join(f"- {tid} t{tid} - review: task\n" for tid in tids) + f"- task-39 last - review: task - depends: {','.join(tids)}\n"
        (self.stage / "TASKS.md").write_text(f"# s\nGraph: depends\n\n## Tasks\n{bullets}\n## Graph\n", encoding="utf-8")
        for tid in (*tids, "task-39"):
            (self.stage / f"{tid}.md").write_text(TASK.format(id=tid, title="alpha"), encoding="utf-8")
        line = "x" * (HANDOFF_LINE_CHARS - 1)
        for tid in tids:
            self.done(tid, *[line] * (HANDOFF_MAX_LINES - 1), f"END-{tid}.")
        prompt = self.dispatch("task-39")["prompt"]
        notes = prompt[prompt.index(HANDOFF_DEPENDS_HEAD) : prompt.index(TASK_TEXT_MARK)]
        self.assertLess(len(notes), HANDOFF_NOTES_CHARS + 1000)
        kept = [tid for tid in tids if f"END-{tid}." in notes]
        self.assertEqual(kept, tids[-len(kept) :])
        self.assertEqual(notes.count(line), len(kept) * (HANDOFF_MAX_LINES - 1))
        self.assertIn(HANDOFF_LEFT_OUT.format(tasks=", ".join(tids[: -len(kept)])), notes)


class BriefText(_Stage):
    def session_args(self, d):
        """-> the claude arguments the driver starts dispatch D with."""
        return claude.with_system(claude.claude_args(d["agent"], d["model"], None, d["prompt"], str(self.root)), d[SYSTEM_KEY])

    def served(self):
        rules = Path(self.root, "rules")
        rules.mkdir()
        for name, text in ((BASE_GUIDELINE, "BASE-RULE"), ("python.md", "PYTHON-RULE"), ("rust.md", "RUST-RULE")):
            (rules / name).write_text(text + "\n", encoding="utf-8")
        return [str(rules / BASE_GUIDELINE), str(rules / "python.md")]

    def test_the_task_is_in_the_prompt_and_the_guidelines_of_a_dev_in_the_system_text(self):
        files = self.served()
        task = (self.stage / "task-1.md").read_text(encoding="utf-8").strip()
        for role in (DEV, REVIEWER):
            with self.subTest(role=role), mock.patch("pipeline.briefs_notes.served", return_value=files):
                d = self.dispatch("task-1", role)
                self.assertIn(f"\n{task}\n{TASK_TEXT_END}\n", d["prompt"])
                for rule in ("BASE-RULE", "PYTHON-RULE"):
                    self.assertNotIn(rule, d["prompt"])
                    self.assertEqual(rule in d[SYSTEM_KEY], role == DEV)
                self.assertNotIn("RUST-RULE", d[SYSTEM_KEY])
                self.assertEqual([path in d["prompt"] for path in files], [role == REVIEWER] * 2)  # a reviewer gets the names

    def test_the_planners_size_estimate_is_in_no_brief(self):
        path = self.stage / "task-1.md"
        task = path.read_text(encoding="utf-8").strip()
        path.write_text(f"{task}\nturns <= 25\nReply in 3 lines.\n", encoding="utf-8")
        for role in (DEV, REVIEWER):
            with self.subTest(role=role):
                prompt = self.dispatch("task-1", role)["prompt"]
                self.assertIn(f"\n{task}\nReply in 3 lines.\n{TASK_TEXT_END}\n", prompt)
                self.assertNotIn("turns <=", prompt)

    def test_two_tasks_get_the_same_system_text_word_for_word(self):
        for role in (DEV, REVIEWER):
            with self.subTest(role=role):
                one = self.dispatch("task-1", role)
                self.add_event({"ev": "retry", "task": "task-2", "note": "LEAD-SAYS"})
                two = self.dispatch("task-2", role)
                self.assertEqual(one[SYSTEM_KEY], two[SYSTEM_KEY])
                self.assertIn("LEAD-SAYS", two["prompt"])
                shared = one[SYSTEM_KEY].replace(str(PIPELINE_DIR), "")  # a checkout folder such as task-14 holds a task id
                for own in ("task-1", "task-2", "Stage s", str(self.root), one["id"] + ".md", "LEAD-SAYS"):
                    self.assertNotIn(own, shared)
                args = self.session_args(two)
                self.assertEqual(args[args.index(SYSTEM_FLAG) + 1], one[SYSTEM_KEY])
                self.assertEqual(args[-2:], ["--", two["prompt"]])

    def test_the_turn_cap_of_a_reviewer_leaves_the_system_text_alone(self):
        d = self.dispatch("task-1", REVIEWER)
        args = turn_caps.TurnCap(40, "LEFT.").args(self.session_args(d))
        self.assertEqual(args.count(SYSTEM_FLAG), 1)
        self.assertEqual(args[args.index(SYSTEM_FLAG) + 1], d[SYSTEM_KEY])
        self.assertTrue(args[-1].startswith("Turn cap: your session is cut after 40 turns"))
        self.assertTrue(args[-1].endswith(d["prompt"]))

    def test_a_role_that_checks_no_task_gets_no_system_text(self):
        self.assertNotIn(SYSTEM_KEY, self.dispatch("task-1", "web-tester"))

    def test_a_missing_task_file_is_named(self):
        (self.stage / "task-1.md").unlink()
        self.assertIn("the task file is missing or empty", self.dispatch("task-1")["prompt"])

    def test_a_vibe_run_gets_both_parts_and_the_guidelines_once(self):
        agents = self.root / "agents"
        agents.mkdir()
        (agents / "dev.md").write_text("---\nname: dev\n---\nrules\n", encoding="utf-8")
        d = self.dispatch("task-1")
        with mock.patch.dict(os.environ, {ENV_AGENTS_DIR: str(agents)}):
            prompt = vibe_prompt.session_inputs(self.session_args(d), str(self.root), ["src/alpha.py"])[0]
            plain = vibe_prompt.session_inputs(["-p", "--agent", "dev", "--", "do it"], str(self.root), ["src/alpha.py"])[0]
        self.assertEqual(prompt.count(d[SYSTEM_KEY]), 1)
        self.assertLess(prompt.index(d[SYSTEM_KEY]), prompt.index(d["prompt"]))
        self.assertNotIn("Guidelines for the changed files:", prompt)
        self.assertIn("Guidelines for the changed files:", plain)

    def test_only_the_first_dev_session_gets_the_code_map(self):
        (self.root / "src").mkdir()
        (self.root / "src" / "alpha.py").write_text("x\n", encoding="utf-8")
        report = self.stage / "reports" / "report-x.md"
        report.write_text("VERDICT: FAIL\n", encoding="utf-8")
        with mock.patch.object(leadparts, "lp", lambda *_a, **_k: "3:1  function run\n"), mock.patch.dict(os.environ):
            os.environ.pop(ENV_NO_LEADS, None)
            self.assertIn(CODE_MAP_HEAD, self.dispatch("task-1")["prompt"])
            self.assertNotIn(CODE_MAP_HEAD, self.dispatch("task-1", rework=str(report))["prompt"])
            self.assertNotIn(CODE_MAP_HEAD, self.dispatch("task-1", REVIEWER)["prompt"])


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

    def map(self, text, outline="3:1  function run\n4:5  variable os  in run\n"):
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

    def test_a_typescript_file_is_listed_with_its_top_level_values(self):
        outline = (
            "1:14  variable load\n2:9  variable inner  in load\n3:18  function map() callback  in load\n5:7  variable LIMIT\n6:1  class Box\n"
            "7:3  property size  in Box\n8:3  method open  in Box\n10:1  function run\n10:31  variable z  in run\n"
        )
        self.assertIn("src/m0.py: Box@6 open@8 run@10 load@1 LIMIT@5\n", self.map("Predicted paths: src/m0.py\n", outline))

    def test_a_go_file_is_listed_with_its_methods(self):
        outline = "3:6  struct Store\n5:7  const Max\n7:5  variable cache\n9:1  method (*Store).Load\n12:1  method (Store).Size\n14:1  function New\n"
        self.assertIn("src/m0.py: Store@3 Load@9 Size@12 New@14 Max@5 cache@7\n", self.map("Predicted paths: src/m0.py\n", outline))

    def outline(self, source, syms, folds):
        """-> what `lp nav outline` prints for the file text SOURCE when the server answers SYMS [(line from 0, kind number, name)] and FOLDS."""
        path = Path(self.d, "src", "x.ts")
        path.write_text(source, encoding="utf-8")
        rows = [{"name": name, "kind": kind, "location": {"range": {"start": {"line": line, "character": 2}}}} for line, kind, name in syms]
        client = mock.Mock()
        client.req.side_effect = folds if isinstance(folds, Exception) else None
        client.req.return_value = folds
        out = io.StringIO()
        with mock.patch.multiple(lsp, _open_for=lambda *_: 0, _ask_req=lambda *_a, **_k: rows), contextlib.redirect_stdout(out):
            lsp._cmd_outline(client, None, str(path), "ts", self.d)
        return out.getvalue()

    def test_imported_names_are_no_definitions(self):
        source = 'import { a } from "./a";\nimport {\n  b,\n  c,\n} from "./b";\nexport {\n  d,\n} from "./d";\nconst {\n  e,\n} = a;\nfunction run() {}\n'
        syms = [(0, 13, "a"), (2, 13, "b"), (3, 13, "c"), (6, 13, "d"), (9, 13, "e"), (11, 12, "run")]
        folds = [{"startLine": 1, "endLine": 4}, {"startLine": 5, "endLine": 7}, {"startLine": 8, "endLine": 10}]
        out = self.outline(source, syms, folds)
        self.assertIn("3:3  import b\n", out)
        self.assertIn("src/m0.py: run@12 e@10\n", self.map("Predicted paths: src/m0.py\n", out))

    def test_a_range_the_server_calls_imports_counts_and_a_server_without_ranges_is_no_error(self):
        syms = [(1, 13, "a"), (3, 13, "b")]
        source = 'bring {\n  a,\n} "./a"\nconst b = 1;\n'
        self.assertEqual(self.outline(source, syms, [{"startLine": 0, "endLine": 2, "kind": "imports"}]), "2:3  import a\n4:3  variable b\n")
        self.assertEqual(self.outline(source, syms, RuntimeError("Unhandled method")), "2:3  variable a\n4:3  variable b\n")

    def test_the_limit_drops_values_before_functions(self):
        out = self.map("Predicted paths: src/m0.py\n", "".join(f"{n}:1  const V{n}\n" for n in range(1, 60)) + "70:1  function last\n")
        self.assertIn("src/m0.py: last@70 V1@1 ", out)
        self.assertIn("V39@39 +20\n", out)

    def test_the_outline_names_the_symbol_that_holds_a_local(self):
        start = {"start": {"line": 1, "character": 8}}
        syms = [{"name": "inner", "kind": 13, "containerName": "load", "location": {"range": start}}, {"name": "load", "kind": 13, "selectionRange": start}]
        out = io.StringIO()
        with mock.patch.multiple(lsp, _open_for=lambda *_: 0, _ask_req=lambda *_a, **_k: syms), contextlib.redirect_stdout(out):
            lsp._cmd_outline(mock.Mock(**{"req.return_value": []}), None, str(Path(self.d, "src", "m0.py")), "ts", str(self.d))
        self.assertEqual(out.getvalue(), "2:9  variable inner  in load\n2:9  variable load\n")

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
