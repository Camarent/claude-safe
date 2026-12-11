#!/usr/bin/env python3
"""Validate the planner-rules inventory report against the repo tree.

    python3 -I agent-pipeline/tools/tests/validate_inventory.py [REPORT]

Default REPORT: docs/inventory/planner-rules-inventory.md under the repo root found by walking up.
Checks: every required `## ` section is present; the Files table has a row for each .md under
agent-pipeline/agents, agent-pipeline/practices, agent-pipeline/skills and agent-pipeline/commands, and each row's bytes equal
the file size; the Prepare-repo gaps table has a row for each candidate (a) to (m).
Self-check: the report with one Files row removed, with one candidate row removed, and the report
without the Load map heading must each fail. Exit 0 when valid, 1 when not. Stdlib only (run with -I)."""

import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pipeline.configuration.pipeline_src import pipeline_src_dir

REQUIRED_SECTIONS = (
    "Files",
    "Load map",
    "Duplicates",
    "Enforced by script",
    "Incident text",
    "Dead refs",
    "Contradictions",
    "Global sync",
    "Prepare-repo gaps",
    "Totals",
)
MD_DIRS = ("agents", "practices", "skills", "commands")
CANDIDATES = "abcdefghijklm"
REPORT_REL = os.path.join("docs", "inventory", "planner-rules-inventory.md")
CLAUDE_PREFIX = ".claude/"
CANDIDATE_RE = re.compile(r"\(([a-z])\)")


def find_root(start=None):
    """Nearest ancestor of start (default: this script's dir) holding .git (dir or file); else None."""
    cur = os.path.abspath(start or os.path.dirname(os.path.abspath(__file__)))
    while True:
        if os.path.exists(os.path.join(cur, ".git")):
            return cur
        up = os.path.dirname(cur)
        if up == cur:
            return None
        cur = up


def sections(text):
    """-> {heading text: body lines} for every `## ` heading."""
    out: dict[str, list[str]] = {}
    name = None
    for line in text.splitlines():
        if line.startswith("## "):
            name = line[3:]
            out[name] = []
        elif name is not None:
            out[name].append(line)
    return out


def lookup(secs, name):
    """Body lines of the section named `name` (exact, or with a suffix such as ` (partial)`); else None."""
    for key, lines in secs.items():
        if key == name or key.startswith(name + " "):
            return lines
    return None


def table_rows(lines):
    """Cells of each data row of the markdown tables in lines; header and separator rows dropped."""
    rows = []
    for line in lines:
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        first = cells[0]
        if first in ("path", "Cand") or set(first) <= set("-: "):
            continue
        rows.append(cells)
    return rows


def walk_md(root):
    """Repo-relative, slash-separated paths of every .md under the MD_DIRS of .claude/."""
    found = []
    for sub in MD_DIRS:
        base = os.path.join(pipeline_src_dir(Path(root)), sub)
        for dirpath, _, files in os.walk(base):
            for name in files:
                if name.endswith(".md"):
                    rel = os.path.relpath(os.path.join(dirpath, name), root)
                    found.append(rel.replace(os.sep, "/"))
    return sorted(found)


def check_files(lines, root, errors):
    """Files table: each repo row names a real file with the right byte count; each walked .md has a row."""
    listed = set()
    for cells in table_rows(lines):
        path = cells[0]
        if not path.startswith(CLAUDE_PREFIX):
            continue  # rows outside the repo (user-level files) are not walked
        listed.add(path)
        full = os.path.join(root, path)
        if not os.path.isfile(full):
            errors.append(f"Files row names a missing file: {path}")
            continue
        size = os.path.getsize(full)
        if len(cells) < 2 or not cells[1].isdigit():
            errors.append(f"Files row has no byte count: {path}")
        elif int(cells[1]) != size:
            errors.append(f"bytes differ for {path}: row {cells[1]}, file {size}")
    for rel in walk_md(root):
        if rel not in listed:
            errors.append(f"no Files row for: {rel}")


def check_candidates(lines, errors):
    """Prepare-repo gaps table: one row per candidate letter (a) to (m)."""
    seen = set()
    for cells in table_rows(lines):
        match = CANDIDATE_RE.match(cells[0])
        if match:
            seen.add(match.group(1))
    for letter in CANDIDATES:
        if letter not in seen:
            errors.append(f"Prepare-repo gaps: no row for candidate ({letter})")


def validate(text, root):
    """-> list of error strings; empty when the report passes every check."""
    errors = []
    secs = sections(text)
    for name in REQUIRED_SECTIONS:
        if lookup(secs, name) is None:
            errors.append(f"missing section: ## {name}")
    files = lookup(secs, "Files")
    if files is not None:
        check_files(files, root, errors)
    gaps = lookup(secs, "Prepare-repo gaps")
    if gaps is not None:
        check_candidates(gaps, errors)
    return errors


def validate_path(path, root):
    """-> errors for the report file at path; a missing file is an error."""
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError as exc:
        return [f"cannot read report {path}: {exc.strerror}"]
    return validate(text, root)


def mutants(text):
    """-> [(label, text)] copies of text that must each fail validation."""
    lines = text.splitlines(keepends=True)
    out = []
    row = next((i for i, line in enumerate(lines) if line.startswith("| .claude/")), None)
    if row is not None:
        out.append(("drop-files-row", "".join(lines[:row] + lines[row + 1 :])))
        parts = lines[row].split("|")
        parts[2] = f" {int(parts[2].strip()) + 1} "  # cells[1] is parts[2]: the byte count
        out.append(("bytes-off-by-one", "".join([*lines[:row], "|".join(parts), *lines[row + 1 :]])))
    cand = next((i for i, line in enumerate(lines) if line.startswith("| (")), None)
    if cand is not None:
        out.append(("drop-candidate-row", "".join(lines[:cand] + lines[cand + 1 :])))
    out.append(("drop-load-map", "".join(line for line in lines if not line.startswith("## Load map"))))
    return out


def main(argv):
    root = find_root()
    if root is None:
        print("FAIL no repo root (.git) above this script", file=sys.stderr)
        return 1
    report = argv[1] if len(argv) > 1 else os.path.join(root, REPORT_REL)
    errors = validate_path(report, root)
    if errors:
        for err in errors:
            print(f"FAIL {err}", file=sys.stderr)
        return 1
    with open(report, encoding="utf-8") as fh:
        text = fh.read()
    with tempfile.TemporaryDirectory() as tmp:
        for label, mutant in mutants(text):
            copy = os.path.join(tmp, label + ".md")
            with open(copy, "w", encoding="utf-8") as fh:
                fh.write(mutant)
            if not validate_path(copy, root):
                print(f"FAIL mutant not rejected: {label}", file=sys.stderr)
                return 1
    print(f"OK {report}: valid; mutants rejected")
    return 0


class SelftestTest(unittest.TestCase):
    """Runs the mutant self-check under unittest so the ptest runner counts it."""

    def setUp(self):
        root = find_root()
        if root is None:
            self.fail("no repo root (.git) above this script")
        self.root = root
        with open(os.path.join(root, REPORT_REL), encoding="utf-8") as fh:
            self.text = fh.read()

    def test_every_mutant_is_rejected(self):
        mutant_list = mutants(self.text)
        self.assertTrue(mutant_list)
        for label, mutant in mutant_list:
            with self.subTest(mutant=label):
                self.assertTrue(validate(mutant, self.root), f"mutant not rejected: {label}")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
