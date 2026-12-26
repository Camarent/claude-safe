"""The escalation rules E1-E4 in the four docs use the owner's words and the driver's constants (verdicts, HAIKU_REWORK_TRIES)."""

import os
import sys
import unittest

TESTS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(TESTS))
sys.path.insert(0, TESTS)
from pipeline.configuration import HAIKU_REWORK_TRIES
from pipeline.configuration.verdicts import ESCALATE, FAIL, PASS
from repo_layout import pipeline_src, repo_root

REPO = repo_root(__file__)
PIPE_REL = os.path.relpath(pipeline_src(__file__), REPO)  # the pipeline source dir, repo-relative
LADDER_DOC = os.path.join(PIPE_REL, "practices", "orch-pipeline.md")  # links to the one ORCHESTRATOR.md copy, holds none
DOCS = [  # the docs that carry E1-E4 word for word: the one ORCHESTRATOR.md copy and the two agent copies
    os.path.join(PIPE_REL, "ORCHESTRATOR.md"),
    os.path.join(PIPE_REL, "agents", "dev.md"),
    os.path.join(PIPE_REL, "agents", "reviewer.md"),
]
WORDS = {1: "one", 2: "two", 3: "three"}  # the count of Haiku tries, spelled as the docs write it
TRIES = WORDS[1 + HAIKU_REWORK_TRIES]  # one Haiku try, then the rework try: two Haiku tries in all


def _verdicts():
    return ", ".join(f"`{v}`" for v in (PASS, FAIL, ESCALATE))


PHRASES = {
    "E1": (
        "E1: a dev or reviewer step moves from Haiku to Sonnet only after one of these four events, and no other: "
        f"(a) the gate command stayed red after {TRIES} Haiku tries; (b) the dev reply is `{ESCALATE}:` and names one concrete reason; "
        f"(c) the reviewer verdict is `{ESCALATE}` and names one defect with file and line; "
        "(d) a merge-gate fix dev (fix-gate) ended BLOCKED, or its re-merge FAILed, so the next fix is a Sonnet dev."
    ),
    "E2": (
        f"E2: a reviewer verdict is exactly one of {_verdicts()}. `{PASS}` means the status block's `findings` list has no wrong or risky item; a list of only inherited and nit items gives `{PASS}` even when the VERDICT line says `{FAIL}`, unless the report has a PLAN-ERROR, SPEC-CONFLICT, CHECK-ERROR or ESCALATE line. "
        f"`{ESCALATE}` with all three counts 0 and no `{ESCALATE}:` line is invalid: the driver treats it as `{PASS}` and logs a warning with the report id."
    ),
    "E3": 'E3: a file path pattern never selects a model. Do not add routing by path, topic or word such as "network" or "parser".',
    "E4": (
        "E4: an escalation runs once per task and step. After it the next verdict is final for that round; "
        f"a second `{ESCALATE}` of the same kind blocks to the lead with the named reason."
    ),
}


AGENT_DOCS = [
    os.path.join(PIPE_REL, "practices", "bash.md"),  # dev.md and reviewer.md point here: the denial forms live in one place
]
DENIAL_PHRASES = (
    "cwd is the job worktree; run plain `git <args>`, never `cd` before git.",
    "`cs-qrun -- <cmd>` alone in one Bash call: no pipe, no `;`, no `cd`.",
    "Tests take env only through the documented flag, never a `VAR=x` prefix.",
    "Read a range with the Read tool (offset/limit); `sed -n 'A,Bp' file` is one range per call.",
    "No shell variable assignment before a command; write absolute paths.",
)


def missing_phrases(text):
    """-> the rule ids (E1-E4) whose phrase is not in TEXT word for word."""
    return [rule for rule, phrase in PHRASES.items() if phrase not in text]


def _read(rel):
    with open(os.path.join(REPO, rel), encoding="utf-8") as f:
        return f.read()


class DenialFormsDocsTest(unittest.TestCase):
    def test_each_agent_doc_states_the_five_denial_rules(self):
        for rel in AGENT_DOCS:
            text = _read(rel)
            for phrase in DENIAL_PHRASES:
                with self.subTest(doc=rel, phrase=phrase):
                    self.assertIn(phrase, text)

    def test_reviewer_doc_points_to_bash_rules(self):
        self.assertIn(os.path.join("practices", "bash.md"), _read(os.path.join(PIPE_REL, "agents", "reviewer.md")))

    def test_dev_doc_points_at_the_bash_denials(self):
        text = _read(os.path.join(PIPE_REL, "agents", "dev.md"))
        self.assertIn(os.path.join("practices", "bash.md"), text)
        self.assertNotIn("Denied command forms", text)

    def test_reviewer_doc_has_no_review_ccn_route(self):
        self.assertNotIn("review_ccn", _read(os.path.join(PIPE_REL, "agents", "reviewer.md")))


class EscalationDocsTest(unittest.TestCase):
    def test_each_doc_states_e1_to_e4_word_for_word(self):
        for rel in DOCS:
            with self.subTest(doc=rel):
                self.assertEqual(missing_phrases(_read(rel)), [])

    def test_mutated_copy_is_reported(self):
        # an in-memory copy with one phrase altered: the checker names that rule and no other
        text = _read(DOCS[0])
        self.assertEqual(missing_phrases(text), [])
        mutated = text.replace(PHRASES["E1"], PHRASES["E1"].replace("two Haiku tries", "three Haiku tries"))
        self.assertNotEqual(mutated, text)
        self.assertEqual(missing_phrases(mutated), ["E1"])

    def test_ladder_doc_links_to_orchestrator_and_holds_no_copy(self):
        text = _read(LADDER_DOC)
        self.assertIn('ORCHESTRATOR.md "Models: Haiku first"', text)
        self.assertEqual(missing_phrases(text), list(PHRASES))  # none of E1-E4 is copied here


ORCHESTRATOR = os.path.join(PIPE_REL, "ORCHESTRATOR.md")
DECISIONS = os.path.join("docs", "decisions.md")
MODEL_LOG_LINE = "The driver (`pipeline/e1.py` `model_for`) logs each Sonnet dev or reviewer dispatch as `E1(a|b|c|d)`."
REMOVED_ROUTE_WORDS = ("review_ccn", "15 predicted", "escalates by the ccn gate")


def _section(text, heading):
    """-> the text from HEADING up to the next level-2 heading (or the end)."""
    start = text.index(heading)
    end = text.find("\n## ", start + len(heading))
    return text[start:] if end < 0 else text[start:end]


class ModelRouteDocsTest(unittest.TestCase):
    def test_models_section_names_the_e1_driver_and_log_line(self):
        section = _section(_read(ORCHESTRATOR), "## Models: Haiku first")
        self.assertIn(MODEL_LOG_LINE, section)

    def test_orchestrator_states_the_reviewer_escalation_route(self):
        self.assertIn("escalates only by E1(c), its own ESCALATE, and a Sonnet reviewer stays Sonnet.", _read(ORCHESTRATOR))

    def test_no_doc_keeps_the_removed_ccn_or_extra_round_route(self):
        for rel in (ORCHESTRATOR, os.path.join(PIPE_REL, "practices", "orch-pipeline.md"), DECISIONS):
            text = _read(rel)
            for word in REMOVED_ROUTE_WORDS:
                with self.subTest(doc=rel, word=word):
                    self.assertNotIn(word, text)

    def test_decisions_entry_pins_heading_and_next_dispatch_rule(self):
        text = _read(DECISIONS)
        self.assertIn("## E1 dispatch and old logs", text)
        self.assertIn("gets Haiku at its next dispatch", text)


if __name__ == "__main__":
    unittest.main()
