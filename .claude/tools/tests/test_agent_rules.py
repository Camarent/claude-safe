"""Agent files stay under their recorded size caps; gate-rule keywords survive the split into <agent>/rare-rules.md."""

import glob
import os
import tempfile
import unittest

AGENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "agents")

# Recorded caps in bytes: the split files hold the rarely used rules, the main files stay small.
# architect.md: 27000 (was 26000) because task-8 moved four always-read brief rules into it; they must sit in the main file, not rare-rules.md.
# dev.md: 13700 (was 13500) and reviewer.md: 12300 (was 12200) because task-3 added the Bash rules line to both (and the CCN and tooling-BLOCKED lines to dev.md); they must sit in the main files, not rare-rules.md.
# dev.md: 14600 (was 13700) and reviewer.md: 13300 (was 12300) because task-8 put the E1-E4 escalation rules in both main files: test_escalation_docs.py requires them word for word in each doc, so they cannot move to rare-rules.md.
# dev.md: 15100 (was 14600) and reviewer.md: 13700 (was 13300) because the five denial brief rules (cd_git, qrun, segments, sed, guard) sit in both main files: test_escalation_docs.py requires them word for word in each doc, so they cannot move to rare-rules.md.
# reviewer.md: 13900 (was 13700) because task-14 item docs added the follow-up rules to reviewer.md too (13842 bytes); test_escalation_docs.py requires them word for word in each doc.
# architect.md: 27400 (was 27000) because the UI job rule bullet (glossary, sign-off, prototype) is always-read planning guidance; it sits in the main file, not rare-rules.md.
# architect.md: 27700 (was 27400) because the three plan-check rules (qrun-op, pins, docs-count) are always-read planning guidance; they sit in the main file, not rare-rules.md.
# architect.md: 28000 (was 27700) because task-8 replaced the .work output bullet with the output-path rule and added the research and ops-input bullets; they are always-read planning guidance, so they sit in the main file, not rare-rules.md.
# architect.md: 28600 (was 28000) because task-10 added the research trigger table; always-read planning guidance, so it sits in the main file, not rare-rules.md.
# architect.md: 28800 (was 28600) because the wiring bullet (every new module mounted from the real entry, reach proof) is always-read planning guidance; it sits in the main file, not rare-rules.md.
# dev.md: 15300 (was 15100) because task-14 item docs added the follow-up rules to dev.md that test_escalation_docs.py requires word for word.
# dev.md: 15700 (was 15300) because task-23 put the never-run-a-full-gate rule and the timed-out-call-is-DONE rule in the dev Bash rules line; the dev must read them in the main file.
# dev.md: 16000 (was 15700) because task-5 added the affected-tests-are-a-hint rule to dev.md (15960 bytes); the dev must read it in the main file, not rare-rules.md.
# architect.md: 29000 (was 28800) because pipeline-backlog-3 item 10 made the docs-shared rule name only docs a task writes (28972 bytes); always-read planning guidance, so it sits in the main file.
# dev.md: 16300 (was 16000) because pipeline-backlog-3 added the format-before-report and affected-tests rules to dev.md (16238 bytes); the dev must read them in the main file.
# dev.md: 16450 (was 16300) because task-6 added the mutation-name rule to dev.md (the Done-line and test-file trigger); the dev must read it in the main file.
# dev.md: 16600 (was 16450) because the report template's mutation placeholder line (16531 bytes) must be read in the main file, next to the mutation rule.
# dev.md: 16800 (was 16600) because the Report format block with its mutation line (16774 bytes) is the template the dev fills in; it must sit in the main file.
# reviewer.md: 14100 (was 13900) because task-7 added the mutation-FAIL rule (exact command and mutated line, clean-tree rerun) to reviewer.md; the reviewer must read it in the main file.
# reviewer.md: 14200 (was 14100) because the docs-redesign task-11 Docs line (devs and reviewers never edit docs, cite by symbol) is always-read guidance; it sits in the main file.
CAPS = {"architect.md": 29000, "dev.md": 16800, "reviewer.md": 14200}

# Gate-rule keywords that existed in the agent files before the split.
KEYWORDS = ("ccn", "mutation check", "PLAN GAP", "Predicted paths", "VERDICT")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def agent_text(name):
    """The agent file plus its split files (<agents>/<name>/*.md)."""
    stem = os.path.splitext(name)[0]
    parts = [read(os.path.join(AGENTS, name))]
    for path in sorted(glob.glob(os.path.join(AGENTS, stem, "*.md"))):
        parts.append(read(path))
    return "\n".join(parts)


def over_cap_message(caps, agents_dir):
    """One line per agent file over its cap in caps (name, size, cap); empty when all fit."""
    lines = []
    for name, cap in caps.items():
        size = os.path.getsize(os.path.join(agents_dir, name))
        if size > cap:
            lines.append(f"{name}: {size} bytes > cap {cap}")
    return "\n".join(lines)


class AgentRules(unittest.TestCase):
    def test_agent_files_under_recorded_size_caps(self):
        msg = over_cap_message(CAPS, AGENTS)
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

    def test_gate_keywords_survive_the_split(self):
        text = "\n".join(agent_text(name) for name in CAPS)
        for word in KEYWORDS:
            self.assertTrue(word in text, f"keyword missing: {word}")

    def test_dev_batches_reads_and_runs_the_test_per_batch(self):
        text = read(os.path.join(AGENTS, "dev.md"))
        self.assertIn("in one Bash call", text)
        self.assertIn("once per edit batch", text)

    def test_dev_names_the_mutation_in_the_report(self):
        text = read(os.path.join(AGENTS, "dev.md"))
        self.assertIn("name the mutation in the report as `mutation: <what was changed>`", text)
        block = text[text.index("Report format (") :]
        self.assertIn("mutation: <what was changed, or none>", block)

    def test_dev_never_runs_the_full_check_all(self):
        text = read(os.path.join(AGENTS, "dev", "rare-rules.md"))
        self.assertIn("a dev never runs the full", text)
        self.assertIn("check-all.sh", text)

    def test_architect_measure_needs_and_test_wrap_rules(self):
        text = read(os.path.join(AGENTS, "architect", "rare-rules.md"))
        self.assertIn('never requires "no driver running"', text)
        self.assertIn("Needs: <path> :: <literal>", text)
        self.assertIn("plan-gap: check", text)
        self.assertIn("`test_wrap` wrapper", text)

    def test_reviewer_pass_report_is_counts_only(self):
        text = read(os.path.join(AGENTS, "reviewer.md"))
        self.assertIn("PASS: report only the verdict, the counts line", text)
        self.assertIn("FAIL: keep every wrong item with its quote", text)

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


class FreshnessAuditorAgent(unittest.TestCase):
    def test_freshness_auditor_is_read_only_haiku(self):
        text = read(os.path.join(AGENTS, "freshness-auditor.md"))
        front = text.split("---", 2)[1]
        self.assertIn("model: haiku", front)
        self.assertIn("effort: low", front)
        tools = next(ln for ln in front.splitlines() if ln.startswith("tools:"))
        self.assertNotIn("Edit", tools)
        self.assertNotIn("Write", tools)
        self.assertIn("VERDICT: CLEAN", text)
        self.assertIn("VERDICT: FIXES", text)


if __name__ == "__main__":
    unittest.main()
