"""Status views of the wave driver: `cs-wave status` (a stage or a feature), `metrics` and the `--follow` loop. cli_wave re-exports these names."""

import contextlib
import os
import re
import time

from . import graph, metrics, progress, step_state
from .configuration import EV_SKIP, FOLLOW_IDLE_POLLS, FOLLOW_INTERVAL_S, STATUS_LINE_PASSED, STATUS_LINE_RUNNING_LIST, TASK_STATE_DONE, TASKS_FILE
from .ctx import Ctx
from .run import Run
from .step_state import task_state_of, verdicts_since_reset
from .tasks import parse_tasks
from .util import read_jsonl


def task_state(mine):
    """-> done / failed / open for one task's events: a skip is done, otherwise the round rule of step_state."""
    if any(e["ev"] == EV_SKIP for e in mine):
        return TASK_STATE_DONE
    rv, last = verdicts_since_reset(mine)
    return task_state_of(rv, last)


def task_states(evs):
    """{task: state} for every dispatched or skipped task; a merge step that the retry merge-wN-2 replaced shows as done once that retry is done."""
    state = {
        t: task_state([e for e in evs if e.get("task") == t])
        for t in dict.fromkeys(e["task"] for e in evs if e.get("ev") in ("dispatch", "skip") and e.get("task"))
    }
    for t in list(state):
        m = MERGE_STEP.fullmatch(t)
        if m and state.get(f"merge-{m[1]}{m[2] or ''}-2") == "done":
            state[t] = "done"
    return state


MERGE_STEP = re.compile(r"merge-(?:fix-)?([wb]\d+)(-late\d*|-p\d+)?")  # merge step ids: not stage tasks, see task_states


def print_planning(a):
    """The planning steps (context, local model, brief, architect, check) of the feature or stage named by --stage."""
    lines = progress.planning_lines(Ctx(a))
    if lines:
        print("planning:\n" + "\n".join(lines))


def feature_overview(rows):
    """Top section of a feature status: tasks per phase (done/total when planned, the Plan.md estimate when not) and the overall tasks left."""
    from . import plan_files as pf

    lines, done_all, total_all, est_all = [], 0, 0, 0
    for i, (p, planned, waves, task_states) in enumerate(rows, 1):
        names = [t for _, ns in waves for t in ns]
        if planned:
            done = sum(1 for t in names if task_states.get(t) == "done")
            done_all, total_all = done_all + done, total_all + len(names)
            lines.append(f"  p{i} {p['dir']}: {done}/{len(names)} tasks done, {len(names) - done} left")
        elif pf.is_finish_dir(p["dir"]):
            lines.append(f"  p{i} {p['dir']}: closing phase, no tasks of its own")
        else:
            est_all += p["tasks"]
            lines.append(f"  p{i} {p['dir']}: not planned, ~{p['tasks'] or '?'} tasks estimated")
    left = total_all - done_all
    tail = f", plus ~{est_all} in phases not planned yet" if est_all else ""
    return f"overview: {done_all}/{total_all} planned tasks done, {left} left{tail}\n" + "\n".join(lines)


def task_waves(text):
    """The `wave 1: ... | wave 2: ...` graph line of a Tasks file -> [(label, names)]."""
    graph = re.search(r"(?m)^wave 1:.*$", text)
    waves = []
    for w in graph[0].split("|") if graph else []:
        num, _, ids = w.partition(":")
        waves.append((num.strip(), [t.strip() for t in ids.split(",")]))
    return waves


def feature_status(a):
    """`--stage <feature>` with a Plan.md: one line per phase (planned or not), then its task states. -> False when not a feature."""
    from . import plan_files as pf

    fa = Run(dir=a.dir, feature=a.stage)
    if not os.path.exists(pf.plan_path(fa)):
        return False
    phases = pf.read_phases(fa)
    if phases and not any(pf.is_finish_dir(p["dir"]) for p in phases):  # the driver adds it on the next run; show it now
        with contextlib.suppress(ValueError):  # phase 99 has no finish row: the driver refuses it with the reason
            phases.append({"dir": f"{pf.next_phase_no(phases):02d}-finish", "status": "todo", "tasks": 0})
    rows = [phase_row(a, fa, p) for p in phases]  # (phase, planned, waves [(label, names)], task states)
    print(feature_overview(rows))
    print_planning(a)
    print_phase_rows(rows)
    return True


def phase_row(a, fa, p):
    """-> (phase, planned, waves, task states) for one phase of the feature: waves and states come from its TASKS.md and log when planned."""
    from . import plan_files as pf

    folder = os.path.join(pf.feature_dir(fa), "phases", p["dir"])
    planned = os.path.exists(pf.tasks_path(folder))
    waves, state = [], {}
    if planned:
        c = Ctx(Run.of(a).at(stage=pf.stage_of(a.stage, p)))
        state = task_states(read_jsonl(c.log))
        waves = task_waves(pf.read_text(pf.tasks_path(folder)))
    return (p, planned, waves, state)


def phase_label(p, planned):
    """-> the planning state shown after a phase's status: planned, the closing phase, or not planned yet."""
    from . import plan_files as pf

    if planned:
        return "planned"
    if pf.is_finish_dir(p["dir"]):
        return "closing phase (tests, audits, merge, push, cleanup, retro)"
    return "not planned yet"


def print_phase_rows(rows):
    """Print one block per phase: its status line, its task waves, then steps outside the waves."""
    for i, (p, planned, waves, state) in enumerate(rows, 1):
        print(f"p{i}/{len(rows)} {p['dir']}: {p['status']}, {phase_label(p, planned)}")
        for num, names in waves:
            print(f"   {num} ({len(names)} task{'s' * (len(names) != 1)}): " + ", ".join(f"{t} {state.pop(t, 'todo')}" for t in names))
        for t, st in state.items():  # steps outside the task waves (merge-w1, ...)
            print(f"   {t} {st}")


def wave_status(a) -> tuple[list[str], list[str]]:
    """-> (the status lines of the stage, the step names running now): one line per task, the passed count, the running list and the unmerged note."""
    c = Ctx(a)
    evs = read_jsonl(c.log)
    closed = task_states(evs)  # a merge step that the retry merge replaced shows done
    tasks_now = [step_state.task_step(evs, t) for t in closed]
    states = [step_state.as_done(s) if closed[s.task] == "done" else s for s in tasks_now]
    lines = [s.line for s in states]
    task_rows = [s for s in states if not MERGE_STEP.fullmatch(s.task)]  # merge steps are shown, not counted as tasks
    sm = step_state.summary(task_rows)
    lines.append(STATUS_LINE_PASSED.format(passed=sm["passed"], total=sm["total"]))
    running = step_state.summary(states)["running"]
    if running:
        lines.append(STATUS_LINE_RUNNING_LIST.format(running=", ".join(running)))
    try:
        lost = graph.unmerged_done_ids(a, evs, parse_tasks(os.path.join(c.w, TASKS_FILE)))
    except (RuntimeError, OSError):  # status is what a lead runs to diagnose a broken repo: a git error must not hide the task states
        lost = []
    if lost:
        lines.append(f"unmerged (done, job branch not merged into the stage branch): {', '.join(lost)}")
    return lines, running


def pause(seconds: float) -> None:
    """Wait between two status polls (own name so a test patches the wait of the follow loop only, not every sleep of the process)."""
    time.sleep(seconds)


def follow_status(a, shown: list[str]) -> int:
    """Poll the stage log every FOLLOW_INTERVAL_S, print the status lines that changed since the last poll, end after FOLLOW_IDLE_POLLS polls in a row with no running step."""
    idle = 0
    while idle < FOLLOW_IDLE_POLLS:
        pause(FOLLOW_INTERVAL_S)
        lines, running = wave_status(a)
        for line in lines:
            if line not in shown:
                print(line)
        shown = lines
        idle = 0 if running else idle + 1
    return 0


def cmd_status(a) -> int:
    if feature_status(a):
        return 0
    print_planning(a)
    lines, _ = wave_status(a)
    for line in lines:
        print(line)
    if getattr(a, "follow", False):
        return follow_status(a, lines)
    return 0


def cmd_metrics(a) -> int:
    c = Ctx(a)
    for (m, ag), g in sorted(metrics.aggregate(read_jsonl(c.metrics)).items(), key=lambda kv: tuple(str(x) for x in kv[0])):
        print(
            f"{m}/{ag}: sessions={g['sessions']} turns={g['turns']} in={g['input']} out={g['output']} cache_read={g['cache_read']} "
            f"cache_write={g['cache_write']} cost={g['cost_usd']:.4f} seconds={g['seconds']:.0f}"
        )
    wall, busy = metrics.busy_report(read_jsonl(c.log))
    print(f"wall={wall / 60:.1f} min busy_average={busy:.2f}")
    return 0
