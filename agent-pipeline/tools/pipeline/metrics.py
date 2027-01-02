"""metrics.jsonl: one line per session and one total, plus free-form event lines. Old `wave` rows/fields are ignored."""

import contextlib
import time

from .claude import SUMS
from .configuration import (
    BLOCKED,
    CLAUDE_PROVIDER,
    EV_DISPATCH,
    EV_REPORT,
    FAIL,
    SESS_CAP_HIT,
    SESS_DENIAL_COUNT,
    SESS_ESCALATION_REASON,
    SESS_FALLBACK_COST,
    SESS_LOST,
    SESS_LP_CALLS,
    SESS_PROVIDER_SKIPPED,
    SESS_SEARCH_CALLS,
    SESS_TASK_TYPE,
    SESS_TURN_CAP,
    SESS_VIBE_CAP_S,
    SESS_VIBE_FAILURE_ERROR,
    SESS_VIBE_FAILURE_KIND,
    SESS_VIBE_FAILURE_SECONDS,
    SESS_VIBE_REFUSED,
    SESS_VIBE_STOPPED,
    VIBE_ERROR_KEEP,
    VIBE_PROVIDER,
)
from .configuration.event_causes import EVENT_EXTRA_ROUND_KEY
from .configuration.exam_batches import EXAM_METRICS_KEY
from .configuration.sandbox import SANDBOX_NOTE_KEY
from .session_totals import answers_of
from .util import append_jsonl, now, read_jsonl


def session_line(c, session_id, agent, model, u, verdict="", task="", reason="") -> dict:
    """Record one session; `u` is a claude.usage() dict; an optional u["tools"] ({name: calls}) is stored as-is.
    A dispatch without a model runs on the agent file's default: that name is recorded, not null."""
    if not model and agent != "script":
        from .requests import agent_types

        model = ((agent_types() or {}).get(agent) or {}).get("model") or model
    rec = {
        "ev": "session",
        "ts": now(),
        "stage": c.stage,
        "id": session_id,
        "task": task,
        "agent": agent,
        "model": model,
        "provider": u.get("provider", CLAUDE_PROVIDER),  # old usage dicts carry no provider: they ran on claude
        **{k: u.get(k, 0) for k in SUMS},  # a session that broke off may have no count: its row is still written
        "sid": u.get("sid", ""),
        "verdict": verdict,
        "error": u.get("error", False),
    }
    if u.get("failed_provider"):
        _lost_line(c, rec, u)
    _add_optional(rec, u, verdict, reason)
    note = u.get(SANDBOX_NOTE_KEY)
    if note and all(row.get(SANDBOX_NOTE_KEY) != note for row in c.sess):
        rec[SANDBOX_NOTE_KEY] = note  # why sessions ran with no sandbox or on claude for want of one: on the first such row of the run only
    c.cost += rec["cost_usd"]
    c.sess.append(rec)
    append_jsonl(c.metrics, rec)
    return rec


def _lost_line(c, rec, u) -> None:
    """Record the run of another provider that failed before the claude run of session row REC did its work again: a row of its own, so its cost is in
    every sum."""
    row = {
        **rec,
        **dict.fromkeys(SUMS, 0),
        "provider": u["failed_provider"],
        "model": u.get("failed_model") or rec["model"],
        "turns": int(u.get("vibe_failed_turns") or 0),
        "cost_usd": float(u.get("vibe_failed_cost") or 0),
        "seconds": float(u.get("vibe_failure_seconds") or 0),
        "sid": "",
        "verdict": "",
        "error": str(u.get("vibe_failure_error") or "")[:VIBE_ERROR_KEEP],
        SESS_LOST: True,
    }
    c.cost += row["cost_usd"]
    c.sess.append(row)
    append_jsonl(c.metrics, row)


def _add_optional(rec, u, verdict, reason) -> None:
    """Add the optional fields of one session record in place: each is absent when its source is empty (old lines have none of them)."""
    if u.get("seconds_api"):
        # `seconds` is claude wall time and includes backgrounded waits; `seconds_api` is only API time. Absent in old lines.
        rec["seconds_api"] = u["seconds_api"]
    if u.get("tools"):
        rec["tools"] = u["tools"]  # optional {tool name: calls}; absent in old lines
    if u.get("lp_calls"):
        rec["lp_calls"] = int(u["lp_calls"])  # lp commands the vibe run made; absent when none or on claude
    if u.get("fallback"):
        rec["fallback"] = str(u["fallback"])  # why the session ran on another provider (usage-limit, vibe-failed); absent otherwise
    if u.get("denials"):
        # commands the headless agent was denied (`Tool: command [reason] guard`, max 5); a BLOCKED report names its cause here.
        # The last word is the guard name (denials.jsonl rule), absent when no logged row matches.
        rec["denied"] = u["denials"]
    if u.get("search"):
        search = u["search"]
        rec["search"] = search  # optional {local:find|local:nav-def|grep|glob: calls}; share = local / all
        rec[SESS_LP_CALLS] = sum(n for k, n in search.items() if k.startswith("local:"))  # lp find and lp nav calls
        rec[SESS_SEARCH_CALLS] = search.get("grep", 0)  # Grep tool and grep/rg commands
    cap = int(u.get("turn_cap") or 0)
    if cap:
        rec[SESS_TURN_CAP] = cap  # --max-turns of the run; absent when the run had none
        # the answer count reached the cap; claude's `turns` count tool results and run ahead of it. No transcript gives 0 answers: no hit.
        # A reported cap_hit is set in _add_session_fields.
        rec[SESS_CAP_HIT] = answers_of(u.get("sid")) >= cap
    if reason and verdict in (BLOCKED, FAIL):
        rec["reason"] = reason  # why the step did not pass (first line of its report); absent on other verdicts and in old lines
    _add_session_fields(rec, u)


def _add_session_fields(rec, u) -> None:
    """Add the session fields the wave wires in (cap hit, failed vibe cost, escalation reason, task type); each is absent when its source is empty."""
    if u.get("cap_hit"):
        rec[SESS_CAP_HIT] = True  # the run ended at its turn cap (claude result subtype error_max_turns); absent otherwise
    if u.get("vibe_failed_cost") is not None:
        rec[SESS_FALLBACK_COST] = float(u["vibe_failed_cost"])  # cost of the failed vibe attempt, on the claude row that reran it
    _add_vibe_fields(rec, u)
    if u.get(EVENT_EXTRA_ROUND_KEY):
        rec[EVENT_EXTRA_ROUND_KEY] = True  # the session of the extra review round: its cost is the price of not stopping; absent on other rows
    if u.get(EXAM_METRICS_KEY):
        rec[EXAM_METRICS_KEY] = u[EXAM_METRICS_KEY]  # an examiner session with looks: exam_metrics.session_fields
    if u.get("escalate_reason"):
        rec[SESS_ESCALATION_REASON] = str(u["escalate_reason"])  # first line after ESCALATE of the report; absent unless the verdict is ESCALATE
    if u.get("task_type"):
        rec[SESS_TASK_TYPE] = str(u["task_type"])  # the Type: header of the task file; absent when the file or the header is missing


def _add_vibe_fields(rec, u) -> None:
    """Add the vibe metrics: on the claude row that reran a failed vibe run, why that run failed (kind, error text, seconds); on a vibe row, its kill cap, its stop reason and its refused-call count.
    Each field is absent when its source is empty, so old readers and claude rows are unchanged."""
    if u.get(SESS_PROVIDER_SKIPPED):
        rec[SESS_PROVIDER_SKIPPED] = str(u[SESS_PROVIDER_SKIPPED])  # the session went to claude at once: that provider was at its usage limit
    if u.get("vibe_failure_kind"):
        rec[SESS_VIBE_FAILURE_KIND] = str(u["vibe_failure_kind"])
        rec[SESS_VIBE_FAILURE_ERROR] = str(u.get("vibe_failure_error") or "")[:VIBE_ERROR_KEEP]
        rec[SESS_VIBE_FAILURE_SECONDS] = float(u.get("vibe_failure_seconds") or 0)
        if u.get("vibe_refused"):
            rec[SESS_VIBE_REFUSED] = list(u["vibe_refused"])  # every refused call in full: {tool, command, why}; absent when none
    if u.get("provider") == VIBE_PROVIDER:
        if u.get("cap_s"):
            rec[SESS_VIBE_CAP_S] = float(u["cap_s"])
        if u.get("stopped"):
            rec[SESS_VIBE_STOPPED] = str(u["stopped"])
        if u.get("denial_count"):
            rec[SESS_DENIAL_COUNT] = int(u["denial_count"])


def event(c, name, **fields) -> None:
    """One free-form stat line (ev = NAME), e.g. the plan-context step; readers that look for ev == "session" skip it."""
    append_jsonl(c.metrics, {"ev": name, "ts": now(), "stage": c.stage, **fields})


@contextlib.contextmanager
def timed(parts, name):
    """Set PARTS[NAME] to the seconds the `with` body took, also when it raises or returns early."""
    start = time.monotonic()
    try:
        yield
    finally:
        parts[name] = round(time.monotonic() - start, 1)


def missing_sessions(events, rows) -> list[str]:
    """-> dispatch ids in orch.jsonl `events` with no `session` row in metrics.jsonl `rows`; script-role dispatches run no model and need none."""
    have = {r.get("id") for r in rows if r.get("ev") == "session"}
    return [e["id"] for e in events if e.get("ev") == EV_DISPATCH and e.get("role") != "script" and e["id"] not in have]


def total_line(c) -> None:
    """Append the total row of the stage: its session sums, the wall seconds and the busy average of its orch.jsonl events (busy_report)."""
    rows = read_jsonl(c.metrics)
    ss = [r for r in rows if r.get("ev") == "session"]
    events = read_jsonl(c.log)
    wall, busy = busy_report(events)
    append_jsonl(
        c.metrics,
        {
            "ev": "total",
            "ts": now(),
            "stage": c.stage,
            "sessions": len(ss),
            **{k: sum(s[k] for s in ss) for k in SUMS},
            "seconds_wall": round(wall, 1),
            "busy_average": round(busy, 2),
        },
    )
    missing = missing_sessions(events, rows)
    if missing:
        print(f"no session event: {len(missing)} dispatches (cost undercount)")


def session_totals(path) -> tuple[int, float]:
    """-> (sessions, USD) over every `session` row of a metrics.jsonl, ops and script steps included."""
    ss = [r for r in read_jsonl(path) if r.get("ev") == "session"]
    return len(ss), sum(r.get("cost_usd") or 0 for r in ss)


def step_spans(events: list[dict]) -> list[tuple[dict, float, float]]:
    """-> (dispatch event, start, end) of every step of an orch.jsonl: one dispatch with a report of the same id.
    A dispatch with no report, a report with no dispatch and an event with no `t` are not counted."""
    starts: dict[object, dict] = {}
    spans: list[tuple[dict, float, float]] = []
    for e in events:
        t = e.get("t")
        if not isinstance(t, (int, float)):
            continue
        if e.get("ev") == EV_DISPATCH:
            starts.setdefault(e.get("id"), e)
        elif e.get("ev") == EV_REPORT and e.get("id") in starts:
            step = starts.pop(e.get("id"))
            if t >= step["t"]:
                spans.append((step, step["t"], t))
    return spans


def busy_of(spans: list[tuple[dict, float, float]]) -> tuple[float, float]:
    """-> (wall seconds, busy average) of step SPANS: first start to last end, and the sum of the spans over that wall. No span gives (0.0, 0.0)."""
    if not spans:
        return 0.0, 0.0
    wall = max(end for _, _, end in spans) - min(start for _, start, _ in spans)
    busy = sum(end - start for _, start, end in spans)
    return wall, (busy / wall if wall > 0 else 0.0)


def busy_report(events: list[dict]) -> tuple[float, float]:
    """-> (wall seconds, busy average) of a stage from its orch.jsonl events (busy_of its step_spans)."""
    return busy_of(step_spans(events))
