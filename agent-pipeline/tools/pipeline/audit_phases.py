"""Audit machinery: the security-audit trigger, the audit steps and rounds, and the bounded fix cycle."""

import os
import shlex
from collections.abc import Iterator
from dataclasses import dataclass, field

from . import gitx, plan_files
from .audit_batch import ARCH_AGENT, COMBINED_FLAG, SEC_AGENT, combined_audit, combined_clause
from .audit_fix_plan import audit_fix_step, audits_ask, earlier_ask
from .audit_fix_size import fix_rounds as _fix_rounds
from .audit_fix_size import small_fix
from .audit_format import PromptSpec, audit_base, audit_prompt, newest_findings, stage_range, stage_work_branch
from .audit_intake import SEC_RUNS_FLAG, audit_report_name, nits_clause, nits_rerun, open_rows, opus_gap, sec_runs
from .audit_scan_phases import pr_alerts_phase, scans_phase
from .audit_sec import sec_audit_needed
from .audit_stale import STALE_AUDIT_KEY, stale_audit_keys
from .audit_web_phases import has_ux_block, ui_e2e_finding, ux_shots_step, ux_skip_step
from .backlog_file import backlog_store
from .configuration import (
    AUDIT_ESCALATE_SUFFIX,
    AUDITOR_ESCALATE,
    AUDITOR_ESCALATE_MODEL,
    AUDITOR_START_MODEL,
    CLEAN,
    CLEANUP_STEP,
    DONE,
    ESCALATE,
    EV_DISPATCH,
    EV_REPORT,
    EV_RETRY,
    EV_SKIP,
    FIX_ROUNDS_MAX,
    FIXES,
    FRESHNESS_AUDITOR,
    MODEL_HAIKU,
    MODEL_OPUS,
    MODEL_SONNET,
    tool_cmd,
)
from .configuration.entry_flow import EXAMINER_MODEL_KEY, FILE_FINDINGS_STEP
from .configuration.event_causes import EVENT_ASKED_KEY
from .configuration.verdicts import EXAMINER, NOT_CHECKED
from .entry_leftovers import filed_clause
from .exam_again import rerun_steps, second_step
from .examiner import exam_prompt, examiner_kinds
from .open_findings import opens_round
from .red_checks import ci_read_phase
from .steps_history import history
from .steps_phase import last_verdict, step
from .util import append_event, paths, read_text

_small_fix = small_fix  # defined here: the small-batch tests call audit_phases._small_fix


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


@dataclass(frozen=True, slots=True)
class AuditRun:
    """What every audit step of one round reads: the flags, whether AUDIT.md has audit tools, whether the fixes are small (Haiku), and the stage log."""

    flags: dict
    has_audit_md: bool
    small: bool
    evs: list[dict] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class AuditStep:
    """One audit to run: its kind (k, ag), the verdicts it may end with (ok), and its step suffix, reason and the Opus rerun flag (esc)."""

    k: str
    ag: str
    ok: set[str]
    suffix: str = ""
    why: str = "all base tasks done, merged and tested"
    esc: bool = False


def _audit_step(a, cfg, run: AuditRun, spec: AuditStep):
    """One audit step. A re-audit, the Opus rerun and a first pass that runs again carry the findings the report before left open: the brief asks for an answer
    to each, and the dispatch event holds them. It names the findings of this stage that are in the backlog already too."""
    earlier, asked = earlier_ask(a, run.evs, spec.k, spec.suffix)
    if spec.ag == EXAMINER and spec.suffix:
        return second_step(a, cfg, run.evs, spec.k, asked, spec.why)
    filed = filed_clause(backlog_store(a.dir, os.environ), a.stage)
    return {**_build_audit(a, cfg, run, spec, earlier + filed), EVENT_ASKED_KEY: asked}


def _build_audit(a, cfg, run: AuditRun, spec: AuditStep, earlier: str) -> dict:
    """The step of _audit_step, EARLIER being its text on the earlier findings.
    spec.esc: the Opus rerun after the first pass said ESCALATE (id `k` + escalate suffix, same report file)."""
    flags, k, ag, suffix, esc, why = run.flags, spec.k, spec.ag, spec.suffix, spec.esc, spec.why
    if ag == EXAMINER:
        return step(k, ag, cfg.get(EXAMINER_MODEL_KEY), exam_prompt(a, cfg, k, earlier), {*spec.ok, NOT_CHECKED}, None, why)
    effort, model = _audit_effort_model(flags, ag, suffix, run.small)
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
        audit_prompt(
            a,
            cfg,
            flags,
            run.has_audit_md,
            PromptSpec(
                k,
                ag,
                suffix,
                effort,
                esc,
                rng=stage_range(a, cfg, audit_dir),
                findings=newest_findings(a, audit_dir),
                security=ag == SEC_AGENT or (ag == ARCH_AGENT and not flags.get(SEC_RUNS_FLAG)),
                earlier=earlier,
            ),
        )
        + combined_clause(flags, ag)
        + nits_clause(a.dir, a.stage, ag, flags, audit_report_name(step_id)),  # the nits items routed to this audit
        spec.ok,
        effort,
        why
        + (
            f"; effort high: {flags['why']}" if effort == "high" else "; effort low (small, non-risky stage)" if effort == "low" and ag != "ux-reviewer" else ""
        ),
    )


def _audit_tool_phases(a, cfg, flags, audit_dir, has_audit_md):
    """Script steps before the audits: extra tools, then (when AUDIT.md has an `audit-tools` block) the tool run and its context."""
    stage = a.stage
    yield [
        step(
            "tools-check",
            "script",
            None,
            f"{tool_cmd('xtools.py')} check --install --proj {shlex.quote(audit_dir)} "
            f"--needed-by {shlex.quote(os.path.join(audit_dir, cfg['audit_file']))} --stage-dir .work/{stage}{' --browser' if flags['ui'] else ''} "
            f"--report .work/{stage}/audits/tools-check.md",
            {DONE},
            None,
            "before the audits: extra tools present",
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
                f"--head {stage_work_branch(a, cfg)} --out .work/{stage}/audits/audit-context.md "
                f"--workspace {shlex.quote(os.path.abspath(a.dir))}{block_args(a, cfg, audit_dir)} --verdict",
                {DONE},
                None,
                "before the audits: what changed and who uses it, by script (best effort)",
            )
        ]


def reaudit_context_steps(a, cfg, audit_dir, has_audit_md, suffix) -> list[dict]:
    """-> script steps that rebuild audit-context.md (when AUDIT.md has audit tools) and plan-vs-changes.md
    after the fix commits, before the re-audit (step ids carry SUFFIX; same output files)."""
    stage = a.stage
    base, head, out = audit_base(a, cfg), stage_work_branch(a, cfg), f".work/{stage}/audits"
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
        f"{tool_cmd('localmodel/plan_context.py')} stage {shlex.quote(audit_dir)} --stage-dir .work/{stage} --base {base} "
        f"--head {head} --out {out}/plan-vs-changes.md --workspace {ws} --verdict"
    )
    sts.append(
        step("plan-vs-changes" + suffix, "script", None, cmd, {DONE}, None, "before the re-audit: planned tasks vs changed files after the fixes (best effort)")
    )
    return sts


def _reshoot(a, cfg, flags, audit_dir, suffix):
    """Fresh screenshots after the fixes of a ux audit, before its re-audit SUFFIX."""
    # The ux-shots step needs a ux block in AUDIT.md: without one, ux_run.py has no flow to shoot and stops the stage.
    audit_md = read_text(os.path.join(audit_dir, cfg["audit_file"]))
    if has_ux_block(flags, audit_md):
        yield [ux_shots_step(a, audit_dir, f"ux-shots{suffix}", "after the fixes: fresh screenshots for the ux re-check")]


def _said_fixes(evs, kinds, suffix="") -> list[tuple[str, str]]:
    """-> the audits of KINDS whose report of the pass SUFFIX says FIXES."""
    return [(k, ag) for k, ag in kinds if (last_verdict(evs, k + suffix) if suffix else audit_verdict(evs, k)) == FIXES]


def _opens_round(a, evs, bad, suffix="") -> bool:
    """-> True when the reports of pass SUFFIX of the audits BAD, which said FIXES, open a fix round: an examiner's, or one that leaves open a
    finding that does (opens_round). A round whose plan was dispatched stays open, also one an older version of the rule opened."""
    planned = f"fix-plan-{suffix.removeprefix('-') or 1}"
    if any(e.get("ev") == EV_DISPATCH and e.get("task") == planned for e in evs):
        return True
    return any(ag == EXAMINER or opens_round(open_rows(a, evs, k + suffix)) for k, ag in bad)


def _file_step(a, bad, suffix="") -> dict:
    """The script step that files the findings the audits BAD leave open in pass SUFFIX to the backlog: the stage goes on without a fix round for them."""
    ids = ",".join(k + suffix for k, _ in bad)
    cmd = f"{tool_cmd('ops_steps.py')} {FILE_FINDINGS_STEP} --dir {shlex.quote(os.path.abspath(a.dir))} --stage {a.stage} --ids {ids}"
    return step(FILE_FINDINGS_STEP + suffix, "script", None, cmd, {DONE}, None, f"{ids}: findings that open no fix round go to the backlog")


def _fix_phases(a, cfg, run: AuditRun, audit_dir, bad, rnd=1):
    """Fix round for the audits that said FIXES, then those audits once more (-2); an audit that was CLEAN is never re-run."""
    stage = a.stage
    flags = run.flags
    prev = "" if rnd == 1 else f"-{rnd}"  # suffix of the audit reports that asked for these fixes
    suffix = f"-{rnd + 1}"  # suffix of the re-audit that follows
    ci_rows, ci_reports = yield from ci_read_phase(a, cfg, run.evs, rnd)
    # The fixes are planned like any other work: architect adds tasks with their `Depends:` lines to TASKS.md; decide() then runs them
    # through the normal dispatch (dev -> reviewer -> merger) before it gets here again, and only the audits that asked run a second time.
    yield [
        audit_fix_step(
            a,
            f"fix-plan-{rnd}",
            [*(f".work/{stage}/audits/{k}{prev}.md" for k, _ in bad), *ci_reports],
            audits_ask(a, run.evs, [k for k, _ in bad], rnd, ci_rows),
            f"{', '.join(k + prev for k, _ in bad)} said FIXES",
        )
    ]
    # After the fix tasks have run: every audit that said FIXES runs once more (-2); an audit that was CLEAN is never re-run.
    if any(k == "audit-ux" for k, _ in bad):
        yield from _reshoot(a, cfg, flags, audit_dir, suffix)
    looks = [k for k, ag in bad if ag == EXAMINER]
    others = len(looks) < len(bad)  # only an auditor reads the context files
    yield (reaudit_context_steps(a, cfg, audit_dir, run.has_audit_md, suffix) if others else []) + rerun_steps(a, cfg, run.evs, looks)
    yield [
        _audit_step(
            a,
            cfg,
            run,
            AuditStep(
                k,
                ag,
                # after round 1 one more fix round is allowed; after the last one a finding that would open a round goes to the lead
                {CLEAN} if rnd > 1 and _opens_round(a, run.evs, [(k, ag)], suffix) else {CLEAN, FIXES},
                suffix,
                (
                    "asked for fixes: runs once more after they landed" + ("; fixes small: Haiku low" if run.small else "")
                    if ag != "ux-reviewer"
                    else "ux asked for fixes: cheap re-check"
                ),
            ),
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
    run = AuditRun(flags, has_audit_md, small, evs)
    return context + [
        _audit_step(a, cfg, run, AuditStep(k, ag, {CLEAN, FIXES}, suffix, "fix plan needs a report of the current stage head: re-run"))
        for k, ag in bad
        if k in keys
    ]


def _first_audits(a, cfg, audit_dir, has_ux, combined=False):
    """The audits that run in parallel with arch on the first pass: sec unless the combined small-batch audit
    covers it or `sec_audit_paths` rules it out, ux when it applies, the docs freshness audit once per feature
    (its finish phase), and one examiner per backlog entry (examiner_kinds)."""
    fresh = cfg.get("docs_fresh_audit") and plan_files.is_finish_dir(a.stage.split("/")[-1])
    return (
        ([("audit-sec", "sec-auditor")] if not combined and sec_audit_needed(a, cfg, audit_dir) else [])
        + ([("audit-ux", "ux-reviewer")] if has_ux else [])
        + ([("audit-fresh", FRESHNESS_AUDITOR)] if fresh else [])
        + examiner_kinds(a, cfg)
    )


def _escalated_steps(a, cfg, flags, has_audit_md, small, evs, kinds):
    """-> the one Opus rerun step for each audit in KINDS whose first pass said ESCALATE (none yet run); an Opus rerun never escalates again."""
    run = AuditRun(flags, has_audit_md, small, evs)
    return [
        _audit_step(
            a,
            cfg,
            run,
            AuditStep(k, ag, {CLEAN, FIXES}, "", "route: auditor ESCALATE -> opus; first pass said ESCALATE (areas left UNKNOWN): rerun once", True),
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


def _audit_passes(a, cfg, flags, has_audit_md, small, evs, first, beside=()):
    """The first audits and the arch audit in one parallel batch (BESIDE: extra steps that start with them), then the Opus rerun of each that said ESCALATE."""
    arch = ("audit-arch", "arch-auditor")
    run = AuditRun(flags, has_audit_md, small, evs)
    batch = [_audit_step(a, cfg, run, AuditStep(k, ag, {CLEAN, FIXES, ESCALATE} if ag in AUDITOR_ESCALATE else {CLEAN, FIXES})) for k, ag in [*first, arch]]
    yield [*beside, *batch]
    esc = _escalated_steps(a, cfg, flags, has_audit_md, small, evs, [*first, arch])
    if esc:
        yield esc


def _second_fix_round(a, cfg, flags, tasks, has_audit_md, small, evs, bad) -> Iterator[list[dict]]:
    """The second fix round, the last one of a code stage, when an audit that said FIXES again leaves a finding that opens one; else those findings are filed.
    Such a finding of the -3 audits is not accepted: back to the lead. The others are filed."""
    audit_dir = audit_dir_of(a, cfg)
    bad2 = _said_fixes(evs, [(k, ag) for k, ag in bad if ag != EXAMINER], "-2")
    if not bad2:
        return
    if _fix_rounds(a, tasks) < FIX_ROUNDS_MAX or not _opens_round(a, evs, bad2, "-2"):
        yield [_file_step(a, bad2, "-2")]
        return
    rerun = stale_rerun(a, cfg, flags, has_audit_md, small, evs, bad2, 2)
    if rerun:
        yield rerun
        return
    yield from _fix_phases(a, cfg, AuditRun(flags, has_audit_md, small, evs), audit_dir, bad2, 2)
    if left := _said_fixes(evs, bad2, "-3"):
        yield [_file_step(a, left, "-3")]


def examiner_rounds(a, cfg, flags, tasks, evs) -> Iterator[list[dict]]:
    """The examiners of a last phase that has no audits, and the fix round of those that said FIXES."""
    kinds = examiner_kinds(a, cfg)
    if not kinds:
        return
    run = AuditRun(flags, False, _small_fix(a, tasks, flags), evs)
    yield [_audit_step(a, cfg, run, AuditStep(k, ag, {CLEAN, FIXES})) for k, ag in kinds]
    bad = _said_fixes(evs, kinds)
    if not bad:
        return
    rerun = stale_rerun(a, cfg, flags, False, run.small, evs, bad, 1)  # as in audit_rounds: the fix plan starts only on a report of the current head
    if rerun:
        yield rerun
        return
    yield from _fix_phases(a, cfg, run, audit_dir_of(a, cfg), bad)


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
    first = _first_audits(a, cfg, audit_dir, has_ux, combined)
    kinds = [*first, ("audit-arch", "arch-auditor")]
    flags = {**flags, SEC_RUNS_FLAG: sec_runs(first)}  # read by _audit_step: the nits items of audit-sec
    small = not combined and _small_fix(a, tasks, flags)  # the combined audit is never lowered to Haiku

    has_audit_md = "```audit-tools" in audit_md
    run = AuditRun(flags, has_audit_md, small, evs)

    yield from _audit_tool_phases(a, cfg, flags, audit_dir, has_audit_md)
    yield from scans_phase(a, cfg)
    yield from pr_alerts_phase(a)
    if has_ux:
        yield [ux_shots_step(a, audit_dir, "ux-shots", "before ux-reviewer: screenshots and layout numbers by script")]
    elif flags["ui"]:
        yield [ux_skip_step(a)]
    yield from _audit_passes(a, cfg, flags, has_audit_md, small, evs, first, beside)
    opus_left = opus_gap(evs, kinds)  # the Opus rerun left the gap: run it again
    nits = nits_rerun(
        paths(a)[1],
        evs,
        kinds,
        lambda k, ag: _audit_step(a, cfg, run, AuditStep(k, ag, {CLEAN, FIXES}, "", "nits items without an answer: re-run once", k in opus_left)),
    )
    if nits:  # the free re-run of an audit that left a nits item unanswered: the fix round waits for it
        yield nits
        return
    # the fix round for the audits that said FIXES, then the second fix round and its re-audits
    bad = _said_fixes(evs, kinds)
    if bad and not _opens_round(a, evs, bad):
        yield [_file_step(a, bad)]
    elif bad:
        rerun = stale_rerun(a, cfg, flags, has_audit_md, small, evs, bad, 1)  # the fix plan starts only on a report of the current head
        if rerun:
            yield rerun
            return
        yield from _fix_phases(a, cfg, run, audit_dir, bad)
        yield from _second_fix_round(a, cfg, flags, tasks, has_audit_md, small, evs, bad)
