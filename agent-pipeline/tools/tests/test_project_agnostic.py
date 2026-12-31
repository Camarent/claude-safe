"""The entry steps assume no language: the briefs carry the project's own commands, a scenario that cannot run is shown and never passes as met, and the plan
checks read names and values of any language. The projects below are only samples: no code branches on them."""

import argparse
import fnmatch
import json
import os
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import audit_format, audit_intake, entry_probe, examiner, plan_entries, pr_body, webskip
from pipeline.backlog_file import parse_line
from pipeline.configuration import AGENTS_DIR, BLOCKED, CLEAN, FIXES, project
from pipeline.configuration.flags import session_allow
from pipeline.configuration.step_texts import EXAM_UNPROVEN_REASON
from pipeline.configuration.verdicts import NOT_CHECKED
from pipeline.fix_class import class_problems
from pipeline.project_commands import commands_clause, configured_commands
from tests.orch_harness import start_index_patch, stop_index_patch
from tests.support.entry_stage import FAULT, L7, EntryStage, report

SAMPLES = {  # language -> (test command of named files, gate command, source file, test file)
    "typescript": ("pnpm vitest run {files}", "npx tsc --noEmit", "src/store.ts", "src/store.test.ts"),
    "rust": ("cargo test --test {files}", "cargo clippy -- -D warnings", "crates/store/src/lib.rs", "crates/store/tests/cut.rs"),
    "go": ("go test {files}", "golangci-lint run", "internal/store/store.go", "internal/store/store_test.go"),
    "cpp": ("ctest --test-dir build -R {files}", "cmake --build build", "src/store.cpp", "tests/store_test.cpp"),
    "python": ("pytest {files}", "ruff check .", "store.py", "tests/test_store.py"),
}
CANNOT_RUN = "cut after row 2: cs-qrun -- build it, command not found"


def setUpModule():
    start_index_patch()


def tearDownModule():
    stop_index_patch()


def settings(language):
    tests, gate, _, _ = SAMPLES[language]
    return {"affected_test_cmd": tests, "gates": [{"name": "lint", "cmd": gate}, {"name": "again", "cmd": gate}]}


class BriefTest(EntryStage, unittest.TestCase):
    def briefs(self):
        a, cfg = argparse.Namespace(dir=self.d, stage="s", feature="s"), project(self.d)
        entry = parse_line(L7)
        assert entry is not None
        return examiner.exam_prompt(a, cfg, "audit-exam-L7", ""), entry_probe.probe_prompt(a, cfg, entry)

    def test_both_briefs_carry_the_commands_of_the_project(self):
        for language in SAMPLES:
            self.setting(**settings(language))
            for brief in self.briefs():
                with self.subTest(language):
                    self.assertIn(f"tests of named files: `{SAMPLES[language][0]}`", brief)
                    self.assertEqual(brief.count(SAMPLES[language][1]), 1)

    def test_a_project_without_commands_sends_the_session_to_its_files(self):
        self.setting(gates=[], affected_test_cmd=None, job_check_cmd=None)
        for brief in self.briefs():
            self.assertIn("Its configuration names no command. Find the others in its files", brief)

    def test_the_throwaway_check_stays_out_of_the_repo_folder(self):
        scratch = re.search(r"throwaway check in the project's language under (\S+)/, ", self.briefs()[0])
        assert scratch is not None
        self.assertTrue(os.path.isabs(scratch[1]))
        self.assertIn("never a file in the repo folder", self.briefs()[0])

    def test_the_brief_says_how_to_reach_code_only_its_own_package_may_use(self):
        for brief in self.briefs():
            self.assertIn("give that project a name below the repo's own package name", brief)

    def test_every_command_a_brief_names_is_allowed_in_the_form_it_gives(self):
        for language in SAMPLES:
            cfg = settings(language)
            allow = session_allow(cfg)
            for line in configured_commands(cfg):
                call = "cs-qrun -- " + line.split("`")[1]
                with self.subTest(call):
                    self.assertTrue(any(fnmatch.fnmatchcase(call, rule) for rule in allow))


class NoLanguageTest(unittest.TestCase):
    LANGUAGE = re.compile(r"\b(?:python3?|pytest|node|npm|npx|tsc|cargo|rust|golang|cmake|ctest|typescript)\b|\.py\b", re.I)

    def test_the_agent_and_the_common_clauses_name_no_language(self):
        agent = Path(AGENTS_DIR, "examiner.md").read_text(encoding="utf-8")
        for name, text in {"agent": agent, "commands": commands_clause({}, "/s"), "auditors": audit_format.RUN_BOUNDARY}.items():
            with self.subTest(name):
                self.assertEqual(self.LANGUAGE.findall(text), [])


class NotCheckedTest(EntryStage, unittest.TestCase):
    def judged(self, body, word=CLEAN):
        return examiner.judge("audit-exam-L7", body, word, "report line")

    def test_a_scenario_that_could_not_run_is_never_clean_and_never_a_block(self):
        for status in ("met", "not checked"):
            with self.subTest(status):
                found = self.judged(report(status, unchecked=[CANNOT_RUN]))
                self.assertEqual((found.verdict, found.unchecked), (NOT_CHECKED, (CANNOT_RUN,)))
                self.assertIn(CANNOT_RUN, found.reason)

    def test_an_examiner_that_says_blocked_stays_blocked(self):
        for status in ("met", "not checked"):
            with self.subTest(status):
                found = self.judged(report(status, unchecked=["all: the repo is at master"], word=BLOCKED), BLOCKED)
                self.assertEqual((found.verdict, found.reason), (BLOCKED, "report line"))

    def test_a_report_without_the_unchecked_key_is_no_verdict(self):
        body = report("met").replace(', "unchecked": []', "")
        self.assertEqual((self.judged(body).verdict, self.judged(body).reason), (BLOCKED, EXAM_UNPROVEN_REASON))

    def test_a_high_fault_that_was_only_read_is_shown_as_not_checked(self):
        for extra in ({}, {"unchecked": [CANNOT_RUN]}):
            with self.subTest(extra):
                found = self.judged(report("met", {**FAULT, "how": "read"}, **extra))
                self.assertEqual((found.verdict, found.unchecked[-1]), (NOT_CHECKED, f"read, not run: {FAULT['text']}"))

    def test_a_pairs_report_that_names_no_pair_does_not_pass_as_not_checked(self):
        def judged(**extra):
            return examiner.judge("audit-exam-pairs", report("not checked", unchecked=[CANNOT_RUN], **extra), CLEAN, "").verdict

        self.assertEqual((judged(), judged(pairs=["L7+L8: not checked"])), (BLOCKED, NOT_CHECKED))

    def test_the_second_look_keeps_what_the_first_could_not_check_until_it_ran(self):
        for extra, verdict, left in (
            ({}, NOT_CHECKED, (CANNOT_RUN,)),
            ({"unchecked_ran": [CANNOT_RUN]}, CLEAN, ()),
            ({"unchecked_ran": "all"}, NOT_CHECKED, (CANNOT_RUN,)),
        ):
            with self.subTest(extra):
                found = examiner.judge("audit-exam-L7-2", report("met", **extra), CLEAN, "", [CANNOT_RUN])
                self.assertEqual((found.verdict, found.unchecked), (verdict, left))

    def test_a_reproduced_fault_wins_over_a_scenario_that_could_not_run(self):
        self.assertEqual(self.judged(report("partly met", FAULT, unchecked=[CANNOT_RUN], word=FIXES), FIXES).verdict, FIXES)

    def test_not_checked_without_a_named_scenario_is_no_verdict(self):
        extras: tuple[dict, ...] = ({"unchecked": []}, {"unchecked": [" "]}, {"unchecked": "all"}, {"unchecked": None})
        for extra in extras:
            with self.subTest(extra):
                found = self.judged(report("not checked", **extra))
                self.assertEqual((found.verdict, found.reason), (BLOCKED, EXAM_UNPROVEN_REASON))

    def test_a_stage_whose_code_cannot_run_goes_on_and_shows_it(self):
        got = self.finish_audits(self.to_audits(), report("not checked", unchecked=[CANNOT_RUN]))
        self.assertEqual(got["verdict"], NOT_CHECKED)
        self.assertNotIn("retry", got)
        r = self.go("next")
        self.assertFalse(r["action"] == "ask_main" and "audit-exam" in r["message"], r)
        self.assertNotIn("fix-plan-1", json.dumps(r))
        line = f"NOT CHECKED: L7: {CANNOT_RUN}"
        self.assertEqual(webskip.skips(self.d, "s"), [line])
        self.assertIn("NOT CHECKED: L7", pr_body.build(self.d, "s"))
        self.assertIn(CANNOT_RUN, Path(self.d, ".work/s/audits/audit-exam-L7.md").read_text(encoding="utf-8"))

    def test_the_setting_asks_the_lead_instead(self):
        self.setting(examiner_unchecked_blocks=True)
        got = self.finish_audits(self.to_audits(), report("not checked", unchecked=[CANNOT_RUN]))
        self.assertEqual(got["verdict"], BLOCKED)
        r = self.go("next")
        self.assertEqual(r["action"], "ask_main", r)
        self.assertIn(CANNOT_RUN, r["message"])

    def test_a_clean_second_look_does_not_hide_what_the_first_could_not_check(self):
        steps = self.to_audits()
        self.finish_audits(steps, report("partly met", FAULT, unchecked=[CANNOT_RUN], word=FIXES))
        self.assertIn(CANNOT_RUN, examiner.exam_prompt(argparse.Namespace(dir=self.d, stage="s", feature="s"), project(self.d), "audit-exam-L7", "-2"))
        evs = [json.loads(line) for line in Path(self.d, ".work/s/orch.jsonl").read_text(encoding="utf-8").splitlines()]
        found = audit_intake.intake_report(self.d, "s", f"{self.d}/.work/s", {"task": "audit-exam-L7-2", "role": "examiner"}, report("met"), CLEAN, "", evs)
        self.assertEqual((found[0], found[2]), (NOT_CHECKED, {"unchecked": [CANNOT_RUN]}))

    def test_an_entry_nobody_could_examine_is_told_apart(self):
        self.finish_audits(self.to_audits(), report("not checked", unchecked=[CANNOT_RUN]))
        self.assertEqual(webskip.unexamined(f"{self.d}/.work/s"), {"L7": f"landed, but nothing of it could be checked here: {CANNOT_RUN}"})

    def test_the_newest_report_of_an_entry_counts(self):
        rows = [("audit-exam-L7", [CANNOT_RUN]), ("audit-exam-L8", ["b"]), ("audit-exam-L7-2", [])]
        log = "".join(json.dumps({"ev": "report", "task": task, "unchecked": texts}) + "\n" for task, texts in rows)
        Path(self.d, ".work/s/orch.jsonl").write_text(log, encoding="utf-8")
        self.assertEqual(webskip.skips(self.d, "s"), ["NOT CHECKED: L8: b"])


class PlanCheckTest(EntryStage, unittest.TestCase):
    def design(self, done):
        return plan_entries.done_design_problems("task-1", f"# t\n\nDone:\n- C1: {done}\n", "")

    def test_done_may_name_files_and_tests_of_any_language(self):
        for _, _, source, test in SAMPLES.values():
            self.assertEqual(self.design(f"a cut run keeps every row in {source}, shown by {test}"), [])
        for name in ("test_cut_run", "TestCutRun", "testCutRun", "cut_run_test"):
            with self.subTest(name):
                self.assertEqual(self.design(f"{name} is green"), [])
        self.assertEqual(self.design("the test `keeps_rows_after_a_cut` is green"), [])

    def test_done_design_is_seen_in_any_language(self):
        for detail in ("limit := 5", "rows = nil", "rows = undefined", "rows = nullptr", "a === b", "saveRows()", "save_rows"):
            with self.subTest(detail):
                self.assertTrue(self.design(f"the code has {detail} at the end"))

    def test_a_fix_task_covers_sites_of_any_language(self):
        self.setting(fix_class_check=True)  # off by default
        for language, (_, _, source, test) in SAMPLES.items():
            fix = f"# task-2: L7: x\nFault-class: a cut run drops its open row\nOther-sites: {source} Store::save; {test} cut\nPredicted paths: {source}, {test}\n"
            with self.subTest(language):
                self.assertEqual(class_problems(f"{self.d}/.work/s", {"task-2": fix}), [])
                self.assertEqual(len(class_problems(f"{self.d}/.work/s", {"task-2": fix.replace(f"Predicted paths: {source}, {test}", "")})), 2)


if __name__ == "__main__":
    unittest.main()
