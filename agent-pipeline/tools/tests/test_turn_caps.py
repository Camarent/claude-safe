"""The turn caps of auditors, reviewers and examiners: they grow with the changed lines, no money cap is left, and a hook warns the session before the cut."""

import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from pipeline import claude, driver, review_size, turn_caps, vibe_prompt
from pipeline.configuration import AUDITORS, DEV, REVIEWER, project
from pipeline.configuration.entry_flow import EXAMINER_TURNS_KEY
from pipeline.configuration.errors import ConfigError
from pipeline.configuration.exam_batches import EXAM_LOOK_TURNS
from pipeline.configuration.turn_limits import TURN_KEYS
from pipeline.configuration.verdicts import EXAMINER
from pipeline.ctx import Ctx
from pipeline.run import Run

SCRIPT = TOOLS / "turn_warning.py"


def git(root, *args) -> None:
    subprocess.run(["git", "-C", root, "-c", "user.name=t", "-c", "user.email=t@example.com", *args], check=True, capture_output=True)


class ProjectCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        Path(self.root, ".work", "s").mkdir(parents=True)
        self.setting()

    def setting(self, **values):
        Path(self.root, "pipeline.local.json").write_text(json.dumps({"branch_release": "main", **values}), encoding="utf-8")

    def change(self, lines, branch="stage/s"):
        """A repo whose BRANCH adds LINES text lines, and a binary file, to main."""
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "base")
        git(self.root, "checkout", "-q", "-b", branch)
        Path(self.root, "notes.any").write_text("x\n" * lines, encoding="utf-8")
        Path(self.root, "image.bin").write_bytes(b"\0\n" * 9000)
        git(self.root, "add", "notes.any", "image.bin")
        git(self.root, "commit", "-q", "-m", "work")

    def turns(self, role, step, looks=1):
        return turn_caps.cap_of(Ctx(Run(stage="s", dir=self.root)), role, step, looks).turns


class SizeTest(ProjectCase):
    def test_the_cap_grows_by_full_steps_up_to_the_maximum(self):
        cfg = project(self.root)
        for lines, turns in ((0, 40), (999, 40), (1000, 45), (3500, 55), (12000, 100), (900000, 100)):
            with self.subTest(lines):
                self.assertEqual(turn_caps.grown(cfg, 40, lines), turns)

    def test_no_base_is_no_cap_and_no_line_count_is_no_growth(self):
        cfg = project(self.root)
        self.assertEqual(turn_caps.grown(cfg, 0, 5000), 0)
        self.assertEqual(turn_caps.grown({**cfg, "turn_cap_lines": 0}, 40, 5000), 40)

    def test_every_audit_role_grows_with_the_lines_git_counts(self):
        self.change(2000)
        for role in AUDITORS:
            with self.subTest(role):
                self.assertEqual(self.turns(role, "audit-x"), 90 if role == EXAMINER else 50)
        self.assertEqual(self.turns("sec-auditor", "audit-sec-opus"), 90)

    def test_an_examiner_session_gets_more_for_each_further_entry_and_none_when_it_has_no_cap(self):
        one = self.turns(EXAMINER, "exam-s1")
        self.assertEqual([self.turns(EXAMINER, "exam-s1", looks) - one for looks in (0, 1, 3)], [0, 0, 2 * EXAM_LOOK_TURNS])
        self.setting(**{EXAMINER_TURNS_KEY: 0})
        self.assertEqual(self.turns(EXAMINER, "exam-s1", 3), 0)

    def test_a_reviewer_grows_with_its_own_job(self):
        self.change(3000, branch="job")
        parts = ({**project(self.root), "branch_work": "main"}, "job", [("", self.root, self.root)])
        with (
            mock.patch.object(turn_caps.worktree_marks, "task_parts", return_value=parts),
            mock.patch.object(turn_caps, "stage_work_branch", return_value="main"),
        ):
            self.assertEqual(self.turns(REVIEWER, "task-1"), 55)

    def test_without_a_diff_the_base_stays(self):
        for role, turns in ((REVIEWER, 40), ("sec-auditor", 40), (EXAMINER, 80)):
            with self.subTest(role):
                self.assertEqual(self.turns(role, "task-1"), turns)

    def test_a_project_sets_each_number(self):
        self.change(2000)
        self.setting(auditor_max_turns=10, turn_cap_lines=500, turn_cap_step=3, turn_cap_max=20)
        self.assertEqual(self.turns("ux-reviewer", "audit-ux"), 20)
        self.setting(auditor_max_turns=10, turn_cap_lines=500, turn_cap_step=2)
        self.assertEqual(self.turns("sec-auditor", "audit-sec"), 18)

    def test_a_maximum_of_zero_is_no_maximum(self):
        cfg = {**project(self.root), "turn_cap_max": 0}
        self.assertEqual(turn_caps.grown(cfg, 40, 900000), 4540)

    def test_a_setting_that_is_no_count_is_refused_by_name(self):
        for key in TURN_KEYS:
            for value in (-1, 2.5, True, "many", None):
                with self.subTest(key=key, value=value):
                    self.setting(**{key: value})
                    with self.assertRaisesRegex(ConfigError, f"`{key}`"):
                        project(self.root)

    def test_the_rerun_stays_above_the_first_pass(self):
        self.change(3000)
        for values in ({}, {"turn_cap_max": 60}, {"turn_cap_max": 30}, {"auditor_max_turns": 90}, {"auditor_escalate_max_turns": 20}, {"turn_cap_max": 0}):
            with self.subTest(values):
                self.setting(**values)
                with contextlib.redirect_stderr(io.StringIO()):
                    self.assertGreater(self.turns("sec-auditor", "audit-sec-opus"), self.turns("sec-auditor", "audit-sec"))

    def test_a_cap_cut_by_the_maximum_is_named_in_the_output(self):
        for value, said in ((30, "`reviewer_max_turns` 40 is cut to 30 turns by `turn_cap_max` 30"), (40, ""), (0, "")):
            with self.subTest(value):
                self.setting(turn_cap_max=value)
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.turns(REVIEWER, "task-1")
                self.assertIn(said, err.getvalue())
                self.assertEqual(bool(said), bool(err.getvalue()))


class GeneratedTest(ProjectCase):
    def lines(self, files, **setting):
        """-> the size of a change that adds FILES (path -> text) to a project with SETTING."""
        self.setting(**setting)
        git(self.root, "init", "-q", "-b", "main")
        git(self.root, "commit", "-q", "--allow-empty", "-m", "base")
        for name, text in files.items():
            path = Path(self.root, name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        git(self.root, "add", *files)
        git(self.root, "commit", "-q", "-m", "work")
        return review_size.changed_lines(self.root, self.root, "main~1...main")

    def test_a_file_that_git_marks_does_not_count(self):
        marks = "a.lock -diff\nb.lock linguist-generated\nc.lock linguist-generated=true\nd.any linguist-generated=false\n"
        files = dict.fromkeys(("a.lock", "b.lock", "c.lock", "d.any"), "x\n" * 100)
        self.assertEqual(self.lines({".gitattributes": marks, **files}), 104)

    def test_a_file_that_the_project_marks_does_not_count(self):
        files = {"made.any": "x\n" * 10, "head.any": "made by a tool\n" * 100}
        self.assertEqual(self.lines(files, generated_marker="made by a tool"), 10)

    def test_a_renamed_file_counts_its_changed_lines_only(self):
        self.lines({"old.any": "".join(f"{i}\n" for i in range(100))})
        git(self.root, "mv", "old.any", "new name.any")
        Path(self.root, "new name.any").write_text("".join(f"{i}\n" for i in range(102)), encoding="utf-8")
        git(self.root, "commit", "-qam", "move")
        self.assertEqual(review_size.changed_lines(self.root, self.root, "main~1...main"), 2)


class SessionTest(ProjectCase):
    def args_of(self, role, step):
        """-> the claude arguments the driver starts STEP of ROLE with."""
        seen: list = []

        def session(args, *_a, **_k):
            seen.append(args)
            return {**claude.usage({}), "result": "VERDICT: CLEAN"}

        c = Ctx(Run(stage="s", dir=self.root, session=session))
        fakes: dict[str, Any] = {
            "orch": lambda *a, **k: {"verdict": "CLEAN"},
            "review_begin": lambda *a: "",
            "review_reset": lambda *a: "",
            "session_cwd": lambda *a: self.root,
        }
        with mock.patch.multiple(driver, **fakes):
            driver.run_one(c, {"id": "a1", "agent": role, "role": role, "model": "sonnet", "prompt": "BRIEF", "task": step})
        return seen[0]

    def test_every_checking_role_is_bounded_by_turns_and_never_by_money(self):
        self.setting(auditor_max_budget_usd=2.5, auditor_escalate_max_budget_usd=6.0)  # removed keys that a project may still hold
        for role in (*AUDITORS, REVIEWER):
            with self.subTest(role):
                args, turns = self.args_of(role, "audit-x"), 80 if role == EXAMINER else 40
                self.assertEqual(claude.max_turns_of(args), turns)
                self.assertNotIn("--max-budget-usd", args)
                self.assertIn(f"cut after {turns} turns", args[args.index("--append-system-prompt") + 1])
                hooks = json.loads(args[args.index("--settings") + 1])["hooks"]
                self.assertIn(f"turn_warning.py {turns * 3 // 4} {turns} ", hooks["PostToolBatch"][0]["hooks"][0]["command"])

    def test_the_driver_gives_an_examiner_session_turns_for_each_of_its_entries(self):
        log = Path(self.root, ".work", "s", "orch.jsonl")
        log.parent.mkdir(parents=True, exist_ok=True)
        for count in (1, 3):
            looks: dict[str, list] = {f"audit-exam-L{n}": [] for n in range(count)}
            log.write_text(json.dumps({"ev": "dispatch", "id": "a1", "task": "exam-s1", "role": EXAMINER, "exam_looks": looks}) + "\n", encoding="utf-8")
            with self.subTest(count):
                self.assertEqual(claude.max_turns_of(self.args_of(EXAMINER, "exam-s1")), 80 + (count - 1) * EXAM_LOOK_TURNS)

    def test_a_dev_and_a_role_without_a_cap_get_neither_text_nor_hook(self):
        self.setting(auditor_max_turns=0)
        for role in (DEV, "sec-auditor"):
            with self.subTest(role):
                args = self.args_of(role, "x")
                self.assertEqual(args[-1], "BRIEF")
                self.assertNotIn("--settings", args)
                self.assertNotIn("--append-system-prompt", args)
                self.assertNotIn("--max-turns", args)

    def test_what_is_left_is_never_a_pass(self):
        for role, step, words in (
            ("sec-auditor", "audit-sec", "answer ESCALATE"),
            ("sec-auditor", "audit-sec-opus", "answer BLOCKED"),
            ("arch-auditor", "audit-arch-2", "answer BLOCKED"),
            (REVIEWER, "task-1", 'list "unchecked" of your status block'),
            (EXAMINER, "audit-exam-L7", 'under "unchecked"'),
        ):
            with self.subTest(step=step, role=role):
                args = self.args_of(role, step)
                text = args[args.index("--append-system-prompt") + 1]
                self.assertIn(words, text)
                self.assertIn("never as passed", text)
                if role != EXAMINER:
                    self.assertIn("Only what this cap stops you from checking", text)

    def test_a_vibe_run_is_promised_neither_a_cap_nor_a_warning(self):
        args = self.args_of(REVIEWER, "task-1")
        self.assertIn("Turn cap:", " ".join(args))
        prompt = vibe_prompt.session_inputs(args, self.root)[0]
        self.assertIn("BRIEF", prompt)
        for words in ("Turn cap:", "is cut after", "warns you at turn"):
            self.assertNotIn(words, prompt)


class WarningTest(ProjectCase):
    def message(self, answers, calls):
        """-> what the hook that the driver passes prints after the tool CALLS of a session whose transcript holds ANSWERS answers, each written as two lines."""
        path = Path(self.root, "t.jsonl")
        rows: list[dict] = [
            {"type": "assistant", "message": {"id": f"m{i // 2}", "content": [{"type": "tool_use", "id": f"call{i // 2}"}]}} for i in range(answers * 2)
        ]
        rows += [{"type": "assistant", "isSidechain": True, "message": {"id": f"sub{i}"}} for i in range(50)] + [{"type": "user", "message": {}}]
        path.write_text("".join(json.dumps(r) + "\n" for r in rows) + "cut li", encoding="utf-8")
        args = turn_caps.TurnCap(40, "List what's left.").args(["-p", "--", "x"])
        hooks = json.loads(args[args.index("--settings") + 1])["hooks"]
        ((event, rules),) = hooks.items()
        stdin = json.dumps({"transcript_path": str(path), "hook_event_name": event, "tool_calls": [{"tool_use_id": c} for c in calls]})
        return subprocess.run(["sh", "-c", rules[0]["hooks"][0]["command"]], input=stdin, capture_output=True, text=True, check=True).stdout

    def test_the_session_is_warned_from_three_quarters_of_its_cap(self):
        self.assertEqual(self.message(29, ["call28"]), "")
        got = json.loads(self.message(30, ["call29"]))["hookSpecificOutput"]
        self.assertEqual(got["hookEventName"], "PostToolBatch")  # the event that also fires when each call of the turn was refused
        self.assertIn("Turn 30 of 40", got["additionalContext"])
        self.assertIn("write your report now. List what's left.", got["additionalContext"])

    def test_an_answer_that_the_transcript_does_not_hold_yet_counts(self):
        self.assertIn("Turn 30 of 40", self.message(29, ["call29", "call29b"]))
        self.assertEqual(self.message(28, ["call28"]), "")

    def test_a_broken_input_never_disturbs_the_session(self):
        for text in ("", "[]", "{}", json.dumps({"transcript_path": "/no/such", "hook_event_name": "PostToolUse"})):
            with self.subTest(text):
                done = subprocess.run([sys.executable, "-I", str(SCRIPT), "30", "40", "x"], input=text, capture_output=True, text=True, check=False)
                self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))


if __name__ == "__main__":
    unittest.main()
