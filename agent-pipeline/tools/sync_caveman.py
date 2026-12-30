#!/usr/bin/env python3
"""Copy the body of skills/caveman/SKILL.md into every agent except SKIP (between the caveman markers).
   python3 sync_caveman.py          # rewrite agents/*.md
   python3 sync_caveman.py --check  # write nothing; exit 1 and list the agents that are out of date
Agent frontmatter `skills:` does not preload skills here, so the text is inlined; edit the skill, then run this."""

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKIP = {"docs-writer", "publisher"}  # their output is text a person reads or ships
B, E = "<!-- caveman:begin -->", "<!-- caveman:end -->"
# chat-only parts are dead weight for subagents: keep Rules 1-7 and the "When to break" exceptions (upstream: security, irreversible, confusion get full sentences)
DROP = ("## Persistence", "## Why", "### 8.", "### 9.", "## Pre-send check")
GUARD = (
    "Style: your own prose and your reply use the terse voice below. Code, paths, commands, numbers, `path:line` cites and everything "
    "you write into files stay exact; only filler dies. Markers like `ESCALATE:` keep their exact form."
)


def skill_block() -> str:
    """-> the text between the caveman markers of an agent file, made from the skill."""
    skill = Path(f"{ROOT}/skills/caveman/SKILL.md").read_text(encoding="utf-8").split("\n---\n", 1)[1].strip()
    skill = re.sub(r"<!--.*?-->\n?", "", skill, flags=re.S)
    parts = re.split(r"\n(?=##+ )", skill)
    skill = "\n".join(x for x in parts if not x.startswith(DROP)).strip()
    return f"{B}\n{GUARD}\n\n{skill}\n{E}"


def with_block(text: str, block: str) -> str:
    """-> the agent file TEXT holding BLOCK between its markers (added at the end when it has none)."""
    text = re.sub(r"\nskills:\n  - caveman", "", text, count=1)
    text = re.sub(r"\n*Style: terse caveman voice.*?\n", "\n", text, count=1)
    if B in text:
        return re.sub(re.escape(B) + r".*?" + re.escape(E), lambda m: block, text, flags=re.S)
    return text.rstrip("\n") + "\n\n" + block + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Copy the body of the caveman skill into every agent file, between its markers.", allow_abbrev=False)
    ap.add_argument("--check", action="store_true", help="write nothing; exit 1 and list the agents that are out of date")
    check = ap.parse_args(argv).check  # --help and an unknown option end here, before any file is read or written
    block, stale = skill_block(), []
    for a in sorted(f[:-3] for f in os.listdir(f"{ROOT}/agents") if f.endswith(".md") and f[:-3] not in SKIP):
        p = Path(f"{ROOT}/agents/{a}.md")
        old = p.read_text(encoding="utf-8")
        new = with_block(old, block)
        if check:
            stale += [a] if new != old else []
            continue
        tmp = Path(f"{p}.tmp")
        tmp.write_text(new, encoding="utf-8")
        os.replace(tmp, p)  # replace, not rewrite: some files are root-owned from container edits
        print(a, len(new.split()), "words")
    if stale:
        print("out of date (run sync_caveman.py): " + ", ".join(stale))
    return int(bool(stale))


if __name__ == "__main__":
    sys.exit(main())
