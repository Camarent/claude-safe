#!/usr/bin/env python3
"""vibe_bakeoff: run the candidate models of a trial doc through a vibe command on fixed cases.

  vibe_bakeoff.py --doc DOC [--repo REPO] [--vibe CMD] [--slow SECONDS]

Candidates: the backticked model ids on the doc line that names them (CANDIDATE_LINE); ids elsewhere in the doc are never invoked.
A candidate named on a line marked `DROPPED:` (not `none`) is skipped and never invoked.
Per model and case it records gate pass, reviewer verdict, tokens, cost (priced from the token counts), time, steps, denied or failed tool calls and files read.
A failed or slow run gets a cause from the journal: `setup` (denied call, command not run, missing file or rule, wrong working directory) or `model`.
It starts vibe without a sandbox, so it refuses to run beside a browser sign-in, which the models could read: it is for a host with an API key.
Timeouts, the slow threshold and the vibe command come from pipeline.configuration (VIBE_BAKEOFF_*, VIBE_CMD).
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.dirname(HERE), HERE]
# agent-pipeline/tools is on sys.path (set above): the import below must follow it
from pipeline.configuration import VIBE_BAKEOFF_PRICES, VIBE_BAKEOFF_SLOW_S, VIBE_BAKEOFF_TIMEOUT_S, VIBE_CMD
from pipeline.configuration.vibe_sign_in import SIGN_IN_UNBOXED
from pipeline.vibe_sign_in import uses_sign_in

# the doc line that names the candidate model ids; backticked ids on any other line are not candidates
CANDIDATE_LINE = "Account limits:"
VIBE_NAME = "vibe"  # the command the bake-off runs by default: its first word's basename must be this
# fixed case set: name -> prompt
CASES = (
    ("dev-tier-2", "Fix the failing check in the dev tier 2 task and report the gate result."),
    ("docs-writer", "Write the docs section for the changed module and report which files you read."),
)
# USD per 1M tokens from the doc's measured price line: (input, cached, output)
PRICES = {
    "mistral-large-4-0": (0.70, 0.07, 2.10),
    "zai-glm-5-3": (1.40, 0.14, 4.40),
    "deepseek-v4-1-flash-1017": (0.30, 0.007, 1.20),
}
ID_RE = re.compile(r"`([a-z][a-z0-9.]*-[a-z0-9.-]*[0-9][a-z0-9.-]*)`")
DROPPED_NONE_RE = re.compile(r"DROPPED:\s*none\b")
SETUP_EVENTS = ("denied_tool_call", "command_not_run", "missing_file", "missing_rule", "wrong_cwd")
RESULT_FIELDS = ("model", "case", "gate_pass", "reviewer_verdict", "tokens", "cost_usd", "seconds", "steps", "denied", "failed", "files_read", "cause")


def candidates(doc_text):
    """(runnable ids, dropped ids) from the doc. Only ids on CANDIDATE_LINE are candidates; a candidate on a `DROPPED:` line is dropped."""
    ids, dropped_lines = [], []
    for line in doc_text.splitlines():
        if CANDIDATE_LINE in line:
            for mid in ID_RE.findall(line):
                if mid not in ids:
                    ids.append(mid)
        if "DROPPED:" in line and not DROPPED_NONE_RE.search(line):
            dropped_lines.append(line)
    dropped = {mid for line in dropped_lines for mid in ID_RE.findall(line) if mid in ids}
    return [m for m in ids if m not in dropped], sorted(dropped)


def cost_usd(model, usage):
    """Price from token counts; a model without a measured price costs 0.0 and is reported as such."""
    price = next((row[1:] for row in VIBE_BAKEOFF_PRICES if row[0] == model), None)
    if not price:
        return 0.0
    cached = usage.get("cached_tokens", 0)
    fresh = max(usage.get("input_tokens", 0) - cached, 0)
    p_in, p_cached, p_out = price
    return round((fresh * p_in + cached * p_cached + usage.get("output_tokens", 0) * p_out) / 1_000_000, 6)


def classify(events, failed, seconds, slow_s=None):
    """`setup` when the journal shows an environment cause; `model` for a model-side failure or slowness; None for a clean run."""
    if slow_s is None:
        slow_s = VIBE_BAKEOFF_SLOW_S
    if not failed and seconds <= slow_s:
        return None
    if any(e.get("event") in SETUP_EVENTS for e in events):
        return "setup"
    return "model"


def _field(obj, key, kind):
    """-> obj[key] when it is of type kind, else an empty kind()."""
    value = obj.get(key)
    return value if isinstance(value, kind) else kind()


def read_json_object(path):
    """-> the JSON object in path; {} when the file is missing, unreadable, malformed or not an object."""
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def read_journal(outdir):
    """-> the journal events of outdir; a malformed line is skipped, a missing or unreadable journal gives []."""
    try:
        with open(os.path.join(outdir, "journal.jsonl"), encoding="utf-8") as f:
            lines = f.read().splitlines()
    except (OSError, ValueError):
        return []
    events = []
    for text in lines:
        try:
            event = json.loads(text)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(event)
    return events


def run_case(model, case_name, prompt, repo, vibe_cmd=None, slow_s=None, timeout=None):
    """One vibe run for model and case; the output dir is removed when the run ends. A malformed export counts as a failed run.
    ValueError, and no run, on a host whose Vibe is signed in by browser."""
    if uses_sign_in(os.path.expanduser("~")):
        raise ValueError(SIGN_IN_UNBOXED)
    if vibe_cmd is None:
        vibe_cmd = tuple(VIBE_CMD.split())
    if timeout is None:
        timeout = VIBE_BAKEOFF_TIMEOUT_S
    outdir = tempfile.mkdtemp(prefix="vibe-bakeoff-")
    try:
        cmd = [*vibe_cmd, "-p", prompt, "--output", "json", "--output-dir", outdir, "--model", model]
        start = time.monotonic()
        try:
            proc = subprocess.run(cmd, cwd=repo, capture_output=True, text=True, timeout=timeout, check=False)
            rc = proc.returncode
        except (OSError, subprocess.TimeoutExpired):
            rc = -1
        seconds = round(time.monotonic() - start, 3)
        export = read_json_object(os.path.join(outdir, "export.json"))
        usage = _field(export, "usage", dict)
        calls = [c for c in _field(export, "tool_calls", list) if isinstance(c, dict)]
        failed = rc != 0 or not export
        events = read_journal(outdir)
        return {
            "model": model,
            "case": case_name,
            "gate_pass": bool(export.get("gate_pass", False)),
            "reviewer_verdict": export.get("reviewer_verdict", "none"),
            "tokens": usage.get("input_tokens", 0) + usage.get("output_tokens", 0),
            "cost_usd": cost_usd(model, usage),
            "seconds": seconds,
            "steps": export.get("steps", len(calls)),
            "denied": sum(1 for c in calls if c.get("status") == "denied"),
            "failed": sum(1 for c in calls if c.get("status") == "failed"),
            "files_read": list(export.get("files_read", [])),
            "cause": classify(events, failed, seconds, slow_s),
        }
    finally:
        shutil.rmtree(outdir, ignore_errors=True)


def bakeoff(doc_text, repo, vibe_cmd=None, slow_s=None, timeout=None):
    ids, _ = candidates(doc_text)
    results = []
    for model in ids:
        for case_name, prompt in CASES:
            results.append(run_case(model, case_name, prompt, repo, vibe_cmd, slow_s, timeout))
    return results


def table(results):
    lines = ["model | case | gate | verdict | tokens | cost_usd | seconds | steps | denied | failed | files | cause"]
    lines.extend(
        f"{r['model']} | {r['case']} | {'pass' if r['gate_pass'] else 'fail'} | {r['reviewer_verdict']} | {r['tokens']} | "
        f"{r['cost_usd']} | {r['seconds']} | {r['steps']} | {r['denied']} | {r['failed']} | {len(r['files_read'])} | {r['cause'] or '-'}"
        for r in results
    )
    return "\n".join(lines)


def bakeoff_command(explicit=None):
    """-> the vibe command words. An explicit --vibe value is used as given; the VIBE_CMD setting must run vibe (first word's
    basename is VIBE_NAME). ValueError otherwise, or when the command is empty."""
    if explicit is not None:
        words = tuple(explicit.split())
    else:
        words = tuple(VIBE_CMD.split())
        if not words or os.path.basename(words[0]) != VIBE_NAME:
            raise ValueError(f"VIBE_CMD must run {VIBE_NAME} (got {' '.join(words)!r}); pass --vibe to use another command")
    if not words:
        raise ValueError("--vibe is empty")
    return words


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--doc", required=True, help="trial doc whose CANDIDATE_LINE names the candidate models")
    ap.add_argument("--repo", default=os.getcwd())
    ap.add_argument("--vibe", default=None, help="vibe command, split on spaces (default: the VIBE_CMD setting, which must run vibe)")
    ap.add_argument("--slow", type=float, default=VIBE_BAKEOFF_SLOW_S)
    a = ap.parse_args(argv)
    try:
        vibe_cmd = bakeoff_command(a.vibe)
    except ValueError as e:
        print(f"vibe_bakeoff: {e}", file=sys.stderr)
        return 2
    with open(a.doc, encoding="utf-8") as f:
        doc_text = f.read()
    try:
        results = bakeoff(doc_text, a.repo, vibe_cmd, a.slow)
    except ValueError as e:
        print(f"vibe_bakeoff: {e}", file=sys.stderr)
        return 2
    print(table(results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
