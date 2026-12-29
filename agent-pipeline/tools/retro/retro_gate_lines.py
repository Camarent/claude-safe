"""Escalation-gate, review-round, block and phase-size lines for the stage retro. Moved out of retro_numbers unchanged; callers import the names from this module."""

import collections
import contextlib
import os
import statistics
from pathlib import Path

from pipeline.configuration import (
    MODEL_SONNET,
    RETRO_ROUNDS_TAIL_FROM,
)

from retro.retro_waves import CTX_RECALL_MIN, json_lines


def _script_ids(evs, why_prefix):
    """{dispatch id: task} of the script dispatches whose `why` starts with the prefix."""
    return {e["id"]: e["task"] for e in evs if e.get("ev") == "dispatch" and e.get("role") == "script" and str(e.get("why") or "").startswith(why_prefix)}


def _report_index(evs, i):
    return next((n for n, e in enumerate(evs) if e.get("ev") == "report" and e.get("id") == i), None)


def prec(r):
    """`, precision 72% of 39 named, mode explore` for a context-recall event that has the fields; "" for an older one."""
    return f", precision {r['precision']:.0%} of {r['named']} named, mode {r.get('mode') or '?'}" if r.get("named") else ""


def recall_lines(metrics_path):
    """One retro line per `context-recall` event, good or bad: how many of the modified files the planner context named (the trend, not only the alarm). [] when none."""
    out: list[str] = []
    out.extend(
        f"plan-context recall: {r['hits']} of {r['total']} modified files named ({r['hits'] / r['total']:.0%}, goal >= {CTX_RECALL_MIN:.0%}){prec(r)}; missed: {', '.join(r.get('missed') or [])[:160] or 'none'}"
        for r in (json_lines(metrics_path) if metrics_path and os.path.exists(metrics_path) else [])
        if r.get("ev") == "context-recall" and r.get("total")
    )
    return out


def _phase_size_summary(evs):
    """The `phase-size summary` line: over/under/equal counts and mean actual/estimate over the rows with estimate > 0."""
    usable = [r for r in evs if (r.get("estimate") or 0) > 0]
    over = sum(1 for r in usable if r["actual"] > r["estimate"])
    under = sum(1 for r in usable if r["actual"] < r["estimate"])
    equal = len(usable) - over - under
    ratio = f"{statistics.mean(r['actual'] / r['estimate'] for r in usable):.2f}" if usable else "n/a"
    return f"phase-size summary: {len(evs)} phases, estimate vs actual: over {over}, under {under}, equal {equal} (mean actual/estimate {ratio})"


def phase_size_lines(metrics_path):
    """One retro line per `phase-size` event (estimate vs actual task count) plus a summary line. Ratio uses only estimate > 0. [] when none."""
    evs = [r for r in json_lines(metrics_path) if r.get("ev") == "phase-size"] if metrics_path and os.path.exists(metrics_path) else []
    if not evs:
        return []
    out = [f"phase-size: {r.get('phase')} estimate {r.get('estimate')} actual {r.get('actual')}" for r in evs]
    out.append(_phase_size_summary(evs))
    return out


def resolved_lines(orch_path):
    """Retro lines for the `resolved` events (a merger resolved a conflict: `RESOLVED: path: both|dev|target: why`): the count, then each line, so the lead reviews them before the push. [] when none."""
    if not orch_path or not os.path.exists(orch_path):
        return []
    evs = [r for r in json_lines(orch_path) if r.get("ev") == "resolved"]
    if not evs:
        return []
    return [
        f"merge conflicts resolved by the merger: {len(evs)} file(s), review before push",
        *(f"  {r.get('task', '?')}: {str(r.get('line', ''))[:200]}" for r in evs[:20]),
    ]


def _gate_outcome(evs, k, task):
    """-> counter key for one local pre-review report at index k: 'skipped', or '<fail|ok>_<pass|fail|open>' with the paid reviewer's verdict."""
    if evs[k].get("verdict") == "SKIPPED":  # the gate judged nothing: neither a pass nor a miss
        return "skipped"
    local = "fail" if evs[k].get("verdict") == "FAIL" else "ok"
    rv = [e.get("verdict") for e in evs[k + 1 :] if e.get("task") == task and e.get("ev") == "report" and e.get("role") == "reviewer"]
    return f"{local}_" + ("open" if not rv else "pass" if rv[0] == "PASS" else "fail")


def prereview_lines(orch_path):
    """One retro line on the local pre-review gate: what it caught and what the paid reviewer then said. [] when it never ran."""
    if not orch_path or not os.path.exists(orch_path):
        return []
    evs = json_lines(orch_path)
    ids = _script_ids(evs, "local pre-review")
    if not ids:
        return []
    c = {"fail_pass": 0, "fail_fail": 0, "fail_open": 0, "ok_pass": 0, "ok_fail": 0, "ok_open": 0, "skipped": 0}  # nosec B105  # KEEP: false positive, the dict keys are counter names, not a password
    for i, task in ids.items():
        k = _report_index(evs, i)
        if k is not None:
            c[_gate_outcome(evs, k, task)] += 1
    return [
        (
            f"pre-review (local gate): {len(ids) - c['skipped']} gated; local FAIL {c['fail_pass'] + c['fail_fail'] + c['fail_open']} (paid reviewer then PASS {c['fail_pass']}, FAIL {c['fail_fail']}, not yet {c['fail_open']}); "
            f"local pass {c['ok_pass'] + c['ok_fail'] + c['ok_open']} (reviewer PASS {c['ok_pass']}, FAIL {c['ok_fail']} = missed by the gate, not yet {c['ok_open']}); "
            f"{c['skipped']} skipped: no diff / too big / error"
        )
    ]


BLOCK_CLASSES = (
    ("permission", ("approval", "denied", "permission", "not allowed", "sandbox")),
    ("precondition", ("missing", "not found", "no such", "does not exist", "depends", "before", "not merged", "precondition")),
)


def block_class(reason):
    """permission | precondition | defect, from the words of a BLOCKED report's reason."""
    low = (reason or "").lower()
    return next((name for name, words in BLOCK_CLASSES if any(w in low for w in words)), "defect")


def blocked_lines(orch_path):
    """One retro line: BLOCKED reports per cause class, so the next fix targets the biggest one. [] when there are none."""
    if not orch_path or not os.path.exists(orch_path):
        return []
    n = collections.Counter(block_class(e.get("reason")) for e in json_lines(orch_path) if e.get("ev") == "report" and e.get("verdict") == "BLOCKED")
    if not n:
        return []
    return [f"BLOCKED reports {sum(n.values())}: " + ", ".join(f"{k} {n[k]}" for k in ("permission", "precondition", "defect"))]


def _count_review_round(rounds, e):
    """Counts reviewer report `e` as one round for its task, until that task's first PASS."""
    r = rounds.setdefault(e["task"], {"n": 0, "ok": False})
    if not r["ok"]:
        r["n"] += 1
        r["ok"] = e.get("verdict") == "PASS"


def _rounds_distribution(done):
    """`1: a, 2: b, 3+: c` for the round counts of the tasks that reached a PASS."""
    return (
        ", ".join(f"{k}: {sum(1 for n in done if n == k)}" for k in (1, 2))
        + f", {RETRO_ROUNDS_TAIL_FROM}+: {sum(1 for n in done if n >= RETRO_ROUNDS_TAIL_FROM)}"
    )


def review_round_lines(orch_path):
    """Retro line: reviewer reports per task until the first PASS (rounds-to-pass) and how many tasks never passed. [] when no reviewer report."""
    if not orch_path or not os.path.exists(orch_path):
        return []
    rounds: dict = {}
    for e in json_lines(orch_path):
        if e.get("ev") == "report" and e.get("role") == "reviewer" and e.get("task"):
            _count_review_round(rounds, e)
    if not rounds:
        return []
    done = [r["n"] for r in rounds.values() if r["ok"]]
    nopass = len(rounds) - len(done)
    return [f"review rounds to first PASS over {len(rounds)} task(s): {_rounds_distribution(done)}; never passed: {nopass}"]


def _has(after, ev, **kw):
    return any(e.get("ev") == ev and all(e.get(k) == v for k, v in kw.items()) for e in after)


def _gate_consequence(evs, k, task, veto):
    """-> the consequence label for one gate report at index k: veto -> retry|skip|open, go -> fixed|notfixed|open."""
    after = [e for e in evs[k + 1 :] if e.get("task") == task]
    passed = _has(after, "report", role="reviewer", verdict="PASS")
    if veto:
        first = next((e["ev"] for e in after if e.get("ev") in ("retry", "skip")), None)
        return "open" if first is None else f"{first}+pass" if passed else first
    sonnet = _has(after, "dispatch", role="dev", model=MODEL_SONNET)
    if passed:
        return "fixed" if sonnet else "open"
    return "notfixed" if sonnet and _has(after, "report", role="dev") else "open"


def _gate_rows(evs):
    """-> [(id, task, veto, skipped, consequence, first answer line)] for every escalation-gate report."""
    rows = []
    for i, task in _script_ids(evs, "escalation gate").items():
        k = _report_index(evs, i)
        if k is None:
            continue
        rep = evs[k]
        text = ""
        with contextlib.suppress(OSError):
            text = Path(rep.get("file") or "").read_text(encoding="utf-8", errors="replace")
        veto = rep.get("verdict") == "FAIL"
        rows.append((i, task, veto, "gate skipped" in text, _gate_consequence(evs, k, task, veto), [*text.splitlines(), "", ""][1][:160]))
    return rows


def _veto_part(rows, n):
    """The `vetoes ...` clause of the gate summary; `n` counts all consequences."""
    vetoes = [r for r in rows if r[2]]
    return f"vetoes {len(vetoes)} (lead retry {n['retry']}, retry then PASS {n['retry+pass']}, skip {n['skip']}+{n['skip+pass']}, open {sum(1 for r in vetoes if r[4] == 'open')})"


def _go_part(rows):
    """The `go-on ...` clause of the gate summary: go-on rows that were not skipped, by what Sonnet did."""
    gos = [r for r in rows if not r[2] and not r[3]]
    return f"go-on {len(gos)} (Sonnet fixed {sum(1 for r in gos if r[4] == 'fixed')}, Sonnet did not fix {sum(1 for r in gos if r[4] == 'notfixed')}, open {sum(1 for r in gos if r[4] == 'open')})"


def _gate_summary(rows):
    """One line: gate calls, then the veto and go-on clauses and the rows with no answer."""
    n = collections.Counter(r[4] for r in rows)
    return f"gate (local judge before Sonnet): {len(rows)} calls; {_veto_part(rows, n)}; {_go_part(rows)}; no answer {sum(1 for r in rows if r[3])}"


def gate_lines(orch_path):
    """Retro lines on the escalation gate (local judge before Sonnet): calls, vetoes and what the lead did next, go-ons and whether Sonnet then fixed the task. [] when it never ran."""
    if not orch_path or not os.path.exists(orch_path):
        return []
    rows = _gate_rows(json_lines(orch_path))
    if not rows:
        return []
    return [_gate_summary(rows), *[f"gate {'veto' if r[2] else 'go'} {r[1]} {r[0]}: {r[5]} -> {r[4]}" for r in rows if not r[3]]]
