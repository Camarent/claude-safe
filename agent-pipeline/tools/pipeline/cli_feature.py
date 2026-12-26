"""`cs-wave feature --feature F`: run a big plan (Plan.md with phases) phase after phase.

For each open phase, in dependency order: plan its tasks when TASKS.md is missing (one architect session, so a later phase sees what earlier ones built),
run the stage like `cs-wave run` does, run the phase's `done_when` command, mark the phase done. Stops and returns to the lead (exit 4) on any block:
planning that does not check out, a stage that asks the lead (the last phase ends with the master-merge pause), a failed `done_when`. Exit 3: a limit of the stage run
was hit. Re-running continues where it stopped: the state lives in each phase's .work folder and in Plan.md. --dry-run prints what would happen and changes nothing."""

import glob
import os
import subprocess
import sys
import time

from . import (
    claude,
    cli_wave,
    driver_probe,
    entry,
    gitx,
    metrics,
    nits_store,
    plan_check,
    plan_check_stage,
    plan_review,
    plan_syntax,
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
from .cli_plan import mark_phase_done
from .configuration import (
    AUDITS_DIR,
    BACKLOG_MANUAL_BLOCK,
    BLOCKED_FILE,
    CARRIED_NOT_NEEDED,
    CARRIED_SECTION,
    DEVIATION_TAG,
    DOCS_STALE_TAG,
    ENV_BACKLOG_BATCH,
    ENV_GATE_KIND,
    ENV_NO_CONTEXT,
    EV_DISPATCH,
    EV_REPORT,
    EXIT_BLOCKED,
    FAIL,
    FEATURE_LOCK,
    GATE_KIND_FULL,
    GATE_TIMEOUT_S,
    LONG_CMD_TIMEOUT_S,
    ORCH_LOG,
    PHASES_DIR,
    PLAN_FILE,
    PLAN_REVIEW_GAPS_FILE,
    PLAN_REVIEW_REPORT_FILE,
    REPORTS_DIR,
    RETRO_DIR,
    SLOW_SUITE_FILE,
    project,
    repo_dir,
    test_env,
    work_branch,
)
from .configuration.verdicts import AUDIT_STEP_PREFIX, PLAN_REVIEWER
from .context_fallback import context_fallback
from .ctx import Ctx
from .plan_gate_cmd import full_gate_problem
from .plan_rules_done import manual_tag
from .plan_run import PLAN_FIX
from .run import Run
from .stagedir import resolve_stage
from .tasks import parse_flags
from .util import TOOLS, default_dir, read_jsonl, read_text, script_timeout, swallowed, write_text


def ctx_path(a, phase) -> str:
    return os.path.join(pf.feature_dir(a), "phases", phase["dir"], "plan-context.md")


def ctx_sentence(a, phase) -> str:
    if not os.path.exists(ctx_path(a, phase)):
        return ""
    return f"Read .work/{a.feature}/phases/{phase['dir']}/plan-context.md first: a script-made digest (decisions, what earlier phases merged, likely files); treat it as hints to verify, not as truth. "


def carried_sentence(a, phase) -> str:
    """For a phase after the first: the rule to read the earlier phases' reports, audits and TASKS.md, and to write the carried-items section. "" for the first phase."""
    from .phase_context import earlier_rows

    earlier = earlier_rows(pf.feature_dir(a), phase)
    if not earlier:
        return ""
    where = ", ".join(f"{PHASES_DIR}/{r['dir']}/{REPORTS_DIR}" for r in earlier)
    audits = ", ".join(f"{PHASES_DIR}/{r['dir']}/{AUDITS_DIR}" for r in earlier)
    return (
        f"Before you plan, read what the earlier phases left: the {FAIL}, {DEVIATION_TAG} and {DOCS_STALE_TAG} lines of their reports ({where}), their audits ({audits}), "
        f"and their TASKS.md (the context digest, when given above, summarizes them; verify it). Then write a `## {CARRIED_SECTION}` section in this phase's TASKS.md: one bullet per item carried from them, "
        f"either a task of this phase (`- task-N ...`) or `- {CARRIED_NOT_NEEDED} reason`. plan.py check rejects a later phase TASKS.md without that section. "
    )


def repo_phase(a, phase) -> dict:
    """PHASE with its `paths` made repo-root-relative: Plan.md names them from the workspace (`myrepo/src`), but the planner's context and the devs see the repo root (worktree root), so the repo prefix must not leak into task files."""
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
    S = pf.stage_of(a.feature, phase)
    phase = repo_phase(a, phase)
    return (
        f"Plan ONE phase of the big plan in .work/{a.feature}/Plan.md: phase `{phase['dir']}`, goal: {phase['goal']}. It owns the paths {', '.join(phase['paths']) or '(see Plan.md)'}; "
        f"done when: `{phase['done_when']}`. {ctx_sentence(a, phase)}Earlier phases are already built and merged into the work branch: read what they left (git log, their TASKS.md under .work/{a.feature}/phases/) "
        f"so this phase builds on it. {carried_sentence(a, phase)}Write the stage with plan.py as `--stage {S}`: `stage-init` (pass only the flags this phase needs, such as ui or docs; do not copy the flags line of an earlier phase and never add no-audit, no-push or other no-* flags: the pipeline decides audits and the publish tail from the phase order), then one `task` per unit of work, "
        f"parallel only when paths do not overlap, then `plan.py check --stage {S}` until it prints OK. "
        f"SYNTAX (the flags of these subcommands, read from the plan.py parser; use these):\n{plan_syntax.usage_text(plan_parser())}"
        "Reply `VERDICT: DONE` or `VERDICT: BLOCKED` with the reason." + NAV
    )


def plan_phase(a, phase) -> list[str]:
    """Architect session for one phase. -> problems list ([] = planned and valid)."""
    folder = os.path.join(pf.feature_dir(a), "phases", phase["dir"])
    print(progress.phase_line(folder, "planning started: building the phase context"), flush=True)
    t = time.time()
    phase_ctx(a, phase)
    print(progress.phase_line(folder, f"phase context done in {time.time() - t:.0f}s, architect planning"), flush=True)
    res = session_mod.session_of(a)(claude.claude_args("architect", None, None, plan_prompt(a, phase)), a.dir, None)
    if not os.path.exists(pf.tasks_path(folder)):
        why = ""
        if res.get("denials"):
            why += "; permission denied: " + " | ".join(res["denials"])
        if res.get("result"):
            why += "; session said: " + res["result"][:200].replace("\n", " ")
        return [f"{phase['dir']}: the architect wrote no TASKS.md{why}"]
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
            claude.claude_args(PLAN_REVIEWER, model, None, plan_review.build_prompt(k, a.feature, report_path, ui=ui)), a.dir, None, role=PLAN_REVIEWER
        )
        return read_text(report_path)

    def fix(report) -> None:
        note = f"\n\nThe plan review found these gaps; fix them in the task files and run `plan.py check --stage {pf.stage_of(a.feature, phase)}` until it prints OK:\n{report}"
        session_mod.session_of(a)(claude.claude_args("architect", None, None, plan_prompt(a, phase) + note), a.dir, None, role=PLAN_FIX)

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
    """-> (ok, tail of output). Runs the phase's done_when in the repo folder with the project's test_env. A full project check runs under the full-gate script limit and is marked with the full gate kind; any other done_when runs under GATE_TIMEOUT_S."""
    cfg = project(a.dir)
    repo = repo_dir(a.dir, cfg)
    env = {**os.environ, **test_env(cfg, a.dir)}
    full = full_gate_problem(phase["done_when"], cfg) is not None
    limit = script_timeout() if full else GATE_TIMEOUT_S
    if full:
        env[ENV_GATE_KIND] = GATE_KIND_FULL
    _warn_slow_done_when(a, phase, limit)
    try:
        r = subprocess.run(phase["done_when"], shell=True, cwd=repo, env=env, capture_output=True, text=True, timeout=limit, check=False)  # noqa: S602  # runs a command from the plan  # nosec B602  # runs a command from the plan, authored by the architect; the pipeline trusts the plan
        return r.returncode == 0, (r.stdout + r.stderr)[-600:]
    except (OSError, subprocess.SubprocessError) as e:
        return False, str(e)


def block(a, message) -> int:
    write_text(os.path.join(pf.feature_dir(a), BLOCKED_FILE), message + "\n")
    print(entry.blocked_line(pf.feature_dir(a), message))
    return EXIT_BLOCKED


def _dry_feature(a, ns):
    """--dry-run: walk every open phase in order; nothing is planned, run or marked."""

    for p in (x for x in pf.read_phases(ns) if x["status"] != "done"):
        folder = os.path.join(pf.feature_dir(a), "phases", p["dir"])
        planned = os.path.exists(pf.tasks_path(folder))
        print(
            f"== phase {p['dir']}: {p['goal']} (after {', '.join(p['depends']) or 'nothing'})"
            + ("" if planned else "  NOT PLANNED: an architect session would plan it first")
        )
        if planned:
            cli_wave.dry_walk(Run.of(a).at(stage=pf.stage_of(a.feature, p)))
        print(f"   then done_when: {p['done_when']}")
    phases = pf.read_phases(ns)
    if phases and not any(pf.is_finish_dir(x["dir"]) for x in phases):
        print(entry.banner(f"phase {int(phases[-1]['dir'][:2]) + 1:02d}-finish: the driver adds it: tests, audits, master merge, push, cleanup, feature retro"))
    return 0


def _feature_audited(a) -> bool:
    """-> True when any phase of the feature dispatched or reported an audit step (a step id with the `audit-` prefix). A feature with no audit step files its leftover nits at the finish."""
    fd = pf.feature_dir(a)
    logs = glob.glob(os.path.join(fd, PHASES_DIR, "*", ORCH_LOG))
    if os.path.exists(os.path.join(fd, ORCH_LOG)):  # a single-stage feature keeps its log in the feature folder itself
        logs.append(os.path.join(fd, ORCH_LOG))
    return any(str(e.get("task", "")).startswith(AUDIT_STEP_PREFIX) for log in logs for e in read_jsonl(log) if e.get("ev") in (EV_DISPATCH, EV_REPORT))


def _file_leftover_nits(a) -> None:
    """A feature that finished with no audit step (a `no-audit` flag, or no audit phase ran): file each leftover nits item as an open `nit` backlog entry, src the report id (nits_store.file_feature_nits). A store error is logged there and the finish goes on."""
    if _feature_audited(a):
        return
    filed = nits_store.file_feature_nits(a.dir, a.feature, backlog_store(a.dir, os.environ))
    if filed:
        print(f"feature {a.feature}: no audit ran: filed {len(filed)} leftover nit(s) into the backlog")


def _pick_phase(a, ns):
    """-> (next open phase, None), or (None, exit code) when the feature is finished or stuck."""
    phases = pf.read_phases(ns)
    if not phases:
        d = pf.feature_dir(a)
        if not os.path.exists(os.path.join(d, PLAN_FILE)) and not os.path.exists(pf.tasks_path(d)):
            return None, block(a, f"no plan: run plan.py run first (neither Plan.md nor TASKS.md in .work/{a.feature})")
        return None, block(a, f"no phases in .work/{a.feature}/Plan.md")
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
    """Write `base.txt` (the work branch head at the phase start) once; audit context and recall measure the phase from it. Not for the finish phase: it audits the whole feature against the release branch."""
    f = os.path.join(folder, "base.txt")
    if pf.is_finish_dir(phase["dir"]) or os.path.exists(f):
        return
    cfg = project(a.dir)
    r = gitx.run(repo_dir(a.dir, cfg), "rev-parse", "--verify", "-q", work_branch(cfg, getattr(a, "feature", None) or a.stage))
    if r.returncode == 0 and r.stdout.strip():
        write_text(f, r.stdout.strip() + "\n")


WORK_BRANCH_PLACEHOLDER = "{work_branch}"  # in pipeline_install_check: replaced by the project's work branch name


def _run_install_cmd(cmd: str, branch: str, repo: str, run) -> subprocess.CompletedProcess:
    """Run one pipeline_install_* command in REPO with the work branch name in place of the placeholder."""
    return run(cmd.replace(WORK_BRANCH_PLACEHOLDER, branch), shell=True, cwd=repo, capture_output=True, text=True, timeout=LONG_CMD_TIMEOUT_S, check=False)  # noqa: S604  # the command is set by the project's pipeline.json  # nosec B602,B604  # the command is set by the project's pipeline.json, not by user input


def _install_branch(cfg, repo: str, own: str) -> str:
    """The work branch name for the placeholder; the release branch once the work branch is gone (the last phase merged and removed it)."""
    branch = work_branch(cfg, own)
    if gitx.run(repo, "rev-parse", "--verify", "-q", f"refs/heads/{branch}").returncode == 0:
        return branch
    return cfg["branch_release"]


def _install_block(repo: str, branch: str, r: subprocess.CompletedProcess) -> str:
    tail = (r.stdout + r.stderr).splitlines()[-5:]
    sync = "scripts/sync-claude-config.sh --apply"
    # --apply refuses a checkout that is not on master: name the stage branch when it is the checked-out one.
    if gitx.try_text(repo, "branch", "--show-current").strip() == branch:
        sync += f" --ref {branch}"
    return f"installed pipeline older than repo: sync ({sync}), then relaunch\n" + "\n".join(tail)


def install_check(a, run=subprocess.run) -> str | None:
    """-> None when the installed pipeline matches the repo or the check is off (`pipeline_install_check`), else the block text. Exit 0 = match; any other exit = older or unknown. A failed check runs `pipeline_install_sync` (when set) and checks again; a failed sync or a check still failing blocks."""
    cfg = project(a.dir)
    cmd = cfg.get("pipeline_install_check")
    if not cmd:
        return None
    own = getattr(a, "feature", None) or a.stage
    if rival := driver_probe.other_driver(a.dir, own):  # a driver of another stage switches branches in the main checkout: the sync would race it
        print(f"install check skipped: driver of {rival} running")
        return None
    repo = repo_dir(a.dir, cfg)
    sync = cfg.get("pipeline_install_sync")
    branch = _install_branch(cfg, repo, own) if sync else work_branch(cfg, own)
    r = _run_install_cmd(cmd, branch, repo, run)
    if r.returncode == 0:
        return None
    if sync:
        s = _run_install_cmd(sync, branch, repo, run)
        if s.returncode != 0:
            return _install_block(repo, branch, s)
        r = _run_install_cmd(cmd, branch, repo, run)
        if r.returncode == 0:
            return None
    return _install_block(repo, branch, r)


def _run_phase(a, phase):
    """Plan (when needed), run and close one phase. -> None when it is done, else the exit code."""

    folder = os.path.join(pf.feature_dir(a), "phases", phase["dir"])
    S = pf.stage_of(a.feature, phase)
    if pf.is_finish_dir(phase["dir"]) and not os.path.exists(pf.tasks_path(folder)):
        os.makedirs(folder, exist_ok=True)
        write_text(
            pf.tasks_path(folder),
            f"# {S}\n\nThe closing phase: no tasks of its own. It runs the tests, audits, master merge, push, index, cleanup and the feature retro for all phases before it.\n",
        )
    if not os.path.exists(pf.tasks_path(folder)):
        print(entry.banner(f"planning {S}"))
        problems = plan_phase(a, phase)
        if problems:
            return block(a, f"phase {phase['dir']} could not be planned cleanly:\n" + "\n".join(problems[:10]))
    _record_base(a, folder, phase)
    print(entry.banner(f"running {S}"))
    rc = cli_wave.cmd_run(Run.of(a).at(stage=S))
    if rc:
        return rc  # 3 limit, 4 asks the lead (also the last phase's master-merge pause)
    manual = manual_tag(phase["done_when"])
    if manual is not None:
        return block(a, f"phase {phase['dir']}: {BACKLOG_MANUAL_BLOCK} (not run by the driver): {manual}\nWhen it holds, mark the phase done and rerun.")
    ok, out = run_done_when(a, phase)
    if not ok:
        return block(a, f"phase {phase['dir']}: done_when failed: `{phase['done_when']}`\n{out}")
    mark_phase_done(Run(dir=a.dir, feature=a.feature), phase["dir"])
    print(entry.banner(f"phase {phase['dir']} done"))
    # the phase stays done: a relaunch after the sync continues with the next phase
    if _install_check_due(a) and (msg := install_check(a)):
        return block(a, msg)
    return None


def _install_check_due(a) -> bool:
    """-> True after a phase merge while a phase is open; after the last one too when `pipeline_install_sync` is set, so the installed copy gets the merged code."""
    if pf.next_open_phase(pf.read_phases(Run(dir=a.dir, feature=a.feature))) is not None:
        return True
    return bool(project(a.dir).get("pipeline_install_sync"))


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


def _feature(a):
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
    ns = Run(dir=a.dir, feature=a.feature)
    if not a.dry_run and pf.ensure_finish(ns):
        print(entry.banner(f"added the closing phase to .work/{a.feature}/Plan.md"))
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
    while True:
        phase, rc = _pick_phase(a, ns)
        if phase is None:
            return rc
        rc = _run_phase(a, phase)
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
    run = sub.choices.get("run")  # the NAME form of run goes to the feature entry (cli_wave cannot import this module)
    if run is not None:
        run.set_defaults(on_name=cmd_feature)
