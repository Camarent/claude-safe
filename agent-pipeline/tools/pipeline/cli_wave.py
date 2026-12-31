"""Pure-Python wave driver: replaces the lead session. Loops `orch.py next`/`report`, runs each dispatch as a fresh headless claude session.

    cs-wave run --stage S [--dir .] [--max-dispatches 60] [--max-budget-usd N] [--dry-run [--stub task-1:dev=BLOCKED]]
    cs-wave status|metrics --stage S [--dir .]   status --follow keeps printing the lines that change until the stage is idle
    cs-wave feature --feature F [--dir .] [--dry-run]   a big plan, phase after phase (pipeline/cli_feature.py)

Env: WAVE_CLAUDE_FLAGS (default: acceptEdits plus the Bash allowlist in claude.py DEFAULT_FLAGS;
a test command with any other prefix is blocked in headless sessions), WAVE_TIMEOUT (seconds per session; default: tool setting session_timeout_s, 1800).
Limits, all optional: --max-dispatches (Sonnet and Opus sessions; default from the task list, pipeline/limits.py),
--max-sessions (loop guard over all model sessions; default 60 + 8 per task).
Haiku and scripts are free. Exit: 0 done, 3 limit hit, 4 blocked: back to the lead (.work/S/BLOCKED.md).
Metrics: .work/S/metrics.jsonl (append-only).
"""

import argparse
import os
import sys
import tempfile
import threading
from collections.abc import Callable

from . import (
    cli_wave_ask,
    cli_wave_lock,
    driver,
    driver_reexec,
    entry,
    gitx,
    install_gate,
    launcher_guard,
    lead_context,
    limits,
    merge_settle,
    metrics,
    ops_preflight,
    overload_wait,
    plan_start_gate,
    pr_ops,
    progress,
    tmp_sweep,
    worktree_base,
    worktree_marks,
)
from . import preflight as env_preflight
from .backlog_checks import loop_lock_refusal
from .branches import dirty_block, ensure_work_branch, red_base_block

# The split: these names moved to cli_wave_status, cli_wave_dry, cli_wave_lock, cli_wave_ask and cli_wave_recover; callers name the owner module.
from .cli_wave_ask import known_steps
from .cli_wave_dry import dry_walk
from .cli_wave_lock import release_lock, take_lock
from .cli_wave_recover import recover_unreported, release_unstarted
from .cli_wave_status import cmd_metrics, cmd_status
from .configuration import (
    BLOCKED_FILE,
    ENV_BACKLOG_BATCH,
    EXIT_BLOCKED,
    EXIT_LIMIT,
    FOLLOW_INTERVAL_S,
    GATE_SMOKE_MODULES,
    INSTALL_SYNC_REEXEC,
    NO_TASKS_HINT,
    PLAN_FILE,
    PLAN_ONLY_BLOCK,
    QRUN_TMP_BASE,
    SQUASH_MSG_FILE,
    STAGE_LOCK,
    TASKS_FILE,
    project,
    repo_path,
    work_branch,
)
from .ctx import Ctx
from .plan_gaps_open import open_gaps
from .plan_stage_finished import cleanup_done
from .run import Run
from .tasks import parse_tasks
from .util import add_subcommand, append_event, paths, read_jsonl, swallowed
from .worktrees import review_recover


def is_heavy(d) -> bool:
    return limits.is_heavy(d["agent"], d.get("model"))


def order_by_model(ds) -> list:
    """-> the ready dispatches grouped by model, in first-seen model order and in their own order within a model: one model's run reuses its warm cache."""
    rank: dict = {}
    for d in ds:
        rank.setdefault(d.get("model"), len(rank))
    return sorted(ds, key=lambda d: rank[d.get("model")])


def _sweep_roots() -> tuple[str, ...]:
    """The temp roots a driver run sweeps: the qrun base and the system temp dir, each once, order kept."""
    return tuple(dict.fromkeys((QRUN_TMP_BASE, tempfile.gettempdir())))


def cmd_run(a, on_closing: Callable | None = None) -> int:
    """on_closing(run, ctx): called before a closing dispatch (every task merged) starts; a hook that raises is logged and the run goes on."""
    a = Run.of(a)  # built once here; the whole run path (branches, Ctx, loop, limits) reads the frozen state
    launcher_guard.announce(project(a.dir), a.stage, a.dry_run)  # the driver launch line; a dry run prints nothing
    if a.dry_run:
        return dry_walk(a)
    with tmp_sweep.sweeping(_sweep_roots()):  # dead runs' temp dirs go at start, at exit and on a stop signal
        return _run_stage(a, on_closing)


def _run_stage(a, on_closing: Callable | None) -> int:
    """The stage run of cmd_run once the dry run is out: the stage lock, the checkout lock, then the locked run."""
    c = Ctx(a)
    os.makedirs(c.w, exist_ok=True)
    lock = os.path.join(c.w, STAGE_LOCK)  # one driver per stage: an unreported dispatch at `next` means its session died
    if not take_lock(lock):
        print(f"blocked: wave.py already runs this stage ({lock})")
        return EXIT_BLOCKED
    try:
        checkout = cli_wave_lock.checkout_lock(a)  # one driver per main checkout: stages on the same repo switch its branch
        if not take_lock(checkout):
            print(f"blocked: another stage runs in {repo_path(a.dir)}")
            return EXIT_BLOCKED
        try:  # the locks are held before the guards: a second driver is refused before it runs gates, the sweep or a branch switch
            if msg := loop_lock_refusal(a.dir, os.environ.get(ENV_BACKLOG_BATCH)):  # the loop locks the project folder, not its `repo` subfolder
                print(msg)
                return EXIT_BLOCKED
            if _closed_by_merged_pr(a):  # a merged PR closes the stage out before the plan is read or a step runs
                return 0
            return _run_locked(a, c, on_closing)
        finally:
            release_lock(checkout)
    finally:
        release_lock(lock)


def _staged_paths(repo):
    """-> the paths with any change (staged or not) in the checkout REPO."""
    return {gitx.unquote_path(ln[3:]) for ln in gitx.out(repo, "status", "--porcelain").splitlines() if ln.strip()}


def _squash_job(repo, job, dirty):
    """-> True when JOB (a manifest entry) changes exactly the files DIRTY and is not merged into its base yet."""
    branch, base = job.get("branch"), job.get("base")
    if not branch or not base:
        return False
    changed = gitx.try_out(repo, "diff", "--name-only", f"{base}...{branch}")
    if changed is None or set(changed.split()) != dirty:
        return False
    return bool(worktree_marks.unmerged_commits(repo, branch, base))


def reset_squash_residue(a, c) -> list:
    """An interrupted `git merge --squash` leaves staged changes and SQUASH_MSG in the checkout's git dir.
    When the dirty files are exactly the diff of a manifest job not yet merged,
    reset the checkout (git reset --hard HEAD) and log it.
    Any other dirty file: the checkout is left alone. -> the reset files, [] when nothing was reset."""
    repo = repo_path(a.dir)
    if not os.path.exists(os.path.join(repo, ".git")):
        return []
    if not os.path.exists(os.path.join(gitx.out(repo, "rev-parse", "--absolute-git-dir"), SQUASH_MSG_FILE)):
        return []
    dirty = _staged_paths(repo)
    if not dirty or not any(_squash_job(repo, job, dirty) for job in worktree_base.read_manifest(a.dir, a.stage).values()):
        return []
    gitx.out(repo, "reset", "--hard", "HEAD")
    files = sorted(dirty)
    append_event(c.log, {"ev": "merge_residue_reset", "files": files})
    return files


def _plan_only(c):
    """-> True when the stage folder holds a Plan.md and no TASKS.md (a feature whose phases are not planned yet)."""
    return os.path.exists(os.path.join(c.w, PLAN_FILE)) and not os.path.exists(os.path.join(c.w, TASKS_FILE))


def _run_locked(a, c, on_closing: Callable | None):
    """The stage run under the stage lock taken by cmd_run: start gate, guards, recovery, then the loop."""
    if lines := plan_start_gate.start_block_lines(c.w):  # before any guard, branch switch or session
        print("\n".join(lines))
        return EXIT_BLOCKED
    if (code := _run_guards(a, c)) is not None:
        return code
    if (code := _run_preflights(a, c)) is not None:
        return code
    _warn_open_gaps(c)
    for s in ops_preflight.later_ops(c):  # the run goes on: the lead does these after the task they wait for
        print(f"lead step {s['id']} (after {', '.join(s['after'])}): {s['text']}")
    return run_loop(a, c, on_closing)


def _closed_by_merged_pr(a) -> bool:
    """-> True when the PR of the stage's work branch is merged: the run closes out here, without reading the plan or the steps. Prints the close-out line.
    A stage folder with tasks whose cleanup never ran is a reused stage name: its merged PR is an old one, so the run goes on."""
    br = work_branch(project(a.dir), a.stage)
    if not pr_ops.stage_pr_merged(repo_path(a.dir), br):
        return False
    w, log = paths(a)
    tasks_file = os.path.join(w, TASKS_FILE)
    if os.path.exists(tasks_file) and parse_tasks(tasks_file) and not cleanup_done(log, tasks_file):
        print(f"PR of {br} is merged, but the stage has tasks and no cleanup: the run goes on")
        return False
    print(entry.done_line(f"PR of {br} is merged: stage closed out"))
    return True


def _warn_open_gaps(c):
    """Print the plan-review gaps still open in the stage folder as a warning block; the run goes on (no block). Prints nothing when none are open."""
    gaps = open_gaps(c.w)
    if not gaps:
        return
    print(f"warning: {len(gaps)} plan-review gap line(s) still open in {c.w}:")
    for ln in gaps:
        print(f"  {ln}")


def _run_guards(a, c):
    """-> EXIT_BLOCKED when the stage cannot start (after printing why), else None. Clears stale state and recovers unreported steps."""
    if _plan_only(c):  # a feature plan with no tasks yet: the loop would say `done: no tasks` with exit 0
        hint = NO_TASKS_HINT.format(stage=a.stage)
        print(PLAN_ONLY_BLOCK.format(tasks=TASKS_FILE, dir=c.w, plan=PLAN_FILE, hint=hint))
        return EXIT_BLOCKED
    if files := reset_squash_residue(a, c):
        print(f"reset {len(files)} file(s) left by an interrupted squash merge: {', '.join(files)}")
    if msg := dirty_block(a):
        print(msg)
        return EXIT_BLOCKED
    if msg := red_base_block(a):
        print(msg)
        return EXIT_BLOCKED
    pr_ops.sweep_before_branch(a)
    if msg := ensure_work_branch(a, a.stage):
        print(msg)
        return EXIT_BLOCKED
    # a block from an earlier run is stale: a dev reading it would think its dependencies are blocked
    entry.clear_blocked(c.w)
    n = recover_unreported(c)
    if n:
        print(f"recovered {n} step(s) that were running when the driver stopped: they run again once")
    return None


def _run_preflights(a, c):
    """-> EXIT_BLOCKED when a probe, review reset, env check or manual step blocks the run (after printing why), else None."""
    from search.strata import preflight

    preflight()  # one probe; if the model is down it sets STRATA=0: `lp find` uses keyword/symbol search, local-model steps skip
    if bad := review_recover(a):  # under the lock only: a crashed run left a reviewer's mutations in a job worktree
        print("blocked: review reset failed: " + "; ".join(bad))
        return EXIT_BLOCKED
    if problems := _env_preflight(a, c):
        for msg, fix in problems:
            print(f"blocked: {msg} (fix: {fix})")
        print(f"blocked: env preflight failed, see {os.path.join(c.w, BLOCKED_FILE)}")
        return EXIT_BLOCKED
    if steps := ops_preflight.open_ops(a, c):  # once, before any dispatch: every open manual step with no task dependency
        for s in steps:
            print(f"blocked: manual step {s['id']} is open: {s['text']} (dependents: {', '.join(s['dependents']) or 'none'}; skip: {s['skip']})")
        entry.write_blocked(c.w, ops_preflight.blocked_text(steps) + "\n")
        return EXIT_BLOCKED
    return None


def _env_preflight(a, c):
    """-> the (message, fix) env problems of the stage's task files and the gate-env import smoke;
    preflight.run writes them to BLOCKED.md. A probe that raises is logged and the run goes on."""
    try:
        repo = repo_path(a.dir)
        return env_preflight.run(repo, c.w, smoke=GATE_SMOKE_MODULES if env_preflight.has_project_file(repo) else ())
    except Exception as ex:  # noqa: BLE001  # KEEP: a probe that raises is logged and the wave goes on; swallowed() logs it
        swallowed("cli_wave.env_preflight", ex)
        return []


def _limit_hit(a, c, ds):
    """-> the 'limit: ...' message when this decision would break a limit, else None. Sets c.limit."""
    model = [d for d in ds if d["agent"] != "script"]
    heavy = [d for d in model if is_heavy(d)]  # only Sonnet and Opus sessions are limited; Haiku and scripts are cheap
    return _dispatch_limit_msg(a, c, heavy) or _session_limit_msg(a, c, model)


def _dispatch_limit_msg(a, c, heavy):
    """-> the 'limit: ...' message when the Sonnet and Opus dispatches would pass the stage limit. Sets c.limit."""
    c.limit = a.max_dispatches or limits.stage_limit(
        os.path.join(c.w, TASKS_FILE), project(a.dir)
    )  # not given: fixed part + multiplier per task (pipeline/limits.py)
    if c.disp + len(heavy) > c.limit:
        return f"limit: {c.limit} Sonnet and Opus sessions ({'--max-dispatches' if a.max_dispatches else 'from the task list, pipeline/limits.py'})"
    return None


def _session_limit_msg(a, c, model):
    """-> the 'limit: ...' message when the model sessions would pass the loop guard, else None."""
    guard = a.max_sessions or limits.session_guard(os.path.join(c.w, TASKS_FILE))
    if c.sessions + len(model) > guard:
        return f"limit: {guard} model sessions in all (loop guard)"
    return None


class _LiveEvents:
    """Thread that prints the step events of the stage log as they are appended, one line each,
    from index `printed` on; daemon, so it never holds the process."""

    def __init__(self, log, printed: int, interval: float | None = None, out=None):
        self.log = log
        self.printed = printed  # count of log events already printed
        self.interval = interval  # seconds between two polls; None: FOLLOW_INTERVAL_S
        self.out = sys.stdout if out is None else out  # the real stream, captured at run start
        self.stop_ev = threading.Event()
        self.thread = threading.Thread(target=self._run, name="live-events", daemon=True)

    def _emit(self, quiet: bool) -> None:
        """Write the events appended since the last call; an event counts as printed only once its
        line reached self.out. quiet: no warning for a line still being written."""
        evs = read_jsonl(self.log, quiet=quiet)
        for ev in evs[self.printed :]:
            for line in progress.event_lines([ev]):
                self.out.write(f"{line}\n")
                self.out.flush()
            self.printed += 1

    def _run(self) -> None:
        """Poll until stop, printing each new event line. A half-written line is not yet an error: the poll stays quiet."""
        interval = FOLLOW_INTERVAL_S if self.interval is None else self.interval
        while not self.stop_ev.wait(interval):
            self._emit(quiet=True)

    def start(self) -> None:
        self.thread.start()

    def stop(self) -> None:
        """Stop the poll thread, wait for it, then print the events it did not reach yet (this final read warns about bad lines)."""
        self.stop_ev.set()
        self.thread.join()
        self._emit(quiet=False)


def admit_start(a, c, batch=None):
    """-> the `admit` of driver.run_slots: a start that would break a limit is refused with its
    'limit: ...' message (None when it may start). An admitted start counts at once, so a step
    in flight counts against the limits. The batch's status line prints after its last start."""

    if batch is None:
        batch = {}

    def admit(d):
        if a.max_budget_usd is not None and c.cost > a.max_budget_usd:
            return entry.limit_line(f"budget {a.max_budget_usd} USD exceeded ({c.cost:.2f})")
        hit = _limit_hit(a, c, [d])
        if not hit:
            c.disp += d["agent"] != "script" and is_heavy(d)
            c.sessions += d["agent"] != "script"
        if batch.get("dispatches") and d is batch["dispatches"][-1]:
            print(progress.status_line(c, batch["dispatches"]), flush=True)  # after the batch's counts, refused or not
        return hit

    return admit


def _ask(a, c, batch=None, on_closing: Callable | None = None, tools_baseline: str | None = None) -> dict:
    """-> the next decision (orch next) for run_slots; a dispatch decision opens a new batch in `batch`
    (its wave counts once, its status line prints once it is admitted). tools_baseline is the tools fingerprint the run started with."""
    if batch is None:
        batch = {}
    if driver_reexec.reexec_pending() or driver_reexec.tools_changed_since(
        tools_baseline
    ):  # a tools change is pending or the tools changed since the run started: nothing new starts, the running steps end, then the driver re-execs
        return {"action": "reexec"}
    if tools_baseline is not None and install_gate.sync_waits():  # a sync waits to write the tools: the restart lets it in once the running steps end
        driver_reexec.note_tools_change(INSTALL_SYNC_REEXEC)
        return {"action": "reexec"}
    r = driver.orch_inproc("next", a.stage, a.dir)
    if driver_reexec.reexec_pending():  # this decision ran the merge that changed the tools: its starts wait for the restarted driver
        if r.get("action") == "dispatch":  # `next` logged these dispatches already: they never start here
            release_unstarted(paths(a)[1], {d["id"] for d in r["dispatches"]})
        return {"action": "reexec"}
    if r.get("closing") and on_closing is not None:  # the closing hook runs before its starts; a raise is logged, the run goes on
        try:
            on_closing(a, c)
        except Exception as ex:  # noqa: BLE001  # KEEP: a closing hook that raises is logged and the run goes on
            swallowed("cli_wave.on_closing", ex)
    if r.get("action") == "dispatch":
        r["dispatches"] = order_by_model(r["dispatches"])  # one model's starts run together: its warm cache is reused
        batch.clear()
        batch["dispatches"] = r["dispatches"]
    return r


def _blocked(a, c, r):
    """The stage is blocked: -> exit code. A block goes back to the lead (main session); no model session decides it."""
    if a.max_dispatches and c.disp >= a.max_dispatches:  # the cap is used up: a block stops the run with the limit code
        print(entry.limit_line(f"{a.max_dispatches} Sonnet and Opus sessions (--max-dispatches)"))
        return EXIT_LIMIT
    msg = cli_wave_ask.ask_text(a, r.get("message", ""), known_steps(c.w))
    entry.write_blocked(c.w, msg + "\n")
    metrics.total_line(c)
    print(entry.blocked_line(c.w, msg))
    return EXIT_BLOCKED


def _restart(a, c, reexec: Callable | None) -> int:
    """The tools changed and no step runs now: restart the driver on the new tools through REEXEC (state is on disk); only a fake one returns.
    None: this run cannot restart itself, so the stage blocks. -> exit code."""
    if reexec is None:
        return _blocked(a, c, {"action": "ask_main", "message": "the pipeline tools changed: relaunch the driver"})
    merge_settle.settle(overload_wait.host_of(c), "the driver restart")
    driver_reexec.reexec_now(execute=reexec)
    return 0


def run_loop(a, c, on_closing: Callable | None = None) -> int:
    live = _LiveEvents(c.log, len(read_jsonl(c.log)))  # the step events this run appends print as they happen
    live.start()
    batch: dict = {}  # the current dispatch decision, shared by _ask and admit_start: one wave per batch, its status line after it
    # the tools this process started with (main), so a change during the planning or preflight before this loop counts too: _ask re-execs the driver
    # no restart wired in (a.reexec, injected by wave.py): the tools are not watched
    reexec = getattr(a, "reexec", None)
    baseline = None if reexec is None else getattr(a, "tools_baseline", None) or driver_reexec.tools_fingerprint()
    try:
        r = driver.run_slots(c, ask=lambda: _ask(a, c, batch, on_closing, baseline), admit=admit_start(a, c, batch))
    finally:
        live.stop()
        # recount from the logs even when the run raised: a dispatch that ran on another provider does not count (limits.heavy_count)
        c.disp = limits.heavy_count(read_jsonl(c.log), read_jsonl(c.metrics))
    act = r.get("action")
    if act == "limit":
        print(r["message"])
        return EXIT_LIMIT
    if act == "done":
        metrics.total_line(c)
        print(entry.done_line(r.get("message", "")))
        return 0
    if act == "reexec":
        return _restart(a, c, reexec)
    if act == "ask_main":
        return _blocked(a, c, r)
    if act == "wait":  # the slot loop ends a run only with no step running, so a wait here is the lead's to settle
        return _blocked(a, c, {"action": "ask_main", "message": r.get("message", "")})
    print(f"unknown action: {r}")
    return 1


def _run_entry(a, ap: argparse.ArgumentParser) -> int:
    """The one run form: `run NAME` goes to a.on_name (the feature hook wired by
    cli_feature.add_feature_command); `run --stage S` without /phases/ is an alias of `run S` when the hook is wired;
    `run --stage F/phases/NN` stays cmd_run (the driver's phase path). Without the hook only the stage form runs, as cmd_run."""
    if bool(a.name) == bool(a.stage):
        ap.error("run takes NAME or --stage STAGE, not both and not neither")
    if a.name is not None and entry.PHASES_SEP in a.name:
        ap.error("run NAME takes a feature; for a phase use --stage F/phases/NN")
    if a.name is None and entry.PHASES_SEP not in a.stage and a.on_name is not None:
        print(entry.alias_line(f"run --stage {a.stage}", f"run {a.stage}"))
        a.name, a.stage = a.stage, None
    if a.name is None:
        return cmd_run(a)
    on_name = a.on_name
    if on_name is None:
        ap.error("run NAME needs the feature entry: wire it with extra_commands")
    a.feature = a.name
    return on_name(a)


def main(argv=None, extra_commands=(), session=None, host=None, reexec=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    add_subcommand(sub, "metrics", cmd_metrics)
    status = add_subcommand(sub, "status", cmd_status)
    status.add_argument("--follow", action="store_true", help="keep printing the status lines that change until the stage is idle")
    p = add_subcommand(sub, "run", cmd_run, stage_required=False)
    p.add_argument("name", nargs="?", metavar="NAME", help="the feature to run (the entry form); or use --stage STAGE")
    entry.add_run_flags(p)
    p.set_defaults(on_name=None)
    for add in extra_commands:
        add(sub)
    a = ap.parse_args(argv)
    a.tools_baseline = driver_reexec.start_baseline()
    a.session = session  # session function of this run: the entry point injects the routed one, None runs the claude command only (session.py session_of)
    a.host = host  # overload_wait.Host: the entry point injects the real one, None waits out no timeout
    a.reexec = reexec  # driver_reexec.replace_process: the entry point injects it, None never restarts this process
    lead_context.check()
    refusal = launcher_guard.check(project(a.dir), os.environ, a.cmd, getattr(a, "dry_run", False))
    if refusal is not None:
        print(refusal, file=sys.stderr)
        return 2
    if a.cmd == "run":
        return _run_entry(a, ap)
    return a.fn(a)
