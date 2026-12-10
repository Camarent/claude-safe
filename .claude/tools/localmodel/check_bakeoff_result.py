#!/usr/bin/env python3
"""check_bakeoff_result: check the Large 4 validation report (one-model table).

  check_bakeoff_result.py REPORT.md

The report holds one results table. Every row names the model and the model must be mistral-large-4-0 (the only model in this table). Required columns: run, model, gate pass, tokens, cost, time, steps, denied, failed, files_read, cause. A cell may read "not measured"; an empty cell fails.
The report must state that this task made no real model call (`Real model calls in this task: none`) and must not claim a live run.
Exit 0 when the report passes, 1 with one line per problem otherwise.
"""

import argparse
import sys
from pathlib import Path

MODEL = "mistral-large-4-0"
REQUIRED_COLUMNS = ["run", "model", "gate pass", "tokens", "cost", "time", "steps", "denied", "failed", "files_read", "cause"]
NO_CALL_LINE = "Real model calls in this task: none"
LIVE_CLAIMS = ["Real model calls in this task: yes", "source: live"]


def table_rows(text: str) -> tuple[list[str], list[list[str]]]:
    """Return (header cells, body rows) of the first markdown table in text."""
    lines = [ln.strip() for ln in text.splitlines()]
    for i, ln in enumerate(lines):
        if ln.startswith("|") and i + 1 < len(lines) and set(lines[i + 1]) <= set("|-: ") and lines[i + 1].startswith("|"):
            header = [c.strip().lower() for c in ln.strip("|").split("|")]
            rows: list[list[str]] = []
            for body in lines[i + 2 :]:
                if not body.startswith("|"):
                    break
                rows.append([c.strip() for c in body.strip("|").split("|")])
            return header, rows
    return [], []


def row_problems(n: int, header: list[str], row: list[str]) -> list[str]:
    """Return the problems of one body row whose cell count matches the header."""
    problems: list[str] = []
    cells = dict(zip(header, row, strict=True))
    for col in REQUIRED_COLUMNS:
        if not cells[col]:
            problems.append(f"row {n}: empty cell in column {col}")
    if cells["model"] != MODEL:
        problems.append(f"row {n}: model must be {MODEL}, got {cells['model']!r}")
    return problems


def check(text: str) -> list[str]:
    problems: list[str] = []
    header, rows = table_rows(text)
    if not header:
        return ["no results table found"]
    for col in REQUIRED_COLUMNS:
        if col not in header:
            problems.append(f"missing required column: {col}")
    if problems:
        return problems
    if not rows:
        problems.append("results table has no rows")
    for n, row in enumerate(rows, start=1):
        if len(row) != len(header):
            problems.append(f"row {n}: {len(row)} cells, header has {len(header)}")
            continue
        problems.extend(row_problems(n, header, row))
    if NO_CALL_LINE not in text:
        problems.append(f"missing statement: {NO_CALL_LINE!r}")
    for claim in LIVE_CLAIMS:
        if claim in text and claim != NO_CALL_LINE:
            problems.append(f"report claims a live run: {claim!r}")
    return problems


def main() -> int:
    ap = argparse.ArgumentParser(description="Check the Large 4 validation report (one-model table).")
    ap.add_argument("report", type=Path)
    args = ap.parse_args()
    problems = check(args.report.read_text(encoding="utf-8"))
    for p in problems:
        print(p, file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
