"""One short status line per batch of sessions, printed by `wave.py run`/`feature`: where we are without searching the logs."""

import collections
import os
import time

from .configuration import (
    EV_DISPATCH,
    EV_FIXER_RUN,
    EV_REPORT,
    EV_SESSION,
    EV_SKIP,
    EVENT_LINE_FORMAT,
    METRICS_LOG,
    PHASES_DIR,
    PLAN_FILE,
    STATUS_FEATURE_COST_FORMAT,
    TASKS_FILE,
    VIBE_PROVIDER,
)
from .plan_files import parse_phase_rows
from .steps_history import history
from .tasks import parse_tasks
from .util import read_jsonl, read_text


def position(tasks_md) -> str:
    """`p2/3 02-api` for a stage folder `.work/<feature>/phases/NN-name`, else the folder name."""
    folder = os.path.dirname(os.path.abspath(tasks_md))
    parent = os.path.dirname(folder)
    if os.path.basename(parent) == PHASES_DIR:
        names = [p["dir"] for p in parse_phase_rows(read_text(os.path.join(os.path.dirname(parent), PLAN_FILE)))]
        if os.path.basename(folder) in names:
            return f"p{names.index(os.path.basename(folder)) + 1}/{len(names)} {os.path.basename(folder)}"
    return os.path.basename(folder)


def phase_line(folder, text) -> str:
    """`[p2/5 02-api] text`: a status line for a phase folder `.work/<feature>/phases/NN-name`, in the form of status_line (planning steps use it)."""
    return f"[{position(os.path.join(folder, TASKS_FILE))}] {text}"


def _where(of, tasks, ds):
    """`wave 1/2` for dispatches inside the task waves, else the step ids."""
    waves = sorted({tasks[of[d["id"]]]["wave"] for d in ds if of.get(d["id"]) in tasks})
    if waves:
        return f"wave {', '.join(map(str, waves))}/{max(t['wave'] for t in tasks.values())}"
    return ", ".join(dict.fromkeys(of.get(d["id"], d["id"]) for d in ds))


def _other_provider_part(c) -> str:
    """` · 3 vibe calls` for the other provider's calls on their own, after the claude count; empty at 0."""
    other = sum(1 for r in read_jsonl(c.metrics) if r.get("ev") == "session" and r.get("provider") == VIBE_PROVIDER)
    return f" · {other} {VIBE_PROVIDER} calls" if other else ""


def _feature_logs(stage_dir) -> list[str]:
    """The metrics logs of the feature a stage folder belongs to: the feature's own log, then each phase's log. Just the stage's log when it is not a phase."""
    parent = os.path.dirname(stage_dir)
    if os.path.basename(parent) != PHASES_DIR:
        return [os.path.join(stage_dir, METRICS_LOG)]
    phases = [os.path.join(parent, name, METRICS_LOG) for name in sorted(os.listdir(parent))] if os.path.isdir(parent) else []
    return [os.path.join(os.path.dirname(parent), METRICS_LOG), *phases]


def feature_cost(c) -> tuple[float, float]:
    """-> (feature USD, fixer USD): the session and fixer_run rows of every log of the feature of stage c, each row read once."""
    rows = [r for path in _feature_logs(c.w) for r in read_jsonl(path)]
    fixer = sum(r.get("cost_usd") or 0 for r in rows if r.get("ev") == EV_FIXER_RUN)
    sessions = sum(r.get("cost_usd") or 0 for r in rows if r.get("ev") == EV_SESSION)
    return sessions + fixer, fixer


def status_line(c, ds) -> str:
    """`[p2/3 02-api] wave 1/2 · tasks 2/5 done · dev×2 reviewer · 14 model calls · $0.42 · feature $1.10 (fixer $0.20, 18%)` (steps outside the task waves show their id)."""
    tm = os.path.join(c.w, TASKS_FILE)
    tasks = {t["id"]: t for t in parse_tasks(tm)}
    evs = read_jsonl(c.log)
    done = sum(
        1
        for tid in tasks
        if any(e["ev"] == EV_SKIP or (e["ev"] == EV_REPORT and e["role"] == "reviewer" and e["verdict"] == "PASS") for e in history(evs, tid))
    )
    where = _where(c.tasks(), tasks, ds)
    who = " ".join(f"{k}×{n}" if n > 1 else k for k, n in collections.Counter(d["agent"] for d in ds).items())
    total, fixer = feature_cost(c)
    share = f"{fixer / total if total else 0:.0%}"
    return (
        f"[{position(tm)}] {where} · tasks {done}/{len(tasks)} done · {who} · planned {c.disp}{'/' + str(c.limit) if c.limit else ''} Sonnet/Opus calls"
        f"{_other_provider_part(c)} · ${c.cost:.2f}{STATUS_FEATURE_COST_FORMAT.format(total=total, fixer=fixer, share=share)}"
    )


def event_line(e) -> str:
    """`task-3 report reviewer PASS`: one orch.jsonl step event (dispatch, report or skip) in EVENT_LINE_FORMAT; a step with no task shows its id."""
    return EVENT_LINE_FORMAT.format(task=e.get("task", e.get("id", "")), event=e["ev"], role=e.get("role", ""), verdict=e.get("verdict", "")).rstrip()


def event_lines(evs) -> list[str]:
    """One event_line per dispatch, report or skip event in evs, in order; other events print nothing."""
    return [event_line(e) for e in evs if e.get("ev") in (EV_DISPATCH, EV_REPORT, EV_SKIP)]


PLAN_STEPS = ("startup", "context", "plan", "plan-opus", "check", "plan-fix", "plan-review")  # planning order; unknown step names sort last


def planning_lines(c) -> list[str]:
    """One line per planning step of a feature from its metrics.jsonl (`plan-step` events), in PLAN_STEPS order: the start time, and secs (the event's own, else done minus start); a started step with no done line shows as running."""
    last, started = {}, {}
    for e in read_jsonl(c.metrics):
        if e.get("ev") == "plan-step":
            last[e["step"]] = e
            if e["state"] == "start":
                started[e["step"]] = e["ts"]
    out = []
    for name in sorted(last, key=lambda n: PLAN_STEPS.index(n) if n in PLAN_STEPS else len(PLAN_STEPS)):
        e = last[name]
        extra = " ".join(f"{k}={v}" for k, v in _step_fields(name, e, started).items())
        out.append(f"   plan/{name}: {'running' if e['state'] == 'start' else 'done'}" + (f" ({extra})" if extra else ""))
    return out


def _step_fields(name, e, started) -> dict:
    """-> the `key: value` fields shown after a planning step: its start time, secs, and the event's own reported fields."""
    fields = {}
    if name in started:
        fields["started"] = time.strftime("%H:%M:%S", time.localtime(started[name]))
    if e["state"] == "done" and name in started and "secs" not in e:
        fields["secs"] = round(e["ts"] - started[name])
    fields.update({k: e[k] for k in ("model", "verdict", "secs", "local_model_secs", "code_files", "tasks", "errors", "usd") if k in e})
    return fields
