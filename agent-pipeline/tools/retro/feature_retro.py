#!/usr/bin/env python3
"""Feature retro input: gather the tripped `RETRO <signal>:` lines and the retro.md notes of every phase of a feature into one problems file.
Usage: feature_retro.py --feature-dir .work/F [--out FILE]. No model; the lead reads the file and finds causes. Signals seen in 2+ phases are listed first."""

import argparse
import collections
import glob
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # -I drops the script dir
from pipeline import dev_gate_audit, fixer_metrics, gate_timing
from pipeline.configuration import (
    ASK_PATH_RE,
    EV_GATE_CMD,
    EV_PROVIDER_FALLBACK,
    EV_SESSION,
    FIXES_DIR,
    GATE_TIME_WARN_KEY,
    HOME,
    METRICS_LOG,
    ORCH_LOG,
    PHASES_DIR,
    RETRO_ASK_CAUSE_CHARS,
    WORK_DIR,
    ConfigError,
    project,
)
from pipeline.fixer_report import parse_header, report_root_cause
from pipeline.util import read_jsonl, work_path

from retro import agent_cost, block_causes, gate_stats, lead_cost, ledger
from retro import retro_vibe_failures as vibe_failures
from retro.retro_shared_files import shared_lines

SIGNAL_RE = re.compile(r"^RETRO ([\w-]+):\s*(.*)$")
ASK_TASK_RE = re.compile(r"^[\w.-]*\d[\w.-]*: ")  # "task-5: " or "merge-b1: " (an id with a digit) in front of the cause; "error: ..." is part of the cause


def read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def phase_dirs(feature_dir):
    root = os.path.join(feature_dir, "phases")
    return sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d))) if os.path.isdir(root) else []


def gather(feature_dir):
    """-> {phase: {"signals": [(name, text)], "notes": [lines of retro.md], "asks": [ask messages], "events": [orch.jsonl events]}}"""
    out = {}
    for d in phase_dirs(feature_dir):
        base = os.path.join(feature_dir, "phases", d)
        sigs = [(m[1], m[2]) for line in read(work_path(base, "retro-numbers.md")).splitlines() if (m := SIGNAL_RE.match(line))]
        notes = [x for x in read(work_path(base, "retro.md")).splitlines() if x.strip()]
        events = read_jsonl(os.path.join(base, ORCH_LOG))
        asks = [e.get("message", "") for e in events if e.get("ev") == "ask"]
        out[d] = {"signals": sigs, "notes": notes, "asks": asks, "events": events}
    return out


def ask_causes(data):
    """-> [(cause, count)] of the ask_main stops of all phases, most frequent first (task id, step and file paths removed, so the same cause in different tasks counts together)."""
    c = collections.Counter(ASK_PATH_RE.sub("<path>", ASK_TASK_RE.sub("", m)).split(";")[0][:RETRO_ASK_CAUSE_CHARS] for v in data.values() for m in v["asks"])
    return c.most_common()


def _ask_lines(data):
    """The `ask_main stops` section: the total, the count per phase and the causes."""
    total = sum(len(v["asks"]) for v in data.values())
    per_phase = ", ".join(f"{ph} {len(v['asks'])}" for ph, v in data.items())
    return ["", f"## ask_main stops ({total}, per phase: {per_phase})"] + ([f"- {n}x {cause}" for cause, n in ask_causes(data)] or ["(none)"])


def gate_lines(feature_dir, cwd):
    """-> gate time lines of the feature: the recorded gate runs of the repo at cwd over the unit limit, the dev gate warnings of every task of every phase (warnings only), and one gate stats line per gate time group with gate_cmd records in the phases (gate_stats.py)."""
    out = gate_timing.check(cwd, gate_timing.LEVEL_UNIT)
    root = os.path.join(cwd, WORK_DIR)
    gate_rows = []
    for ph in phase_dirs(feature_dir):
        stage = os.path.relpath(os.path.join(os.path.abspath(feature_dir), "phases", ph), root)
        rows = read_jsonl(os.path.join(root, stage, METRICS_LOG), quiet=True, errors="replace")
        gate_rows += [r for r in rows if r.get("ev") == EV_GATE_CMD]
        for task in sorted({str(r["task"]) for r in rows if r.get("ev") == EV_SESSION and r.get("agent") == "dev" and r.get("task")}):
            out += dev_gate_audit.warn_task(cwd, stage, task)
    if gate_rows:
        try:
            warn = project(cwd)[GATE_TIME_WARN_KEY]
        except (KeyError, ConfigError):  # same as gate_timing.check: no limits, no stat lines
            return out
        out += gate_stats.lines(gate_rows, warn)
    return out


def fallback_lines(feature_dir, cwd):
    """-> [retro lines] for the provider fallbacks of the feature: `provider fallback ran: N sessions, roles a,b` when a session ran on a fallback provider (its metrics row has a fallback field), and `provider fallback failed: vibe 2, mistral 1` counting the clean failures per provider (provider_fallback events of orch.jsonl). [] when neither."""
    root = os.path.join(cwd, WORK_DIR)
    rows, events = [], []
    for ph in phase_dirs(feature_dir):
        stage = os.path.relpath(os.path.join(os.path.abspath(feature_dir), "phases", ph), root)
        rows += read_jsonl(os.path.join(root, stage, METRICS_LOG), quiet=True, errors="replace")
        events += read_jsonl(os.path.join(root, stage, ORCH_LOG), quiet=True, errors="replace")
    out = []
    ran = [r for r in rows if r.get("ev") == EV_SESSION and r.get("fallback")]
    if ran:
        roles = ",".join(sorted({str(r.get("agent") or "?") for r in ran}))
        out.append(f"provider fallback ran: {len(ran)} sessions, roles {roles}")
    failed = collections.Counter(str(r.get("provider") or "?") for r in events if r.get("ev") == EV_PROVIDER_FALLBACK)
    if failed:
        out.append("provider fallback failed: " + ", ".join(f"{p} {n}" for p, n in sorted(failed.items())))
    return out + _fallback_causes(events)


def _fallback_causes(events) -> list[str]:
    """-> [`provider fallback causes: kind n, ...`] from the `kind` of the provider_fallback EVENTS (most common first), [] when none carries one."""
    kinds = collections.Counter(str(r.get("kind")) for r in events if r.get("ev") == EV_PROVIDER_FALLBACK and r.get("kind"))
    return ["provider fallback causes: " + ", ".join(f"{k} {n}" for k, n in kinds.most_common())] if kinds else []


def lsp_health_line(usage_path=None):
    """-> [retro line] when the lp usage log holds failed `nav` calls (rc not 0), else []. Source: local.py usage_log, one record per lp call in LP_USAGE_LOG (default ~/.claude/lp-usage.jsonl). A nav call that falls back to the in-process run is not recorded there, so only failed calls count."""
    path = usage_path or os.environ.get("LP_USAGE_LOG") or os.path.join(HOME, ".claude", "lp-usage.jsonl")
    bad = [r for r in read_jsonl(path, quiet=True, errors="replace") if str(r.get("cmd", "")).startswith("nav ") and r.get("rc") not in (0, None)]
    return [f"language server: {len(bad)} nav calls failed or fell back"] if bad else []


def phase_orch_logs(feature_dir):
    """-> the orch.jsonl of every phase of the feature, in phase order."""
    return [os.path.join(feature_dir, "phases", ph, ORCH_LOG) for ph in phase_dirs(feature_dir)]


def fixer_line(feature_dir):
    """-> the fixer summary line (fixer_metrics.summary_line) over the fixer_run rows of every phase's metrics log."""
    rows = []
    for ph in phase_dirs(feature_dir):
        rows += read_jsonl(os.path.join(feature_dir, "phases", ph, METRICS_LOG), quiet=True, errors="replace")
    return fixer_metrics.summary_line(rows)


def root_cause_lines(feature_dir) -> list[str]:
    """-> one line per fix report of the feature: its phase, ask and cause, and what became of the root cause."""
    out = []
    for path in sorted(glob.glob(os.path.join(glob.escape(feature_dir), PHASES_DIR, "*", FIXES_DIR, "*.md"))):
        text = read(path)
        if header := parse_header(text):
            phase = os.path.basename(os.path.dirname(os.path.dirname(path)))
            out.append(f"- {phase} {header.ask_id}, cause {header.cause}: root cause {report_root_cause(text) or 'not recorded'}")
    return out


def _signal_phases(data):
    """-> {signal name: [phase, ...]} for every signal tripped in data."""
    names: dict = {}
    for ph, v in data.items():
        for n, _ in v["signals"]:
            names.setdefault(n, []).append(ph)
    return names


def _phase_block(ph, v):
    """-> markdown lines for one phase: its tripped signals and its retro.md notes."""
    lines = ["", f"## {ph}"]
    lines += [f"- {n}: {t[:300]}" for n, t in v["signals"]] or ["- no tripped signal"]
    if v["notes"]:
        lines += ["retro.md:"] + [f"  {x[:300]}" for x in v["notes"][:15]]
    return lines


def render(feature, data, gate=(), fallback=()):
    names = _signal_phases(data)
    lines = [f"# Feature problems: {feature}", "", f"{len(data)} phases. Facts only; causes are for the lead to find (hypothesis, not verified)."]
    rep = {n: p for n, p in names.items() if len(set(p)) > 1}
    lines += ["", "## Signals seen in 2+ phases"] + ([f"- {n}: {', '.join(sorted(set(p)))}" for n, p in sorted(rep.items())] or ["(none)"])
    lines += _ask_lines(data)
    counts = block_causes.count(e for v in data.values() for e in v.get("events", []))
    lines += ["", "## Block causes (script, no model)", block_causes.line(counts)]
    lines += ["", "## Gate time and dev gate warnings"] + ([f"- {x[:300]}" for x in gate] or ["(none)"])
    if fallback:
        lines += ["", *list(fallback)]
    for ph, v in data.items():
        lines += _phase_block(ph, v)
    return "\n".join(lines) + "\n"


def _cost_line(label, c):
    toks = c["input"] + c["output"] + c["cache_read"] + c["cache_write"]
    return f"- {label}: {toks} tokens (in {c['input']}, out {c['output']}, cache read {c['cache_read']}, cache write {c['cache_write']}), ${c['usd']:.2f}" + (
        " ESTIMATE: no price row" if c["estimate"] else ""
    )


def cost_lines(paths):
    """Cost lines for lead transcripts (files or project folders): `lead-session` per lead log, `lead-spawned` per agent log under its subagents/. Estimates from the token counts and pipeline/prices.py."""
    out = []
    for sid, lead, agents in ledger.find_sessions(paths):
        if lead:
            out.append(_cost_line(f"lead-session {sid}", agent_cost.transcript_cost(lead)))
        for log, meta in agents:
            who = meta.get("agentType") or meta.get("description") or os.path.basename(log)[:-6]
            out.append(_cost_line(f"lead-spawned {who} ({os.path.basename(log)[:-6]})", agent_cost.transcript_cost(log)))
    return out


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--feature-dir", required=True)
    ap.add_argument("--out")
    ap.add_argument(
        "--lead-log", action="append", default=[], help="lead transcript file or folder (repeatable): adds lead-session and lead-spawned cost lines"
    )
    ap.add_argument("--dir", default=os.getcwd(), help="workspace holding pipeline.json and the .work folder (gate time limits, gate-run log)")
    a = ap.parse_args(argv)
    text = render(
        os.path.basename(os.path.normpath(a.feature_dir)),
        gather(a.feature_dir),
        gate_lines(a.feature_dir, a.dir) + lsp_health_line(),
        fallback_lines(a.feature_dir, a.dir),
    )
    text += "\n## Fixer runs (script)\n- " + "\n".join([fixer_line(a.feature_dir), *root_cause_lines(a.feature_dir)]) + "\n"
    text += "\n".join(vibe_failures.section(phase_orch_logs(a.feature_dir))) + "\n"
    text += "\n".join(shared_lines(a.feature_dir)) + "\n"
    lead = lead_cost.feature_lines(a.feature_dir, a.lead_log or [os.path.join(HOME, "projects")])
    if lead:
        text += "\n## Lead cost of the whole feature (script, USD from prices.py)\n" + "\n".join(lead) + "\n"
    lines = cost_lines(a.lead_log) if a.lead_log else []
    if lines:
        text += "\n## Lead cost (estimate)\n" + "\n".join(lines) + "\n"
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(f"VERDICT: DONE\nfeature retro input written: {a.out}")  # the driver reads the step's output for its verdict; a silent run counted as FAIL
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
