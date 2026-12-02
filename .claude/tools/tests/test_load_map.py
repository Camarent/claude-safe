"""Per-agent load map: cited practices exist and match the expected set; rare-rules files are linked by their agent; the role briefs carry the always-loaded Bash and code-nav rules."""

import glob
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline import briefs

HERE = os.path.dirname(os.path.abspath(__file__))
CLAUDE_DIR = os.path.normpath(os.path.join(HERE, "..", ".."))
AGENTS = os.path.join(CLAUDE_DIR, "agents")
PRACTICES = os.path.join(CLAUDE_DIR, "practices")

PRACTICE_CITE = re.compile(r"practices/([A-Za-z0-9_-]+)\.md")

# Practices each agent may cite (stems, no .md), from docs/inventory/planner-rules-inventory.md.
EXPECTED = {
    "architect": {"code-nav", "audits", "planning", "bash", "gate-selection", "coverage"},
    "arch-auditor": {"code-nav", "coverage", "audits"},
    "sec-auditor": {"code-nav", "audits"},
    "dev": {"code-nav", "bash"},
    "reviewer": {"code-nav", "bash"},
    "scout": {"code-nav", "bash"},
    "tester": {"code-nav", "bash"},
    "freshness-auditor": {"code-nav"},
    "plan-reviewer": {"code-nav"},
}

# Agents whose always-loaded practices must also appear in the role brief text.
ALWAYS_LOADED_AGENTS = ("dev", "reviewer", "scout", "tester")
ALWAYS_LOADED = ("code-nav", "bash")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def cited_practices(text):
    """Practice stems (no .md) named by the literal practices/NAME.md in text."""
    return sorted(set(PRACTICE_CITE.findall(text)))


def agent_files():
    """Every agent markdown file, rare-rules included."""
    return sorted(glob.glob(os.path.join(AGENTS, "**", "*.md"), recursive=True))


def owner_agent(path):
    """The agent file name (<stem>.md) that a file under agents/ belongs to."""
    rel = os.path.relpath(path, AGENTS)
    head = rel.split(os.sep)[0]
    return head if head.endswith(".md") else head + ".md"


class LoadMapTest(unittest.TestCase):
    def test_cited_practices_exist(self):
        """C1: every practices/NAME.md cited by an agent file exists under practices/."""
        missing = []
        for path in agent_files():
            for stem in cited_practices(read(path)):
                if not os.path.isfile(os.path.join(PRACTICES, stem + ".md")):
                    missing.append(f"{owner_agent(path)} ({os.path.basename(path)}) cites missing practice {stem}.md")
        self.assertEqual(missing, [], "\n".join(missing))

    def test_rare_rules_linked_and_smaller(self):
        """C2: each agents/<stem>/rare-rules.md is cited by <stem>.md on a 'when' line and is smaller than it."""
        problems = []
        for rare in sorted(glob.glob(os.path.join(AGENTS, "*", "rare-rules.md"))):
            stem = os.path.basename(os.path.dirname(rare))
            parent = os.path.join(AGENTS, stem + ".md")
            if not os.path.isfile(parent):
                problems.append(f"{stem}/rare-rules.md has no parent agent file {stem}.md")
                continue
            link = f"{stem}/rare-rules.md"
            cited = [line for line in read(parent).splitlines() if link in line and "when" in line]
            if not cited:
                problems.append(f"{stem}.md does not cite {link} with a 'when' trigger on the same line")
            if os.path.getsize(rare) >= os.path.getsize(parent):
                problems.append(f"{stem}/rare-rules.md is not smaller than {stem}.md")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_expected_practice_sets(self):
        """C3: each agent cites only the practices EXPECTED for it."""
        problems = []
        for path in agent_files():
            agent = owner_agent(path)
            stem = agent[: -len(".md")]
            allowed = EXPECTED.get(stem)
            for practice in cited_practices(read(path)):
                if allowed is None:
                    problems.append(f"{agent} cites practice {practice} but has no EXPECTED entry")
                elif practice not in allowed:
                    problems.append(f"{agent} cites practice {practice} not in EXPECTED")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_always_loaded_practices_named(self):
        """C4: dev, reviewer, scout and tester each name code-nav.md and bash.md."""
        problems = []
        for stem in ALWAYS_LOADED_AGENTS:
            agent = stem + ".md"
            cited = set(cited_practices(read(os.path.join(AGENTS, agent))))
            for practice in ALWAYS_LOADED:
                if practice not in cited:
                    problems.append(f"{agent} does not name practices/{practice}.md")
        self.assertEqual(problems, [], "\n".join(problems))

    def test_brief_carries_always_loaded_practices(self):
        """C5: the role brief text (NAV and BASH_NOTE) names each always-loaded practice."""
        brief_text = briefs.NAV + briefs.BASH_NOTE
        problems = []
        for stem in ALWAYS_LOADED_AGENTS:
            for practice in ALWAYS_LOADED:
                if f"{practice}.md" not in brief_text:
                    problems.append(f"brief text for {stem} lacks {practice}.md")
        self.assertEqual(sorted(set(problems)), [], "\n".join(sorted(set(problems))))

    def test_mutation_cited_practice_is_found(self):
        """C6: a temp agent text citing practices/nope.md is reported by the helper; nothing is skipped."""
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "mutant.md")
            with open(path, "w", encoding="utf-8") as f:
                f.write("Read practices/nope.md when needed.\n")
            self.assertEqual(cited_practices(read(path)), ["nope"])


if __name__ == "__main__":
    unittest.main()
