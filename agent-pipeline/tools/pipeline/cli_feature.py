"""`cs-wave feature --feature F`: run a big plan (Plan.md with phases) phase after phase.

For each open phase, in dependency order: plan its tasks when TASKS.md is missing (one architect session, so a later phase sees what earlier ones built),
run the stage like `cs-wave run` does, run the phase's `done_when` command, mark the phase done. Stops and returns to the lead (exit 4) on any block:
planning that does not check out, a stage that asks the lead (the last phase ends with the master-merge pause), a failed `done_when`. Exit 3: a limit of the
    stage run
was hit. Re-running continues where it stopped: the state lives in each phase's .work folder and in Plan.md. --dry-run prints what would happen and changes
    nothing."""

import glob
import os
import subprocess
import sys
import time
from functools import partial

from . import (
    acceptance_skips,
    claude,
    cli_wave,
    driver_reexec,
    early_plan_child,
    early_plan_children,
    early_plan_recheck,
    early_plan_state,
    early_plan_trigger,
    entry,
    feature_install,
    gitx,
    metrics,
    nits_store,
    overload_wait,
    plan_check,
    plan_check_stage,
    plan_review,
    plan_syntax,
    plan_testrun,
    pr_ops,
    progress,
    slow_suite,
)
from . import plan_files as pf
from . import session as session_mod
from .backlog_checks import loop_lock_refusal
from .backlog_file import backlog_store
from .branches import dirty_block, ensure_work_branch, red_base_block
from .briefs_text import NAV
from .cli_plan import build as plan_parser
from .cli_plan_phase import mark_phase_done
from .configuration import (
    BACKLOG_MANUAL_BLOCK,
    BLOCKED_FILE,
    ENV_BACKLOG_BATCH,
    ENV_GATE_KIND,
    ENV_NO_CONTEXT,
    EV_DISPATCH,
    EV_REPORT,
    EXIT_BLOCKED,
    FEATURE_LOCK,
    GATE_KIND_FULL,
    GATE_TIMEOUT_S,
    MASTER_BRANCH,
    ORCH_LOG,
    PHASES_DIR,
    PLAN_FILE,
    PLAN_REVIEW_GAPS_FILE,
    PLAN_REVIEW_REPORT_FILE,
    RETRO_DIR,
    SLOW_SUITE_FILE,
    TASKS_FILE,
    TEST_TIMEOUT_EXIT,
    project,
    repo_dir,
    test_env,
    work_branch,
)
from .configuration.verdicts import AUDIT_STEP_PREFIX, PLAN_REVIEWER
from .context_fallback import context_fallback
from .ctx import Ctx
from .feature_prompt import carried_sentence, ctx_path, ctx_sentence
from .plan_dryrun import run_timed
from .plan_gate_cmd import full_gate_problem
from .plan_phases import broken_phase_rows
from .plan_rules_done import manual_tag
from .plan_run import PLAN_FIX
from .run import Run
from .stagedir import resolve_stage
from .tasks import parse_flags
from .util import TOOLS, command_timeout, default_dir, limit_env, read_jsonl, read_text, script_timeout, swallowed, write_text


def repo_phase(a, phase) -> dict:
    """PHASE with its `paths` made repo-root-relative: Plan.md names them from the workspace (`myrepo/src`), but the planner's context and the devs see the repo
    root (worktree root), so the repo prefix must not leak into task files."""
    repo = (project(a.dir).get("repo") or "").strip("/")
    pre = repo + "/"
    return {**phase, "paths": [p[len(pre) :] if repo and p.startswith(pre) else ("." if p == repo else p) for p in phase["paths"]]}


def phase_ctx(a, phase) -> None:
    """Write the phase's plan-context.md and log a `context` event. Best effort: never raises, never blocks the planner."""
    if os.environ.get(ENV_NO_CONTEXT):
        return
    try:
        phase = repo_phase(a, phase)
        sys.path.insert(0, TOOLS)
        from localmodel import plan_context
        from search.ctx_config import ctx_config
        from search.leads_docs import code_files

        from .plan_run import explore_stats

        st = getattr(sys.modules.get("agent_files"), "STATS", None)
        if st is not None:
            st.clear()  # a stale run of an earlier phase must not be logged for this one
        t0 = time.time()
        cfg = ctx_config(a.dir)
        proj = project(a.dir)
        repo = repo_dir(a.dir, proj)
        c = Ctx(Run(stage=a.feature, dir=a.dir, session=getattr(a, "session", None)))
        text = plan_context.phase_context(repo, pf.feature_dir(a), phase, cfg, lambda t: context_fallback(a, c, repo, t))
        out = ctx_path(a, phase)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        write_text(out, text)
        metrics.event(
            Ctx(Run(stage=a.feature, dir=a.dir, session=getattr(a, "session", None))),
            "context",
            phase=phase["dir"],
            chars=len(text),
            code_files=len(code_files(text)),
            secs_total=int(time.time() - t0),
            **explore_stats(),
        )
    except Exception as ex:  # noqa: BLE001  # KEEP: best-effort context write; swallowed() logs it and the phase goes on without it
        swallowed("cli_feature.phase_ctx", ex)
        return


def plan_prompt(a, phase) -> str:
    stage_name = pf.stage_of(a.feature, phase)
    phase = repo_phase(a, phase)
    return (
        f"Plan ONE phase of the big plan in .work/{a.feature}/{PLAN_FILE}: phase `{phase['dir']}`, goal: {phase['goal']}. It owns the paths "
        f"{', '.join(phase['paths']) or '(see ' + PLAN_FILE + ')'}; "
        f"done when: `{phase['done_when']}`. {ctx_sentence(a, phase)}Earlier phases are already built and merged into the work branch: read what they left "
        f"(git "
        f"log, their {TASKS_FILE} under .work/{a.feature}/phases/) "
        f"so this phase builds on it. {carried_sentence(a, phase)}Write the stage with plan.py as `--stage {stage_name}`: "
        f"`stage-init` (pass only the flags this phase "
        f"needs, such as ui or docs; do not copy the flags line of an earlier phase and never add no-audit, no-push or other no-* flags: the pipeline decides "
        f"audits and the publish tail from the phase order), then one `task` per unit of work, "
        f"parallel only when paths do not overlap, then `plan.py check --stage {stage_name}` until it prints OK. "
        f"SYNTAX (the flags of these subcommands, read from the plan.py parser; use these):\n{plan_syntax.usage_text(plan_parser())}"
        "Reply `VERDICT: DONE` or `VERDICT: BLOCKED` with the reason." + NAV
    )


def plan_phase(a, phase, runner=run_timed) -> list[str]:
    """Architect session for one phase; then the Test lines of its TASKS.md run once by RUNNER (testrun_stage, as in a plan run).
    -> problems list ([] = planned and valid)."""
    folder = os.path.join(pf.feature_dir(a), "phases", phase["dir"])
    print(progress.phase_line(folder, "planning started: building the phase context"), flush=True)
    t = time.time()
    phase_ctx(a, phase)
    print(progress.phase_line(folder, f"phase context done in {time.time() - t:.0f}s, architect planning"), flush=True)
    res = session_mod.session_of(a)(claude.claude_args("architect", None, None, plan_prompt(a, phase), a.dir), a.dir, None)
    if not os.path.exists(pf.tasks_path(folder)):
        why = ""
        if res.get("denials"):
            why += "; permission denied: " + " | ".join(res["denials"])
        if res.get("result"):
            why += "; session said: " + res["result"][:200].replace("\n", " ")
        return [f"{phase['dir']}: the architect wrote no {TASKS_FILE}{why}"]
    n, found = plan_check_stage.check_stage(folder)
    probs = plan_check.errors_of(found)
    for w in found:
        if w not in probs:
            print(w, flush=True)  # warnings (shared:, size:, publish) never block, same as `cs-plan check`
    metrics.event(
        Ctx(Run(stage=a.feature, dir=a.dir, session=getattr(a, "session", None))), "phase-size", phase=phase["dir"], estimate=phase.get("tasks", 0), actual=n
    )
    print(progress.phase_line(folder, f"planned: {n} tasks" + (f", {len(probs)} problems" if probs else "")), flush=True)
    if probs:
        return probs
    _, run_probs = plan_testrun.testrun_stage(folder, a.dir, runner=runner, sync_cmd=plan_testrun.sync_cmd_of(a.dir))
    if run_probs:
        return run_probs
    return _review_plan(a, phase, folder, n)


def _review_kind(a, phase):
    """`cover` for the last phase with tasks (the open phase right before the finish phase), else `task`."""
    dirs = [p["dir"] for p in pf.read_phases(a)]
    i = dirs.index(phase["dir"]) if phase["dir"] in dirs else len(dirs)
    return plan_review.KIND_COVER if i + 1 < len(dirs) and pf.is_finish_dir(dirs[i + 1]) else plan_review.KIND_TASK


def _review_plan(a, phase, folder, n):
    """Plan review after the checks pass: one reviewer report, one architect fix round on FAIL, then a re-check. -> problems ([] = go on).
    The cover review may refuse the plan (BLOCKED: another phase is needed); leftover gaps go to PLAN_REVIEW_GAPS_FILE and the phase continues."""
    kind = _review_kind(a, phase)
    report_path = os.path.join(folder, PLAN_REVIEW_REPORT_FILE)
    ui = parse_flags(pf.tasks_path(folder))["ui"]

    def dispatch(model, k) -> str:
        session_mod.session_of(a)(
            claude.claude_args(PLAN_REVIEWER, model, None, plan_review.build_prompt(k, a.feature, report_path, ui=ui), a.dir), a.dir, None, role=PLAN_REVIEWER
        )
        return read_text(report_path)

    def fix(report) -> None:
        note = (
            f"\n\nThe plan review found these gaps; fix them in the task files and run "
            f"`plan.py check --stage {pf.stage_of(a.feature, phase)}` until it prints OK:\n{report}"
        )
        session_mod.session_of(a)(claude.claude_args("architect", None, None, plan_prompt(a, phase) + note, a.dir), a.dir, None, role=PLAN_FIX)

    limit = int(project(a.dir).get("max_tasks") or 0)
    res = plan_review.run_review(kind, dispatch, fix, n_tasks=n, limit=limit)
    if kind == plan_review.KIND_COVER and res.verdict == plan_review.VERDICT_BLOCKED:
        return [f"plan-review BLOCKED: another phase needed: {'; '.join(res.gaps[:10]) or 'the cover review found the request does not fit this plan'}"]
    if res.rounds:
        _, found = plan_check_stage.check_stage(folder)
        probs = plan_check.errors_of(found)
        if probs:
            return probs
    if res.gaps:
        write_text(os.path.join(folder, PLAN_REVIEW_GAPS_FILE), "\n".join(res.gaps) + "\n")
        print(f"plan-review {kind}: {len(res.gaps)} gap(s) left, written to {PLAN_REVIEW_GAPS_FILE}:\n" + "\n".join(res.gaps[:10]), flush=True)
    return []


def _warn_slow_done_when(a, phase, limit: float) -> None:
    """stderr: one line per recorded slow-suite row of this phase's stage whose run time is over LIMIT seconds."""
    log = os.path.join(resolve_stage(a.dir, pf.stage_of(a.feature, phase)), RETRO_DIR, SLOW_SUITE_FILE)
    for row in slow_suite.slow_rows(log):
        seconds = row.get("seconds", 0)
        if isinstance(seconds, (int, float)) and seconds > limit:
            print(
                f"warning: done_when `{phase['done_when']}`: a recorded run took {seconds} s, over the {limit} s gate timeout ({log})",
                file=sys.stderr,
                flush=True,
            )


def run_done_when(a, phase) -> tuple[bool, str]:
    """-> (ok, tail of output). Runs the phase's done_when in the repo folder with the project's test_env. A full project check runs under the full-gate script
    limit and is marked with the full gate kind; any other done_when runs under GATE_TIMEOUT_S."""
    cfg = project(a.dir)
    repo = repo_dir(a.dir, cfg)
    env = {**limit_env(a.dir), **os.environ, **test_env(cfg, a.dir)}
    full = full_gate_problem(phase["done_when"], cfg) is not None
    limit = script_timeout(workspace=a.dir) if full else command_timeout(GATE_TIMEOUT_S, a.dir)
    if full:
        env[ENV_GATE_KIND] = GATE_KIND_FULL
    _warn_slow_done_when(a, phase, limit)

    def attempt() -> tuple[int, str]:
        started = time.monotonic()
        try:
            # runs a command from the plan, authored by the architect; the pipeline trusts the plan
            r = subprocess.run(  # noqa: S602  # nosec B602  # KEEP: the plan's done_when is trusted input, authored by the architect
                phase["done_when"], shell=True, cwd=repo, env=env, capture_output=True, text=True, timeout=limit, check=False
            )
            if r.returncode == 0:
                log = slow_suite.log_path(resolve_stage(a.dir, pf.stage_of(a.feature, phase)))
                slow_suite.note_pass(log, os.path.basename(os.path.abspath(repo)), "done_when", time.monotonic() - started, a.dir)
            return r.returncode, (r.stdout + r.stderr)[-600:]
        except subprocess.TimeoutExpired as e:
            return TEST_TIMEOUT_EXIT, str(e)
        except (OSError, subprocess.SubprocessError) as e:
            return 1, str(e)

    (rc, tail), _ = overload_wait.with_waits(attempt, lambda res: res[0] == TEST_TIMEOUT_EXIT, overload_wait.host_of(a))
    return rc == 0, tail


def block(a, message) -> int:
    write_text(os.path.join(pf.feature_dir(a), BLOCKED_FILE), message + "\n")
    print(entry.blocked_line(pf.feature_dir(a), message))
    return EXIT_BLOCKED


def _dry_feature(a, ns):
    """--dry-run: walk every open phase in order; nothing is planned, run or marked."""

    for p in (x for x in pf.read_phases(ns) if x["status"] != "done"):
        folder = os.path.join(pf.feature_dir(a), "phases", p["dir"])
        planned = os.path.exists(pf.tasks_path(folder)) and not early_plan_state.holds_record(folder)
        print(
            f"== phase {p['dir']}: {p['goal']} (after {', '.join(p['depends']) or 'nothing'})"
            + ("" if planned else "  NOT PLANNED: an architect session would plan it first")
        )
        if planned:
            cli_wave.dry_walk(Run.of(a).at(stage=pf.stage_of(a.feature, p)))
        print(f"   then done_when: {p['done_when']}")
    phases = pf.read_phases(ns)
    if phases and not any(pf.is_finish_dir(x["dir"]) for x in phases):
        print(
            entry.banner(
                f"phase {int(phases[-1]['dir'][:2]) + 1:02d}-finish: the driver adds it: tests, audits, {MASTER_BRANCH} merge, push, cleanup, feature retro"
            )
        )
    return 0


def _feature_audited(a) -> bool:
    """-> True when any phase of the feature dispatched or reported an audit step (a step id with the `audit-` prefix). A feature with no audit step files its
    leftover nits at the finish."""
    fd = pf.feature_dir(a)
    logs = glob.glob(os.path.join(fd, PHASES_DIR, "*", ORCH_LOG))
    if os.path.exists(os.path.join(fd, ORCH_LOG)):  # a single-stage feature keeps its log in the feature folder itself
        logs.append(os.path.join(fd, ORCH_LOG))
    return any(str(e.get("task", "")).startswith(AUDIT_STEP_PREFIX) for log in logs for e in read_jsonl(log) if e.get("ev") in (EV_DISPATCH, EV_REPORT))


def _file_leftover_nits(a) -> None:
    """A feature that finished with no audit step (a `no-audit` flag, or no audit phase ran): file each leftover nits item as an open `nit` backlog entry, src
    the report id (nits_store.file_feature_nits). A store error is logged there and the finish goes on."""
    if _feature_audited(a):
        return
    filed = nits_store.file_feature_nits(a.dir, a.feature, backlog_store(a.dir, os.environ))
    if filed:
        print(f"feature {a.feature}: no audit ran: filed {len(filed)} leftover nit(s) into the backlog")


def _pick_phase(a, ns):
    """-> (next open phase, None), or (None, exit code) when the feature is finished or stuck."""
    if broken := broken_phase_rows(read_text(pf.plan_path(ns))):  # an unread row would show as an unmet dependency of the next phase
        return None, block(a, "; ".join(broken))
    phases = pf.read_phases(ns)
    if not phases:
        d = pf.feature_dir(a)
        if not os.path.exists(os.path.join(d, PLAN_FILE)) and not os.path.exists(pf.tasks_path(d)):
            return None, block(a, f"no plan: run plan.py run first (neither {PLAN_FILE} nor {TASKS_FILE} in .work/{a.feature})")
        return None, block(a, f"no phases in .work/{a.feature}/{PLAN_FILE}")
    phase = pf.next_open_phase(phases)
    if phase is not None:
        return phase, None
    left = [p["dir"] for p in phases if p["status"] != "done"]
    if left:
        return None, block(a, f"phases {', '.join(left)} wait on a dependency that is not done")
    print(f"feature {a.feature}: all {len(phases)} phases done")
    _file_leftover_nits(a)
    return None, 0


def _record_base(a, folder, phase):
    """Write `base.txt` (the work branch head at the phase start) once; audit context and recall measure the phase from it. Not for the finish phase: it audits
    the whole feature against the release branch."""
    f = os.path.join(folder, "base.txt")
    if pf.is_finish_dir(phase["dir"]) or os.path.exists(f):
        return
    cfg = project(a.dir)
    r = gitx.run(repo_dir(a.dir, cfg), "rev-parse", "--verify", "-q", work_branch(cfg, getattr(a, "feature", None) or a.stage))
    if r.returncode == 0 and r.stdout.strip():
        write_text(f, r.stdout.strip() + "\n")


def _run_phase(a, phase, children: early_plan_children.PlannerChildren | None = None):
    """Plan (when needed), run and close one phase. -> None when it is done, else the exit code.
    CHILDREN is shared by all phases of a run: a planner started in one phase is reaped at the next (None: a set of its own)."""
    children = children or early_plan_children.PlannerChildren()

    folder = os.path.join(pf.feature_dir(a), "phases", phase["dir"])
    stage_name = pf.stage_of(a.feature, phase)
    if pf.is_finish_dir(phase["dir"]) and not os.path.exists(pf.tasks_path(folder)):
        os.makedirs(folder, exist_ok=True)
        write_text(
            pf.tasks_path(folder),
            f"# {stage_name}\n\nThe closing phase: no tasks of its own. It runs the tests, audits, "
            f"{MASTER_BRANCH} merge, push, index, cleanup and the feature retro for all "
            f"phases before it.\n",
        )
    if early_plan_state.holds_record(folder):
        early_plan_recheck.recheck(phase, folder, early_plan_recheck.real_seams(a, children.reap))
    if not os.path.exists(pf.tasks_path(folder)):
        print(entry.banner(f"planning {stage_name}"))
        problems = plan_phase(a, phase)
        if problems:
            return block(a, f"phase {phase['dir']} could not be planned cleanly:\n" + "\n".join(problems[:10]))
    _record_base(a, folder, phase)
    print(entry.banner(f"running {stage_name}"))
    rc = cli_wave.cmd_run(Run.of(a).at(stage=stage_name), on_closing=early_plan_trigger.hook(partial(early_plan_trigger.spawn_planner, track=children.track)))
    if rc:
        return rc  # 3 limit, 4 asks the lead (also the last phase's master-merge pause)
    skip_note = acceptance_skips.nothing_made(a.dir, a.feature, phase["dir"], repo_dir(a.dir, project(a.dir)), work_branch(project(a.dir), a.feature))
    manual = manual_tag(phase["done_when"]) if skip_note is None else None
    if manual is not None:
        return block(a, f"phase {phase['dir']}: {BACKLOG_MANUAL_BLOCK} (not run by the driver): {manual}\nWhen it holds, mark the phase done and rerun.")
    ok, out = run_done_when(a, phase) if skip_note is None else (True, "")
    if not ok:
        return block(a, f"phase {phase['dir']}: done_when failed: `{phase['done_when']}`\n{out}")
    mark_phase_done(Run(dir=a.dir, feature=a.feature), phase["dir"])
    print(entry.banner(f"phase {phase['dir']} done" + ("" if skip_note is None else f": every task was skipped, done_when not run ({skip_note or 'no note'})")))
    # the phase stays done: a relaunch after the sync continues with the next phase
    if msg := _install_then_restart(a):
        return block(a, msg)
    return None


def _install_then_restart(a) -> str | None:
    """Check the installed pipeline after a phase merge (sync when set). Installed tools that changed since the driver started
    (this sync or an earlier change) re-exec it once the check passed.
    -> the block text when the check fails, else None."""
    if not feature_install.install_check_due(a):
        return None
    tools_before = getattr(a, "tools_baseline", None) or driver_reexec.tools_fingerprint()  # the tools this process started with
    if msg := feature_install.install_check(a):
        return msg
    if driver_reexec.tools_fingerprint() != tools_before:
        print(entry.banner("installed tools changed: relaunch the driver"))
        driver_reexec.reexec_process()
    return None


def _single_stage(a, ns):
    """A small plan: TASKS.md in the feature folder and no phases in Plan.md."""
    return not pf.read_phases(ns) and os.path.exists(pf.tasks_path(pf.feature_dir(a)))


def cmd_feature(a) -> int:
    if a.dry_run:
        return _feature(a)
    os.makedirs(pf.feature_dir(a), exist_ok=True)
    lock = os.path.join(pf.feature_dir(a), FEATURE_LOCK)
    if not cli_wave.take_lock(lock):
        print(f"blocked: wave.py feature already runs {a.feature} ({lock})")
        return EXIT_BLOCKED
    try:
        if msg := loop_lock_refusal(a.dir, os.environ.get(ENV_BACKLOG_BATCH)):  # the loop locks the project folder, not its `repo` subfolder
            print(msg)
            return EXIT_BLOCKED
        return _feature(a)
    finally:
        cli_wave.release_lock(lock)


def _ready_to_run(a) -> int | None:
    """The checks before any phase runs: index preflight, clean tree, green base, work branch. -> EXIT_BLOCKED when one stops, else None."""
    from search.strata import preflight

    preflight()
    if msg := dirty_block(a):
        print(msg)
        return EXIT_BLOCKED
    if msg := red_base_block(a):
        print(msg)
        return EXIT_BLOCKED
    pr_ops.sweep_before_branch(a)
    if msg := ensure_work_branch(a, a.feature):
        print(msg)
        return EXIT_BLOCKED
    return None


def _feature(a):
    if rc := _ready_to_run(a):
        return rc
    ns = Run(dir=a.dir, feature=a.feature)
    if not a.dry_run and pf.ensure_finish(ns):
        print(entry.banner(f"added the closing phase to .work/{a.feature}/{PLAN_FILE}"))
    if _single_stage(a, ns):
        stage = Run.of(a).at(stage=a.feature)
        print(entry.banner(f"single-stage plan: running {a.feature}"))
        if a.dry_run:
            return cli_wave.dry_walk(stage)
        rc = cli_wave.cmd_run(stage)
        if rc == 0:
            _file_leftover_nits(a)
        return rc
    if a.dry_run:
        return _dry_feature(a, ns)
    children = early_plan_children.PlannerChildren()
    while True:
        phase, rc = _pick_phase(a, ns)
        if phase is None:
            return rc
        rc = _run_phase(a, phase, children)
        if rc:
            return rc


def cmd_feature_alias(a):
    """The old form `feature --feature F`: one note line, then the entry form `run F`."""
    print(entry.alias_line(f"feature --feature {a.feature}", f"run {a.feature}"))
    return cmd_feature(a)


def add_feature_command(sub) -> None:
    p = sub.add_parser("feature")
    p.add_argument("--feature", required=True)
    p.add_argument("--dir", default=default_dir())
    entry.add_run_flags(p)
    p.set_defaults(fn=cmd_feature_alias)
    early_plan_child.add_plan_early_command(sub, plan_phase)
    run = sub.choices.get("run")  # the NAME form of run goes to the feature entry (cli_wave cannot import this module)
    if run is not None:
        run.set_defaults(on_name=cmd_feature)
