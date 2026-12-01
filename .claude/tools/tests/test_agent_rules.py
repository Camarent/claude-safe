"""Agent files stay under their recorded size caps; gate-rule keywords survive the split into <agent>/rare-rules.md."""

import glob
import os
import tempfile
import unittest

AGENTS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "agents")

# One <agent>.cap per agent file in agent_caps/: the first non-comment line is its byte cap;
# the # lines keep the history of each raised cap.
CAP_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "agent_caps")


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

    def test_gate_keywords_survive_the_split(self):
        text = "\n".join(agent_text(name) for name in agent_caps())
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

    def test_reviewer_stops_edge_case_loop_after_two_rounds(self):
        text = read(os.path.join(AGENTS, "reviewer.md"))
        self.assertIn("stops after two rounds of edge cases", text)
        self.assertIn("do not start round three", text)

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
