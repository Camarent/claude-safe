"""Agent files stay under their recorded size caps; gate-rule keywords survive the split into <agent>/rare-rules.md."""

import glob
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.support.ci_drift import check_steps

AGENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "agents")

# One <agent>.cap per agent file in agent_caps/: the first non-comment line is its byte cap;
# the # lines keep the history of each raised cap.
CAP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent_caps")

DEV_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "scripts", "dev.sh")


# Gate-rule keywords that existed in the agent files before the split.
KEYWORDS = ("ccn", "mutation check", "PLAN GAP", "Predicted paths", "VERDICT")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def agent_caps():
    """Map each agent file (<stem>.md) to the byte cap in <CAP_DIR>/<stem>.cap."""
    caps = {}
    for path in sorted(glob.glob(os.path.join(CAP_DIR, "*.cap"))):
        name = os.path.splitext(os.path.basename(path))[0] + ".md"
        values = [line.strip() for line in read(path).splitlines() if line.strip() and not line.startswith("#")]
        caps[name] = int(values[0])
    return caps


def agent_text(name):
    """The agent file plus its split files (<agents>/<name>/*.md)."""
    stem = os.path.splitext(name)[0]
    parts = [read(os.path.join(AGENTS, name))]
    parts.extend(read(path) for path in sorted(glob.glob(os.path.join(AGENTS, stem, "*.md"))))
    return "\n".join(parts)


CAVEMAN_BEGIN = "<!-- caveman:begin -->"

# One phrase per trigger-only architect bullet moved to architect/rare-rules.md (not in architect.md).
ARCHITECT_MOVED_ANCHORS = (
    "New real path (provider, API, binary)",
    "Scan tool (vulture, knip)",
    "`qrun-op:`: a shell operator",
    "`qrun-glob:`",
    "Lint lines name",
    "Find-then-edit: split into a list task",
    "Headless dev: every command in a task",
)

# Per-agent ceilings on bullets longer than 400 chars (before the caveman block); the ceilings only go down.
LONG_BULLET_CEILINGS = {
    "architect.md": 3,
    "architect/rare-rules.md": 5,
    "dev.md": 0,
    "reviewer.md": 0,
    "web-tester.md": 0,
}


def long_bullet_count(text):
    """Lines starting with '- ' over 400 chars, before the caveman block."""
    head = text.split(CAVEMAN_BEGIN, 1)[0]
    return sum(1 for line in head.splitlines() if line.startswith("- ") and len(line) > 400)


def over_cap_message(caps, agents_dir):
    """One line per agent file over its cap in caps (name, size, cap), naming the remedy; empty when all fit."""
    lines = []
    for name, cap in caps.items():
        size = os.path.getsize(os.path.join(agents_dir, name))
        if size > cap:
            stem = os.path.splitext(name)[0]
            lines.append(f"{name}: {size} bytes > cap {cap}; move a trigger-only rule to {stem}/rare-rules.md")
    return "\n".join(lines)


class AgentRules(unittest.TestCase):
    def test_agent_files_under_recorded_size_caps(self):
        msg = over_cap_message(agent_caps(), AGENTS)
        self.assertFalse(msg, msg)

    def test_over_cap_message_names_every_overrun(self):
        with tempfile.TemporaryDirectory() as tmp:
            caps = {"a.md": 10, "b.md": 10, "c.md": 100}
            for name in caps:
                with open(os.path.join(tmp, name), "w", encoding="utf-8") as f:
                    f.write("x" * 20)
            msg = over_cap_message(caps, tmp)
        self.assertIn("a.md", msg)
        self.assertIn("b.md", msg)
        self.assertNotIn("c.md", msg)
        for line in msg.splitlines():
            self.assertIn("move a trigger-only rule to", line)
        self.assertIn("a/rare-rules.md", msg)
        self.assertIn("b/rare-rules.md", msg)

    def test_gate_keywords_survive_the_split(self):
        text = "\n".join(agent_text(name) for name in agent_caps())
        for word in KEYWORDS:
            self.assertTrue(word in text, f"keyword missing: {word}")

    def test_dev_batches_reads_and_runs_the_test_per_batch(self):
        text = read(os.path.join(AGENTS, "dev.md"))
        self.assertIn("start with the Pattern file and the predicted files", text)
        self.assertNotIn("read the task file", text)  # the brief holds it
        self.assertIn("once per edit batch", text)

    def test_dev_names_the_mutation_in_the_report(self):
        text = read(os.path.join(AGENTS, "dev.md"))
        self.assertIn("name the mutation in the report as `mutation: <what was changed>`", text)
        block = text[text.index("Report format (") :]
        self.assertIn("mutation: <what was changed, or none>", block)

    def test_dev_never_runs_the_full_gate(self):
        self.assertIn("Do not run the full suite or a full gate", read(os.path.join(AGENTS, "dev.md")))

    def test_check_case_runs_the_agent_cap_test(self):
        text = read(DEV_SCRIPT)
        lines = text.splitlines()
        self.assertIn("agentcap", check_steps(text))
        self.assertTrue([line for line in lines if line.startswith("  agentcap)") and "pytest agent-pipeline/tools/tests/test_agent_rules.py" in line])

    def test_architect_measure_needs_and_test_environment_rules(self):
        text = read(os.path.join(AGENTS, "architect", "rare-rules.md"))
        self.assertIn('never requires "no driver running"', text)
        self.assertIn("Needs: <path> :: <literal>", text)
        self.assertIn("plan-gap: check", text)
        self.assertIn("runs behind `cs-qrun --`, which sets the variables of `env`", text)

    def test_architect_parser_swap_names_loosening_verdicts(self):
        text = read(os.path.join(AGENTS, "architect", "rare-rules.md"))
        self.assertIn("Parser swap", text)
        self.assertIn("the task names the verdicts that may loosen", text)
        self.assertIn("Every other verdict may only tighten.", text)

    def test_architect_mutation_and_unchanged_behaviour_rules(self):
        text = read(os.path.join(AGENTS, "architect.md"))
        self.assertIn("its named test never mocks the function the mutation reverts", text)
        self.assertIn('no "behaviour unchanged" item over a config value another item switches', text)

    def test_architect_trigger_rules_live_in_rare_rules(self):
        rare = read(os.path.join(AGENTS, "architect", "rare-rules.md"))
        main = read(os.path.join(AGENTS, "architect.md"))
        for anchor in ARCHITECT_MOVED_ANCHORS:
            with self.subTest(anchor=anchor):
                self.assertIn(anchor, rare)
                self.assertNotIn(anchor, main)

    def test_architect_ui_selector_rule_lives_in_rare_rules(self):
        rare = read(os.path.join(AGENTS, "architect", "rare-rules.md"))
        self.assertIn("UI selectors: each UI element or term a Done line names", rare)
        self.assertIn("gets its selector or source field (path symbol)", rare)
        self.assertIn("checked against the code before the task is written", rare)
        self.assertIn("named as new, with the file that will draw it", rare)

    def test_reviewer_pass_report_is_counts_only(self):
        text = read(os.path.join(AGENTS, "reviewer.md"))
        self.assertIn("PASS: report only the verdict, the counts line", text)
        self.assertIn("FAIL: keep every wrong item with its quote", text)

    def test_reviewer_stops_edge_case_loop_after_two_rounds(self):
        text = read(os.path.join(AGENTS, "reviewer.md"))
        self.assertIn("after two rounds a new edge case with no real failure is a nit. A real defect blocks in any round", text)

    def test_reviewer_mutation_check_and_fragile_test_rules(self):
        text = read(os.path.join(AGENTS, "reviewer.md"))
        self.assertIn("CHECK-ERROR", text)
        self.assertIn("fragile", text)

    def test_architect_audit_fix_guard_and_lint_rules(self):
        text = read(os.path.join(AGENTS, "architect.md"))
        self.assertIn("lazy re-export", text)
        self.assertIn("boundary layer", text)
        self.assertIn("`ruff check <paths>`, never a narrowed `--select`", text)
        self.assertIn("is dropped from Done, not iterated", text)

    def test_architect_uses_batch(self):
        text = read(os.path.join(AGENTS, "architect.md"))
        self.assertIn("`cs-plan batch`", text)

    def test_architect_research_and_ops_input_rules(self):
        text = read(os.path.join(AGENTS, "architect.md"))
        self.assertNotIn("absolute main-tree paths", text)
        self.assertIn("Research task (`Type: research`", text)
        self.assertIn("the driver blocks once up front", text)

    def test_merger_auto_merges_only_init_add_add_conflicts(self):
        text = read(os.path.join(AGENTS, "merger.md"))
        self.assertIn("an add/add conflict on an `__init__.py` (both branches added the file) keeps both sides' lines", text)
        self.assertIn("any other add/add conflict stays a CONFLICT for the lead", text)
        self.assertIn("keeps both sides' lines, each line once, base side first", text)
        self.assertNotIn("any file", text)
        self.assertIn("reports CONFLICT except add/add on `__init__.py`, merged per step 4", text)
        self.assertIn("Edit and resolve nothing except step 4's `__init__.py` case", text)

    def test_merger_marks_a_job_the_stage_already_holds(self):
        text = read(os.path.join(AGENTS, "merger.md"))
        self.assertIn("A job the stage already holds, not re-merged: run `wt.py mark-merged`", text)

    def test_architect_estimate_recount_merge_conventions_and_docs_rules(self):
        text = read(os.path.join(AGENTS, "architect.md"))
        self.assertIn("Estimate before the route", text)
        self.assertIn("Re-count the tasks after every plan-fix round", text)
        self.assertIn("merge tasks instead of adding", text)
        self.assertIn("read the `## Conventions` section", text)
        self.assertIn("A docs task lists docs files only in `Predicted paths:`", text)

    def test_plan_reviewer_never_cites_bare_line_numbers(self):
        text = read(os.path.join(AGENTS, "plan-reviewer.md"))
        self.assertIn("Never cite a bare line number of a plan or task file as proof", text)

    def test_long_bullet_count_counts_only_long_bullets_before_caveman(self):
        long_bullet = "- " + "x" * 498
        self.assertEqual(len(long_bullet), 500)
        text = "\n".join([long_bullet, "- short", "x" * 500, CAVEMAN_BEGIN, "- " + "y" * 500])
        self.assertEqual(long_bullet_count(text), 1)

    def test_long_bullets_stay_under_per_agent_ceilings(self):
        for rel, ceiling in LONG_BULLET_CEILINGS.items():
            text = read(os.path.join(AGENTS, *rel.split("/")))
            count = long_bullet_count(text)
            self.assertLessEqual(count, ceiling, f"{rel}: {count} long bullets > ceiling {ceiling}")


class FreshnessAuditorAgent(unittest.TestCase):
    def test_freshness_auditor_is_read_only_haiku(self):
        text = read(os.path.join(AGENTS, "freshness-auditor.md"))
        front = text.split("---", 2)[1]
        self.assertIn("model: haiku", front)
        self.assertIn("effort: low", front)
        tools = next(ln for ln in front.splitlines() if ln.startswith("tools:"))
        self.assertNotIn("Edit", tools)  # its Write reaches its own report only (test_report_guard)
        self.assertIn("VERDICT: CLEAN", text)
        self.assertIn("VERDICT: FIXES", text)


if __name__ == "__main__":
    unittest.main()
