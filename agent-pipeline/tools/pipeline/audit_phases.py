"""Audit machinery: the security-audit trigger, the audit steps and rounds, and the bounded fix cycle."""

import os
import shlex
from collections.abc import Iterator

from . import gitx, plan_files, pr_mode
from .audit_batch import COMBINED_FLAG, combined_audit, combined_clause
from .audit_format import audit_base, audit_prompt, newest_findings, stage_range, stage_work_branch
from .audit_intake import SEC_RUNS_FLAG, audit_report_name, nits_clause, nits_rerun, opus_gap, sec_runs
from .audit_sec import sec_audit_needed
from .audit_stale import STALE_AUDIT_KEY, stale_audit_keys
from .audit_web_phases import UI_SHOTS_FLAG, has_ux_block, ui_e2e_finding, ui_shots_info, ui_shots_round_folder, ui_shots_step, ux_shots_step
from .briefs import leads_for, read_head, tail
from .briefs_text import NAV
from .configuration import (
    AUDIT_ESCALATE_SUFFIX,
    AUDITOR_ESCALATE,
    AUDITOR_ESCALATE_MODEL,
    AUDITOR_START_MODEL,
    BLOCKED,
    CLEAN,
    CLEANUP_STEP,
    DONE,
    ESCALATE,
    EV_REPORT,
    EV_RETRY,
    EV_SKIP,
    FIX_ROUNDS_MAX,
    FIXES,
    FRESHNESS_AUDITOR,
    MODEL_HAIKU,
    MODEL_OPUS,
    MODEL_SONNET,
    PLAN_CONTEXT_FILE,
    REPORT_ONLY_FIX_ROUNDS,
    REQUEST_FILE,
    SKIPPED,
    STALE_REPORT_NOTE,
    STALE_RETRY_STEP,
    UI_SHOTS_CMD_KEY,
    UX_SKIP_STEP,
    WIRING_DIRS_KEY,
    WORK_DIR,
    allowed,
    tool_cmd,
)
from .entry import name_of_stage
from .phase_context import brief_digest
from .steps_history import history
from .steps_phase import last_verdict, step
from .task_text import is_audit_fix
from .util import append_event, paths, read_text, work_path, write_text


def stage_changed_names(a, cfg, audit_dir) -> list[str]:
    """Paths the stage changed (base..work branch), by git; [] when git gives none."""
    return gitx.try_text(audit_dir, "-c", "core.quotepath=off", "diff", "-M", "--name-only", f"{audit_base(a, cfg)}...{stage_work_branch(a, cfg)}").splitlines()


def block_args(a, cfg, audit_dir) -> str:
    """CLI args for audit_context.py: the plan-vs-changes file and the changed paths of the block (base..work branch),
    so only their rows are inlined; "" when git gives no paths."""
    names = [n for n in stage_changed_names(a, cfg, audit_dir) if n and "," not in n]
    if not names:
        return ""
    return f" --plan-vs-changes .work/{a.stage}/audits/plan-vs-changes.md --block {shlex.quote(','.join(names))}"


def last_report(evs, sid) -> str:
    """Path of the latest report of a step, "" when none."""
    return next((e["file"] for e in reversed(history(evs, sid)) if e["ev"] == EV_REPORT), "")


FIX_CITE_NOTE = (
    " Tasks and docs that move code cite it by symbol, never by file:line: a line cite goes stale when the code moves (a stale line cite failed pr-ready)."
)


def fix_step(a, tasks, sid, reports, what, key, why) -> dict:
    """Architect step that turns a failed check into fix tasks: appended to TASKS.md with a `Depends:` line per task file,
    then run by the normal dispatch (dev -> reviewer -> merger)."""
    S = a.stage
    stage_dir = os.path.join(a.dir, WORK_DIR, S)
    req = read_text(os.path.join(stage_dir, REQUEST_FILE))
    digest = f" Digest of the request and the plan context (1 KB): {brief_digest(req, read_text(os.path.join(stage_dir, PLAN_CONTEXT_FILE)))}" if req else ""
    return step(
        sid,
        "architect",
        None,
        f"Stage {S}: {what} Reports: {', '.join(reports)}. Split what is wrong into fix tasks exactly as you plan a stage: append the entries "
        f"to .work/{S}/TASKS.md in the format it already uses (task numbers after the last existing one, "
        f"the driver chooses models, every task starts on Haiku), write the task-N.md files, and give each fix task file a "
        f"`Depends:` line naming the task ids it needs (`Depends: none` when it is independent). Do not touch existing rows. Skip nits. "
        f"Every fix task file gets the header line `Audit-fix: yes` (the arch audit then never counts it as the stage's e2e task). "
        f"If the report shows the tool or environment failed (browser did not start, server unreachable, toolchain missing) "
        f"and not a defect in the change, plan nothing and reply BLOCKED."
        + digest
        + STALE_REPORT_NOTE.format(retry=f"{tool_cmd('orch.py')} retry {name_of_stage(S)} --step {STALE_RETRY_STEP}")
        + FIX_CITE_NOTE
        + NAV
        + leads_for(a, key, " ".join(read_head(a, os.path.basename(r), 500) for r in reports))
        + tail(a, "{rid}", allowed(DONE, BLOCKED), "a 3-line summary naming the new tasks"),
        {DONE},
        None,
        why,
    )


def save_audit_reply(stage_dir, task, reply) -> str | None:
    """Save the auditor's reply as `audits/<report>` when the auditor left that file missing or empty,
    so a re-audit can read it. -> the path written, else None."""
    name = audit_report_name(task)
    if not name or not (reply or "").strip():
        return None
    path = work_path(stage_dir, name, create=True)
    if read_text(path).strip():
        return None
    write_text(path, reply)
    return path


def audit_dir_of(a, cfg) -> str:
    cands = (
        ([os.path.join(a.dir, cfg["repo"])] if cfg["repo"] else [])
        + [a.dir]
        + [os.path.join(a.dir, d) for d in sorted(os.listdir(a.dir)) if os.path.isdir(os.path.join(a.dir, d, ".git"))]
    )  # configured repo, else the run dir, else the first repo below it (orch runs from the workspace root)
    return next((d for d in cands if read_text(os.path.join(d, cfg["audit_file"]))), a.dir)


def _audit_effort_model(flags, ag, suffix, small):
    """-> (effort, model) of one audit step."""
    if ag == FRESHNESS_AUDITOR:  # docs check: always Haiku, whatever the effort flags
        return "low", MODEL_HAIKU
    cheap = bool(suffix) and ag != "ux-reviewer" and small
    effort = (
        ("low" if suffix else None) if ag == "ux-reviewer" else "low" if cheap else flags["effort"]
    )  # sec/arch effort: owner/lead flag, default = frontmatter (medium)
    model = (
        {"": MODEL_SONNET, "-2": MODEL_HAIKU, "-3": MODEL_HAIKU}[suffix]
        if ag == "ux-reviewer"
        else MODEL_HAIKU
        if cheap
        else MODEL_OPUS
        if effort == "high"
        else AUDITOR_START_MODEL.get(ag, MODEL_SONNET)
    )  # ux: Sonnet first pass, Haiku re-check; sec and arch: Sonnet, Opus on `audit-high` or after their ESCALATE (`_escalated_steps`)
    return effort, model


def _audit_step(a, cfg, flags, has_audit_md, small, k, ag, ok, suffix="", why="all base tasks done, merged and tested", esc=False):
    """One audit step. esc: the Opus rerun after the first pass said ESCALATE (id `k` + escalate suffix, same report file)."""
    effort, model = _audit_effort_model(flags, ag, suffix, small)
    if esc:
        model = AUDITOR_ESCALATE_MODEL
    elif model == MODEL_OPUS:  # Opus from the effort flag: a logged route too (routing_log.unlogged_routes)
        why = f"route: audit effort high -> opus; {why}"
    audit_dir = audit_dir_of(a, cfg)
    step_id = k + suffix + (AUDIT_ESCALATE_SUFFIX if esc else "")
    return step(
        step_id,
        ag,
        model,
        audit_prompt(a, cfg, flags, has_audit_md, k, ag, suffix, effort, esc, rng=stage_range(a, cfg, audit_dir), findings=newest_findings(a, audit_dir))
        + combined_clause(flags, ag)
        + nits_clause(a.dir, a.stage, ag, flags, audit_report_name(step_id)),  # the nits items routed to this audit
        ok,
        effort,
        why
        + (
            f"; effort high: {flags['why']}" if effort == "high" else "; effort low (small, non-risky stage)" if effort == "low" and ag != "ux-reviewer" else ""
        ),
    )


def _audit_tool_phases(a, cfg, flags, audit_dir, has_audit_md):
    """Script steps before the audits: extra tools, then (when AUDIT.md has an `audit-tools` block) the tool run and its context."""
    S = a.stage
    yield [
        step(
            "tools-check",
            "script",
            None,
            f"{tool_cmd('xtools.py')} check --install --proj {shlex.quote(audit_dir)} "
            f"--needed-by {shlex.quote(os.path.join(audit_dir, cfg['audit_file']))} --stage-dir .work/{S}{' --browser' if flags['ui'] else ''} "
            f"--report .work/{S}/audits/tools-check.md",
            {DONE},
            None,
            "before the audits: extra tools present",
        )
    ]
    if cfg.get(WIRING_DIRS_KEY):  # no wiring_dirs in pipeline.json: no orphan check
        yield [
            step(
                "orphan-check",
                "script",
                None,
                f"{tool_cmd('pipeline/plan_wiring_orphans.py')} --workspace {shlex.quote(os.path.abspath(a.dir))} "
                f"--base {audit_base(a, cfg)} --out .work/{S}/audits/orphans.md",
                {DONE},
                None,
                "after the last task: new source files that nothing imports, by script (a finding never blocks)",
            )
        ]
    if has_audit_md:  # no model: the audit tools run once, the auditors read the compact result
        yield [
            step(
                "audit-run",
                "script",
                None,
                f"{tool_cmd('audit/audit_run.py')} {shlex.quote(audit_dir)} --base {audit_base(a, cfg)} --verdict",
                {DONE},
                None,
                "before the audits: run the audit tools once, quietly",
            )
        ]
        yield [
            step(
                "audit-enrich",
                "script",
                None,
                f"{tool_cmd('audit/audit_enrich.py')} {shlex.quote(audit_dir)} --verdict",
                {DONE},
                None,
                "after audit-run: check unused-code findings with lp nav refs (best effort, tags only)",
            )
        ]
        yield [
            step(
                "audit-context",
                "script",
                None,
                f"{tool_cmd('audit/audit_context.py')} {shlex.quote(audit_dir)} --base {audit_base(a, cfg)} "
                f"--head {stage_work_branch(a, cfg)} --out .work/{S}/audits/audit-context.md "
                f"--workspace {shlex.quote(os.path.abspath(a.dir))}{block_args(a, cfg, audit_dir)} --verdict",
                {DONE},
                None,
                "before the audits: what changed and who uses it, by script (best effort)",
            )
        ]


def reaudit_context_steps(a, cfg, audit_dir, has_audit_md, suffix) -> list[dict]:
    """-> script steps that rebuild audit-context.md (when AUDIT.md has audit tools) and plan-vs-changes.md
    after the fix commits, before the re-audit (step ids carry SUFFIX; same output files)."""
    S = a.stage
    base, head, out = audit_base(a, cfg), stage_work_branch(a, cfg), f".work/{S}/audits"
    ws = shlex.quote(os.path.abspath(a.dir))
    sts = []
    if has_audit_md:
        cmd = (
            f"{tool_cmd('audit/audit_context.py')} {shlex.quote(audit_dir)} --base {base} --head {head} "
            f"--out {out}/audit-context.md --workspace {ws}{block_args(a, cfg, audit_dir)} --verdict"
        )
        sts.append(
            step("audit-context" + suffix, "script", None, cmd, {DONE}, None, "before the re-audit: context of the stage incl. the fix commits (best effort)")
        )
    cmd = (
        f"{tool_cmd('localmodel/plan_context.py')} stage {shlex.quote(audit_dir)} --stage-dir .work/{S} --base {base} "
        f"--head {head} --out {out}/plan-vs-changes.md --workspace {ws} --verdict"
    )
    sts.append(
        step("plan-vs-changes" + suffix, "script", None, cmd, {DONE}, None, "before the re-audit: planned tasks vs changed files after the fixes (best effort)")
    )
    return sts


def _fix_phases(a, cfg, flags, tasks, audit_dir, has_audit_md, small, bad, rnd=1):
    """Fix round for the audits that said FIXES, then those audits once more (-2); an audit that was CLEAN is never re-run."""
    S = a.stage
    prev = "" if rnd == 1 else f"-{rnd}"  # suffix of the audit reports that asked for these fixes
    suffix = f"-{rnd + 1}"  # suffix of the re-audit that follows
    reports = ", ".join(f".work/{S}/audits/{k}{prev}.md" for k, _ in bad)
    # The fixes are planned like any other work: architect adds tasks with their `Depends:` lines to TASKS.md; decide() then runs them
    # through the normal dispatch (dev -> reviewer -> merger) before it gets here again, and only the audits that asked run a second time.
    yield [
        fix_step(
            a,
            tasks,
            f"fix-plan-{rnd}",
            [f".work/{S}/audits/{k}{prev}.md" for k, _ in bad],
            f"the audits found blocker / should-fix items in {reports}.",
            f"fix-plan-{rnd}",  # the lead cache is per round: round 2 must not get round 1's leads
            f"{', '.join(k + prev for k, _ in bad)} said FIXES",
        )
    ]
    # After the fix tasks have run: every audit that said FIXES runs once more (-2); an audit that was CLEAN is never re-run.
    # The fixed screens are shot again into this round's folder (ui-shots-2), so the ux re-check judges the post-fix picture.
    if flags.get(UI_SHOTS_FLAG) and any(k == "audit-ux" for k, _ in bad):
        sid = f"ui-shots{suffix}"
        yield [
            ui_shots_step(a, audit_dir, "after the fixes: fresh screenshots of the changed UI for the ux re-check", sid, ui_shots_round_folder(S, suffix, cfg))
        ]
    # The ux-shots step needs a ux block in AUDIT.md: without one, ux_run.py has no flow to shoot and stops the stage.
    audit_md = read_text(os.path.join(audit_dir, cfg["audit_file"]))
    if any(k == "audit-ux" for k, _ in bad) and has_ux_block(flags, audit_md):
        yield [ux_shots_step(a, audit_dir, f"ux-shots{suffix}", "after the fixes: fresh screenshots for the ux re-check")]
    yield reaudit_context_steps(a, cfg, audit_dir, has_audit_md, suffix)
    yield [
        _audit_step(
            a,
            cfg,
            flags,
            has_audit_md,
            small,
            k,
            ag,
            {CLEAN, FIXES} if rnd == 1 else {CLEAN},  # after round 1 one more fix round is allowed; FIXES after the last one goes to the lead
            suffix,
            "asked for fixes: runs once more after they landed" + ("; fixes small: Haiku low" if small else "")
            if ag != "ux-reviewer"
            else "ux asked for fixes: cheap re-check",
        )
        for k, ag in bad
    ]


def stale_rerun(a, cfg, flags, has_audit_md, small, evs, bad, rnd) -> list[dict]:
    """Before fix plan ROUND (1 or 2): the BAD audits whose report names an older stage head are re-run
    on the current head (retry event first, so the step's history restarts).
    -> the re-run steps, [] when the fix plan may run (every report current, or the plan already ran)."""
    suffix = "" if rnd == 1 else f"-{rnd}"  # suffix of the reports that asked for these fixes, as in _fix_phases
    if any(e["ev"] == EV_REPORT for e in history(evs, f"fix-plan-{rnd}")):
        return []
    keys = stale_audit_keys(a, cfg, evs, bad, suffix)
    if not keys:
        return []
    log = paths(a)[1]
    for k in keys:
        e = {"ev": EV_RETRY, "task": k + suffix, STALE_AUDIT_KEY: True, "note": f"{k}{suffix}.md names an older stage head: re-run on the current head"}
        append_event(log, e)
        evs.append(e)
    # the context and plan-vs-changes slices rebuild on the current head first, so the re-run auditor reads them, not the older head's
    context = reaudit_context_steps(a, cfg, audit_dir_of(a, cfg), has_audit_md, suffix)
    return context + [
        _audit_step(a, cfg, flags, has_audit_md, small, k, ag, {CLEAN, FIXES}, suffix, "fix plan needs a report of the current stage head: re-run")
        for k, ag in bad
        if k in keys
    ]


def _first_audits(a, cfg, audit_dir, has_ux, combined=False):
    """The audits that run in parallel with arch on the first pass: sec unless the combined small-batch audit
    covers it or `sec_audit_paths` rules it out, ux when it applies, the docs freshness audit once per feature
    (its finish phase)."""
    fresh = cfg.get("docs_fresh_audit") and plan_files.is_finish_dir(a.stage.split("/")[-1])
    return (
        ([("audit-sec", "sec-auditor")] if not combined and sec_audit_needed(a, cfg, audit_dir) else [])
        + ([("audit-ux", "ux-reviewer")] if has_ux else [])
        + ([("audit-fresh", FRESHNESS_AUDITOR)] if fresh else [])
    )


def _escalated_steps(a, cfg, flags, has_audit_md, small, evs, kinds):
    """-> the one Opus rerun step for each audit in KINDS whose first pass said ESCALATE (none yet run); an Opus rerun never escalates again."""
    return [
        _audit_step(
            a,
            cfg,
            flags,
            has_audit_md,
            small,
            k,
            ag,
            {CLEAN, FIXES},
            "",
            "route: auditor ESCALATE -> opus; first pass said ESCALATE (areas left UNKNOWN): rerun once",
            True,
        )
        for k, ag in kinds
        if ag in AUDITOR_ESCALATE and last_verdict(evs, k) == ESCALATE
    ]


def audit_verdict(evs, k) -> str | None:
    """-> the verdict that counts for audit K: the Opus rerun's when the first pass escalated, else the first pass's.
    None when the owner skipped audit K (its newest event is a skip): no fix round for it."""
    h = history(evs, k)
    if h and h[-1]["ev"] == EV_SKIP:
        return None
    return last_verdict(evs, k + AUDIT_ESCALATE_SUFFIX) or last_verdict(evs, k)


def _scans_phase(a, cfg):
    if cfg.get("scans"):  # deterministic scans (gitleaks, cargo audit ...) by script: the auditors read the file
        yield [
            step(
                "scans",
                "script",
                None,
                f"{tool_cmd('audit/scans.py')} --dir {shlex.quote(a.dir)} --stage {a.stage}",
                {DONE},
                None,
                "before the audits: pipeline.json `scans` commands by script, output in scans.md",
            )
        ]


def _pr_alerts_phase(a):
    """Best-effort script step before the audits: the open alerts of the stage's changed files, by script;
    only when the stage has a PR (informational, never blocks)."""
    if pr_mode.pr_active(a):
        yield [
            step(
                "pr-alerts",
                "script",
                None,
                f"{tool_cmd('pipeline/pr_findings_audit.py')} --dir {shlex.quote(a.dir)} --stage {a.stage} "
                f"--name {shlex.quote(getattr(a, 'feature', None) or a.stage)} --out .work/{a.stage}/audits/pr-alerts.md",
                {DONE},
                None,
                "before audit-sec: open alerts of the changed files, by script (best effort, never blocks)",
            )
        ]


def _audit_passes(a, cfg, flags, has_audit_md, small, evs, first, beside=()):
    """The first audits and the arch audit in one parallel batch (BESIDE: extra steps that start with them), then the Opus rerun of each that said ESCALATE."""
    arch = ("audit-arch", "arch-auditor")
    batch = [
        _audit_step(a, cfg, flags, has_audit_md, small, k, ag, {CLEAN, FIXES, ESCALATE} if ag in AUDITOR_ESCALATE else {CLEAN, FIXES})
        for k, ag in [*first, arch]
    ]
    yield [*beside, *batch]
    esc = _escalated_steps(a, cfg, flags, has_audit_md, small, evs, [*first, arch])
    if esc:
        yield esc


def _small_fix(a, tasks, flags) -> bool:
    """True when the fix tasks (header `Audit-fix: yes`, else all tasks) have no Sonnet owner or reviewer and effort is not high.

    Small, mechanical fixes get a Haiku re-check."""
    stage_dir = os.path.join(a.dir, WORK_DIR, a.stage)
    fixes = [t for t in tasks if is_audit_fix(read_text(os.path.join(stage_dir, t["id"] + ".md")))] or tasks
    return not any(t["owner_sonnet"] or t["review_sonnet"] for t in fixes) and flags["effort"] != "high"


def _fix_rounds(a, tasks) -> int:
    """Fix rounds the audits of this stage get: REPORT_ONLY_FIX_ROUNDS when every task is `Type: report` (a file deliverable), else FIX_ROUNDS_MAX."""
    return (
        REPORT_ONLY_FIX_ROUNDS
        if bool(tasks) and all(plan_files.task_type_of(getattr(a, "dir", "."), a.stage, t.get("id", "")) == "report" for t in tasks)
        else FIX_ROUNDS_MAX
    )


def ux_skip_step(a) -> dict:
    """The script step that records the ux review as skipped (UNVERIFIED-WEB, no model) on a ui stage whose AUDIT.md has no ux block."""
    return step(
        UX_SKIP_STEP,
        "script",
        None,
        f"{tool_cmd('ops_steps.py')} uxskip --dir {shlex.quote(os.path.abspath(a.dir))} --stage {a.stage}",
        {SKIPPED},
        None,
        "ui stage with no ux block in AUDIT.md: the ux review is recorded as skipped (UNVERIFIED-WEB), not run",
    )


def _second_fix_round(a, cfg, flags, tasks, has_audit_md, small, evs, bad) -> Iterator[list[dict]]:
    """The second fix round for the audits that still said FIXES, the last one of a code stage: a FIXES from the -3 audits is not accepted, back to the lead."""
    audit_dir = audit_dir_of(a, cfg)
    bad2 = [(k, ag) for k, ag in bad if last_verdict(evs, k + "-2") == "FIXES"]
    if not bad2 or _fix_rounds(a, tasks) < FIX_ROUNDS_MAX:
        return
    rerun = stale_rerun(a, cfg, flags, has_audit_md, small, evs, bad2, 2)
    if rerun:
        yield rerun
        return
    yield from _fix_phases(a, cfg, flags, tasks, audit_dir, has_audit_md, small, bad2, 2)


def audit_rounds(a, cfg, flags, tasks, evs, beside=()) -> Iterator[list[dict]]:
    """Tool scripts, the audits (sec, ux and arch in one batch) and, when some said FIXES, the fix round and the re-audits."""
    audit_dir = audit_dir_of(a, cfg)
    audit_md = read_text(os.path.join(audit_dir, cfg["audit_file"]))
    # cleanup (runs after publish) deletes the task files the e2e check reads: once it ran, the check was decided before it
    cleaned = last_verdict(evs, CLEANUP_STEP) is not None
    finding = None if cleaned else ui_e2e_finding(a, flags, tasks)
    if finding:  # the arch audit fails the stage: no audits run on a ui stage without an e2e task
        yield [
            step(
                "audit-ui-e2e",
                "script",
                None,
                f"printf 'VERDICT: FAIL\\n%s\\n' {shlex.quote(finding)}",
                {DONE},
                None,
                "arch audit: ui stage needs a final e2e task",
            )
        ]
        return
    combined = combined_audit(a, cfg, tasks)  # small batch: one arch audit for all; read by _audit_step through the flags
    flags = {**flags, COMBINED_FLAG: combined}
    has_ux = has_ux_block(flags, audit_md)
    changed = stage_changed_names(a, cfg, audit_dir) if cfg.get(UI_SHOTS_CMD_KEY) else []  # git only when screenshots are wired
    ui_info = ui_shots_info(a, cfg, changed, has_ux)  # screenshots of the changed UI, None when not wired
    flags = {**flags, UI_SHOTS_FLAG: ui_info}
    first = _first_audits(a, cfg, audit_dir, has_ux or ui_info is not None, combined)
    kinds = [*first, ("audit-arch", "arch-auditor")]
    flags = {**flags, SEC_RUNS_FLAG: sec_runs(first)}  # read by _audit_step: the nits items of audit-sec
    small = not combined and _small_fix(a, tasks, flags)  # the combined audit is never lowered to Haiku

    has_audit_md = "```audit-tools" in audit_md

    yield from _audit_tool_phases(a, cfg, flags, audit_dir, has_audit_md)
    yield from _scans_phase(a, cfg)
    yield from _pr_alerts_phase(a)
    if ui_info:
        yield [ui_shots_step(a, audit_dir, "before ux-reviewer: screenshots of the changed UI by script")]
    if has_ux:
        yield [ux_shots_step(a, audit_dir, "ux-shots", "before ux-reviewer: screenshots and layout numbers by script")]
    elif flags["ui"] and not ui_info:
        yield [ux_skip_step(a)]
    yield from _audit_passes(a, cfg, flags, has_audit_md, small, evs, first, beside)
    opus_left = opus_gap(evs, kinds)  # the Opus rerun left the gap: run it again
    nits = nits_rerun(
        paths(a)[1],
        evs,
        kinds,
        lambda k, ag: _audit_step(a, cfg, flags, has_audit_md, small, k, ag, {CLEAN, FIXES}, "", "nits items without an answer: re-run once", k in opus_left),
    )
    if nits:  # the free re-run of an audit that left a nits item unanswered: the fix round waits for it
        yield nits
        return
    # the fix round for the audits that said FIXES, then the second fix round and its re-audits
    bad = [(k, ag) for k, ag in kinds if audit_verdict(evs, k) == "FIXES"]
    if bad:
        rerun = stale_rerun(a, cfg, flags, has_audit_md, small, evs, bad, 1)  # the fix plan starts only on a report of the current head
        if rerun:
            yield rerun
            return
        yield from _fix_phases(a, cfg, flags, tasks, audit_dir, has_audit_md, small, bad)
        yield from _second_fix_round(a, cfg, flags, tasks, has_audit_md, small, evs, bad)
