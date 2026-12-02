"""CLAUDE.md is one rule file: the installed copy matches the source, the caveman include resolves,
and no 80+ char rule line is duplicated across agent files or across ORCHESTRATOR.md and practices."""

import glob
import os
import re
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
CLAUDE_DIR = os.path.join(REPO, ".claude")
INSTALLER = os.path.join(REPO, "scripts", "install-claude-config.sh")

MIN_LEN = 80
INSTALL_TIMEOUT = 120  # seconds: one installer run into a temp HOME
CAVEMAN_BLOCK = re.compile(r"<!-- caveman:begin -->.*?<!-- caveman:end -->", re.S)
EXCLUDE_LINE = re.compile(r"^CLAUDE_CONFIG_EXCLUDE=\((.*)\)\s*$", re.M)

# Long lines shared by design: each agent file is a self-contained prompt that reads no other rule file.
# Each entry names the agents that carry it.
ALLOWED = {
    # the no-line-number cite rule, repeated by the three doc-reading agents
    "- Cite config and doc files by symbol or heading, never `file:line`; code files keep `file:line`.",
    # the re-run findings rule, repeated by docs-writer and freshness-auditor
    "- On a re-run, report in the main section only findings in files the fix commits touched; findings in other files go in a separate non-blocking section, the Older findings section headed exactly `## Older tracked files (not blocking)`.",
    # the code-navigation line, repeated by the read-only agents
    'Code navigation: `lp nav def|refs|hover FILE SYMBOL`, `lp nav outline FILE`, `lp nav symbols NAME` (exact, no model) and `lp find "question"` (fuzzy; cited file:line or IDK) before grep or whole-file reads. IDK means say IDK; do not scatter greps. Details: /root/.claude/practices/code-nav.md.',
    # short code-navigation line, repeated by the auditor and web agents
    'Code navigation: `lp nav` and `lp find "question"` before grep or whole-file reads (IDK: say so; details: /root/.claude/practices/code-nav.md).',
    # the context-files line, repeated by arch-auditor and sec-auditor
    "Context files (by script): `.work/<stage>/audits/audit-context.md` (what changed), `.work/<stage>/plan-context.md` and `.work/<stage>/audits/plan-vs-changes.md` when present. Read them first; `text hits` are an unverified word search.",
    # the cs-qrun rule, repeated by docs-writer and ux-reviewer
    "Every test/build/check command is run as `cs-qrun -- <command>`; never `| tail`/`| head`; exit 3 = skipped or empty = not green.",
    # the report-write fallback, repeated by reviewer and tester
    "If the report file cannot be written, put the full report in the reply text instead (orch.py saves it when the file is missing).",
    # the short locating-code line, repeated by the read-only and web agents
    'Locating code: use `lp nav def|refs|outline FILE SYMBOL` or `lp find "question"` before grep.',
    # the auditor remit line, repeated by arch-auditor and sec-auditor
    "Remit: your Check items and the brief's Acceptance items only. Raise nothing outside it (no blocker, should-fix or nit), even when seen.",
    # the cs-qrun rule in short form, repeated by arch-auditor and sec-auditor
    "Run every test/build/check as `cs-qrun -- <command>`; never `| tail`/`| head`; exit 3 = skipped or empty = not green.",
    # the temp-file rule, repeated by every agent file
    "Temp files: only under the scratchpad directory named in your brief, never /tmp or another session's temp folder.",
    # the cs-qrun rule for test runs, repeated by publisher and researcher
    "Tests: run every test/build/check command as `cs-qrun -- <command>`; never `| tail`/`| head` on tests.",
}
# E1-E4 escalation lines are not in ALLOWED: they are checked as an exact mirror by test_escalation_docs.py.
# They are excluded from the orchestrator-vs-practices check below through ESCALATION_PREFIXES.
ESCALATION_PREFIXES = ("1. E1:", "2. E2:", "3. E3:", "4. E4:")


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def normalize(line):
    return " ".join(line.split())


def rule_lines(path):
    """Normalized 80+ char lines of one file, caveman block removed."""
    text = CAVEMAN_BLOCK.sub("", read(path))
    return {normalize(line) for line in text.splitlines() if len(normalize(line)) >= MIN_LEN}


def duplicate_rule_lines(paths):
    """Normalized 80+ char lines that occur in two or more of paths (caveman block excluded)."""
    seen: dict[str, int] = {}
    for path in paths:
        for line in rule_lines(path):
            seen[line] = seen.get(line, 0) + 1
    return sorted(line for line, count in seen.items() if count >= 2)


def exclude_tokens(installer_text):
    """Tokens of the CLAUDE_CONFIG_EXCLUDE line of the installer script."""
    m = EXCLUDE_LINE.search(installer_text)
    return m.group(1).split() if m else []


class ClaudeMdSync(unittest.TestCase):
    def test_caveman_include_resolves(self):
        text = read(os.path.join(CLAUDE_DIR, "CLAUDE.md"))
        includes = re.findall(r"^@(\S+)\s*$", text, re.M)
        self.assertTrue(includes, "no @include line in .claude/CLAUDE.md")
        for inc in includes:
            self.assertTrue(
                os.path.isfile(os.path.join(CLAUDE_DIR, inc)),
                f"@{inc} does not resolve relative to .claude/",
            )

    def test_installer_does_not_exclude_rule_files(self):
        tokens = exclude_tokens(read(INSTALLER))
        self.assertTrue(tokens, "CLAUDE_CONFIG_EXCLUDE line not found in installer")
        for name in ("CLAUDE.md", "ORCHESTRATOR.md", "agents", "skills"):
            hits = [t for t in tokens if name in t]
            self.assertFalse(hits, f"installer excludes {name}: {hits}")

    def test_installed_claude_md_matches_source(self):
        # the installer runs against a temp HOME: the real ~/.claude/CLAUDE.md is never read or written by this test
        with tempfile.TemporaryDirectory() as home:
            env = {**os.environ, "HOME": home}
            proc = subprocess.run(["bash", INSTALLER], env=env, capture_output=True, text=True, timeout=INSTALL_TIMEOUT, check=False)
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            installed = os.path.join(home, ".claude", "CLAUDE.md")
            self.assertTrue(installed.startswith(home + os.sep), f"{installed} is outside the temp HOME {home}")
            self.assertTrue(os.path.isfile(installed), f"installer did not copy CLAUDE.md into {home}")
            self.assertEqual(read(installed), read(os.path.join(CLAUDE_DIR, "CLAUDE.md")))

    def test_no_duplicate_rule_line_across_agents(self):
        paths = sorted(glob.glob(os.path.join(CLAUDE_DIR, "agents", "*.md")))
        self.assertTrue(paths)
        dups = [line for line in duplicate_rule_lines(paths) if line not in ALLOWED]
        self.assertFalse(dups, "\n".join(dups))

    def test_no_duplicate_rule_line_orchestrator_vs_practices(self):
        orch = os.path.join(CLAUDE_DIR, "ORCHESTRATOR.md")
        for practice in sorted(glob.glob(os.path.join(CLAUDE_DIR, "practices", "*.md"))):
            dups = [line for line in duplicate_rule_lines([orch, practice]) if line not in ALLOWED and not line.startswith(ESCALATION_PREFIXES)]
            self.assertFalse(dups, f"{os.path.basename(practice)}:\n" + "\n".join(dups))

    def test_duplicate_helper_finds_shared_long_line(self):
        shared = "x" * 10 + " shared rule line that is long enough to count as a duplicate rule in the helper check"
        self.assertGreaterEqual(len(shared), MIN_LEN)
        with tempfile.TemporaryDirectory() as tmp:
            a = os.path.join(tmp, "a.md")
            b = os.path.join(tmp, "b.md")
            with open(a, "w", encoding="utf-8") as f:
                f.write("intro\n" + shared + "\n")
            with open(b, "w", encoding="utf-8") as f:
                f.write(shared + "\nother\n")
            self.assertEqual(duplicate_rule_lines([a, b]), [normalize(shared)])

    def test_duplicate_helper_ignores_caveman_only_overlap(self):
        block = "<!-- caveman:begin -->\n" + "c" * 90 + "\n<!-- caveman:end -->"
        with tempfile.TemporaryDirectory() as tmp:
            a = os.path.join(tmp, "a.md")
            b = os.path.join(tmp, "b.md")
            with open(a, "w", encoding="utf-8") as f:
                f.write("own text\n" + block + "\n")
            with open(b, "w", encoding="utf-8") as f:
                f.write("other text\n" + block + "\n")
            self.assertEqual(duplicate_rule_lines([a, b]), [])


if __name__ == "__main__":
    unittest.main()
