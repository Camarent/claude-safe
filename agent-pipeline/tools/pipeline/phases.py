"""Phases after the planned tasks: wave merge prompt, tests, docs, audits, fix cycle, post-publish steps."""

import os
import re
import shlex
from collections.abc import Iterator
from pathlib import Path

from . import pr_mode, webskip, worktree_base
from .audit_docs import docs_beside_audits
from .audit_fix_plan import check_fix_step
from .audit_format import stage_work_branch
from .audit_phases import (
    audit_base,
    audit_dir_of,
    audit_rounds,
    examiner_rounds,
    last_report,
)
from .backlog_landed import landed
from .briefs import (
    tail,
)
from .configuration import (
    ACCEPTANCE_STEP,
    BLOCKED,
    DOCS_LINKS_CMD_KEY,
    DONE,
    FAIL,
    FINDINGS_FIX_ROUNDS_KEY,
    LANDING_STEPS,
    MASTER_MERGED_STEP,
    MODEL_HAIKU,
    PASS_WITH_MANUAL,
    PLAN_FILE,
    PRACTICES_DIR,
    PRE_APPROVED_MERGE,
    PUBLISH_KEY,
    REPORTS_DIR,
    TASKS_FILE,
    WORK_DIR,
    allowed,
    gates_of,
    merge_gates_of,
    project,
    repo_path,
    tool_cmd,
)
from .configuration.publish import publish_words
from .configuration.release import release_enabled
from .entry import name_of_stage
from .exam_last import landing_steps, late_steps
from .phase_audit import DEFAULT_EVERY, audit_due
from .phases_publish import cleanup_step, publish_steps, push_master
from .phases_test import test_lines_steps, test_phases
from .plan_files import acceptance_items, is_finish_phase
from .steps_phase import last_verdict, step
from .util import paths

SUBJECT_FORM = "<type>(<area>): <what>"  # the squash commit subject every merge path writes


def gate_text(cfg, merge=False) -> str:
    """-> the test commands for a prompt: the gates as `name: cmd` (with MERGE the `gates_merge` ones too), or a generic phrase without gates."""
    gates = [*gates_of(cfg), *merge_gates_of(cfg)] if merge else cfg.get("gates") or []
    return "; ".join(f"{g['name']}: `{g['cmd']}`" for g in gates) if gates else "the project test command"


def merge_prompt(a, what, parts) -> str:
    cfg = project(a.dir)
    return (
        f"Stage {a.stage}: squash-merge {what} into `{stage_work_branch(a, cfg)}` per {PRACTICES_DIR}/branches.md. Where each branch/worktree is: "
        f"{'; '.join(parts)}. A task that lists several repos has one job branch in each: merge the branch in EVERY listed repo into that repo's "
        f"`{stage_work_branch(a, cfg)}` (the nested repo too, one squash commit per repo), then run the tests; only after they are green run each "
        "merged task's `wt.py remove` command from its part. On FAIL leave the worktrees untouched. Commit subject: reuse each job branch's own "
        f"subject (`git log -1 --format=%s <branch>`; the commit hook wants `<type>(<area>): <what>`). Test command: {gate_text(cfg, merge=True)} via "
        "qrun. `wt.py remove` refuses while a branch is unmerged: never use --force. "
        f"If there is no branch to merge (work done in place on `{stage_work_branch(a, cfg)}`), nothing to merge = DONE. "
        f"After merging, run the project tests on top of `{stage_work_branch(a, cfg)}` via qrun. VERDICT: DONE = merged and green; FAIL = conflict or "
        "red tests; BLOCKED = anything else (missing brief or tool, environment error): change nothing and say why."
        + tail(a, "{rid}", allowed(DONE, FAIL, BLOCKED), "what was merged and the test result")
    )


def _needs_merge_pause(flags, pub):
    """True when a post-merge step (push, republish, index, live check) follows the master merge."""
    return bool(flags["push"] or pub or flags["index"] or flags["release"] or (flags["ui"] and pub and flags["live"]))


def _has_nested(a):

    return bool(worktree_base.nested_repos(repo_path(a.dir)))


def _nested_note(a, br, rel):
    """-> '; the `local-merge` step already squashed the nested repos <paths>', else ''."""

    repo = repo_path(a.dir)
    have = [
        n
        for n in worktree_base.nested_repos(repo)
        if worktree_base.git(os.path.join(repo, n), "rev-parse", "--verify", "--quiet", f"refs/heads/{br}", check=False)
    ]
    if not have:
        return ""
    return f"; the nested repos {', '.join(have)} are local-only and hold `{br}` too: the `local-merge` step already squashed them into `{rel}`"


def _release_message(a, cfg, name):
    """Lead message of `master-merged`: how to squash the stage branch into the release branch (never --ff-only)."""
    stage, br, rel = a.stage, stage_work_branch(a, cfg), cfg["branch_release"]
    skip = f"then run `{tool_cmd('orch.py')} skip {name_of_stage(stage)} --step {MASTER_MERGED_STEP}` so cleanup, push, republish and index follow."
    extra = _nested_note(a, br, rel) if pr_mode.derived(a) else ""
    skip += "".join(f"\n{line}" for line in webskip.open_proofs(paths(a)[0], getattr(a, "orch_events", None) or []))  # the lead merges with this in view
    if pr_mode.derived(a) and pr_mode.pr_active(a):
        return (
            f"Stage {stage}: CI is green on the PR of `{br}`. Squash-merge it on GitHub with `gh pr merge {br} --squash --delete-branch` (title "
            f"`{SUBJECT_FORM}`){extra}, {skip}"
        )
    if pr_mode.gh_down(a):
        return (
            f"Stage {stage}: {pr_mode.down_reason(a)}, and the repo has an `origin`, so nothing merged `{br}` (no PR steps, no `local-merge`, no push). "
            f"Merge it into `{rel}` by hand (`gh pr merge {br} --squash` after `gh auth login`, or a local squash and push; the squash commit subject "
            f"is `{SUBJECT_FORM}`), confirm with `git log {rel} -1`, {skip}"
        )
    if pr_mode.derived(a):
        return (
            f"Stage {stage}: the `local-merge` step already squashed `{br}` into `{rel}` in each repo that has no PR flow (no `origin`, no usable `gh`, "
            f"pr set to false, and the nested repos). Confirm with `git log {rel} -1`, {skip}"
        )
    return f"Stage {stage}: merge `{br}` into `{rel}` now with `git merge --ff-only` (practices/branches.md), {skip}"


class _Final:
    """What the post-audit step builders share: the stage, its TASKS.md facts and the pr_mode switches."""

    def __init__(self, a, flags, cfg, evs=()):  # evs: the pr-ready fix rounds need them (last_verdict)
        self.a, self.flags, self.cfg = a, flags, cfg
        self.evs = evs
        self.stage = a.stage
        tm = os.path.join(paths(a)[0], TASKS_FILE)
        txt = Path(tm).read_text(encoding="utf-8") if os.path.exists(tm) else ""
        self.pub_words = publish_words(txt)
        self.pub = bool(cfg.get(PUBLISH_KEY) and self.pub_words)  # a project with no `publish` block never publishes
        self.pre = re.search(rf"^\s*PRE-APPROVED\s*:\s*{re.escape(PRE_APPROVED_MERGE)}\s*$", txt, re.I | re.M)  # owner pre-approved the merge: no pause
        self.name = getattr(a, "feature", None) or self.stage
        self.finish = is_finish_phase(tm)
        self.last_phase = "/phases/" not in self.stage or self.finish  # a feature's PR is ready once, after its closing phase
        self.rel_on = (
            self.last_phase and flags["release"] and release_enabled(cfg) and pr_mode.cleanup_active(a)
        )  # a git repo with a derived stage branch and a project release hook or release section

    def script(self, sid, verb, why, extra="", ok=None) -> dict:
        """A script step that runs `pr_mode.cmd(..., verb, extra)`; OK is its verdict set (DONE when None)."""
        return step(sid, "script", None, pr_mode.cmd(self.a, self.name, verb, extra), ok or {DONE}, None, why)


def _ready_rounds(c):
    """pr-ready with a bounded fix round per new PR alert: a FAIL with a brief gets one fix-plan-pr-<n> step, then pr-ready-<n+1>. The round after the
    last allowed one carries `--final` (BLOCKED, no brief) and must be DONE: a FAIL there, such as a report with no verdict line, asks the lead."""
    last = c.cfg[FINDINGS_FIX_ROUNDS_KEY]
    why = (
        "after the last audit: mark the PR ready and wait for green CI (red = BLOCKED); new PR alerts (or red CI when CI judges the final gates) "
        "= FAIL, one fix round"
    )
    for k in range(1, last + 2):
        sid = "pr-ready" if k == 1 else f"pr-ready-{k}"
        final = k > last
        extra = f"--round {k}" + (" --final" if final else "")
        yield [c.script(sid, "ready", why, extra, ok={DONE} if final else {DONE, FAIL})]
        # waits for the verdict, or DONE / BLOCKED ends the graph; a fix could not reach a branch that landed
        if last_verdict(c.evs, sid) != FAIL or final or landed(Path(c.a.dir), c.a.stage):
            return
        yield [
            check_fix_step(
                c.a,
                c.cfg,
                f"fix-plan-pr-{k}",
                [(sid, last_report(c.evs, sid))],
                "the PR has new GitHub findings or red CI.",
                "pr-ready FAILED on new PR alerts or red CI",
            )
        ]
        yield from test_lines_steps(c.a, c.cfg, c.evs, f"-pr-{k}")
        yield from late_steps(c.a, c.cfg, c.evs, f"-pr-{k}")


def _bump_and_ready(c):
    if c.rel_on:
        yield [
            c.script(
                "version-bump",
                "version-bump",
                f"last phase, after the audits: bump the version (patch unless {TASKS_FILE} says `release: minor|major`) and commit it on the stage branch",
            )
        ]
    if c.last_phase and pr_mode.pr_active(c.a):
        yield from _ready_rounds(c)


def _acceptance(c):
    """After the final test, before the merge: the Plan.md `- cmd:` lines run from the merged stage branch in a fresh worktree (script, no model). FAIL
    stops the stage for the lead."""
    plan = Path(c.a.dir) / WORK_DIR / str(c.stage).split("/phases/")[0] / PLAN_FILE
    items = acceptance_items(plan.read_text(encoding="utf-8")) if plan.exists() else []
    if c.last_phase and c.flags["test"] and any(tag for tag, _ in items):
        yield [
            step(
                ACCEPTANCE_STEP,
                "script",
                None,
                f"{tool_cmd('acceptance_step.py')} --dir {shlex.quote(os.path.abspath(c.a.dir))} --stage {c.stage} --name {c.name}",
                {DONE, PASS_WITH_MANUAL},
                None,
                f"before the merge: run the {PLAN_FILE} acceptance commands from the stage branch in a fresh worktree (removed after); eyes: items are "
                "listed as MANUAL",
            )
        ]


def _proofs_at_landing(c):
    if c.last_phase:
        yield from landing_steps(c.a, c.cfg, c.evs)


def _local_merge(c):
    a = c.a
    if c.last_phase and pr_mode.local_merge_active(a) and (pr_mode.direct_flow(a) or _has_nested(a)) and _needs_merge_pause(c.flags, c.pub):
        yield [
            c.script(
                LANDING_STEPS[0],
                LANDING_STEPS[0],
                "before the release: squash the stage branch into the release branch in each local-only repo (conflict or dirty tree = BLOCKED)",
            )
        ]


def _master_merged(c):
    a = c.a
    if c.last_phase and pr_mode.pr_active(a):
        yield [
            c.script(
                LANDING_STEPS[1],
                "merge",
                "squash-merge the green PR into the release branch (draft, red, pending or conflicting = BLOCKED: the lead merges by hand and skips this step)",
            )
        ]
    elif c.last_phase and pr_mode.local_merge_active(a) and pr_mode.direct_flow(a):
        yield [
            c.script(
                LANDING_STEPS[1],
                "landed",
                "no PR flow: local-merge already squashed the stage branch; confirm it is in the release branch (not landed = BLOCKED: merge by hand "
                "and skip this step)",
            )
        ]
    elif not c.pre or pr_mode.gh_down(a):  # a lead must merge by hand when gh is down, pre-approved or not
        yield [
            {
                **step(LANDING_STEPS[1], "lead", None, _release_message(a, c.cfg, c.name), {DONE}),
                "pause": True,
            }
        ]


def _merge_release_cleanup(c):
    if not _needs_merge_pause(c.flags, c.pub):  # PRE-APPROVED only drops the lead's confirmation pause: the merge, release and cleanup steps stay
        return
    yield from _master_merged(c)
    if c.rel_on:
        yield [
            c.script(
                "release",
                "release",
                "after the merge: tag the landed commit vX.Y.Z, push the tag and create the GitHub release (local-only repo: tag only)",
            )
        ]
    if c.last_phase and pr_mode.cleanup_active(c.a):
        yield [c.script("branch-cleanup", "cleanup", "after the release: delete the stage branch (local and remote), prune, back on the release branch")]


def _acceptance_after_ready(c):
    """Plain stage: the acceptance step keeps its old slot, after the version bump and PR ready, before the local merge. The finish phase runs it
    earlier (see final_phases)."""
    if not c.finish:
        yield from _acceptance(c)


_FINAL_BUILDERS = (_bump_and_ready, _acceptance_after_ready, _proofs_at_landing, _local_merge, _merge_release_cleanup, push_master, publish_steps, cleanup_step)


def final_phases(a, flags, tasks, evs) -> Iterator[list[dict]]:
    """Audit phases, then the post-publish steps (flag `index`; `UI: yes` + `PUBLISH:` line). The finish phase runs the acceptance step before its
    audits, so acceptance.md exists when the freshness audit runs."""
    cfg = project(a.dir)
    c = _Final(a, flags, cfg, evs)
    if c.finish:
        yield from _acceptance(c)
    yield from audit_phases(a, flags, tasks, evs)
    if flags["test"]:
        yield from test_lines_steps(a, cfg, evs)
    yield from late_steps(a, cfg, evs)
    for build in _FINAL_BUILDERS:
        yield from build(c)


def _docs_links_note(a) -> str:
    """Final-docs brief text: run the links command (the setting `docs_links_cmd`) and fix the links a refactor broke; '' when none is set."""
    links = project(a.dir)[DOCS_LINKS_CMD_KEY]
    if not links:
        return ""
    return f" Run `{links}` and fix the links a refactor broke; refactor tasks and devs never edit docs."


def _docs_step(a, cfg):
    stage, rel = a.stage, cfg.get("branch_release")  # rel: the release branch the BASE-RED check runs on
    return step(
        "final-docs",
        "docs-writer",
        MODEL_HAIKU,
        f"Stage {stage}: update mode. Docs root, first match wins: a `docs:` line in .work/{stage}/{TASKS_FILE}, "
        f"then in PROGRESS.md, then the `## Docs` section "
        "of the project CLAUDE.md in the workspace root (it names the repo and its docs/ folder; find the repo there, do not search the tree); "
        "`docs: skip` -> nothing to do, VERDICT: DONE; no `docs:` line and the CLAUDE.md names no docs folder -> VERDICT: DONE with a one-line note, "
        f"write nothing.{_docs_links_note(a)} Changed files: git diff of the stage on `{stage_work_branch(a, cfg)}`; collect the DOCS-STALE lines of "
        f".work/{stage}/{REPORTS_DIR}/. When the docs are done, commit them on `{stage_work_branch(a, cfg)}` (TZ=UTC, `-F msgfile`)."
        f" The release branch for the BASE-RED rule of your agent file is `{rel}`."
        f" Before VERDICT: DONE run `{tool_cmd('ops_steps.py')} public-words --dir {shlex.quote(os.path.abspath(a.dir))}` and fix every file:line it "
        "prints (a clean run prints nothing to fix)." + tail(a, "{rid}", allowed(DONE, BLOCKED)),
        {DONE},
    )


def _docs_split(a, cfg, flags, audits_follow) -> tuple[list[list[dict]], list[dict]]:
    """-> (batches to yield now, the docs step to run beside the audits). The docs step starts with the audits when no file the docs writer edits is in
    the stage diff."""
    if not flags["docs"]:
        return [], []
    if audits_follow and docs_beside_audits(a, cfg, audit_dir_of(a, cfg)):
        return [], [_docs_step(a, cfg)]  # no file the docs writer edits is in the stage diff: starts with the audits
    return [[_docs_step(a, cfg)]], []


def audit_phases(a, flags, tasks, evs) -> Iterator[list[dict]]:
    cfg = project(a.dir)
    """Lazy: a later phase is built only after the earlier one is satisfied, so it can read the earlier verdicts from evs."""
    if flags["test"]:
        yield from test_phases(a, cfg, flags, tasks, evs)
    audits_follow = flags["audit"] and audit_due(paths(a)[0], len(tasks), int(cfg.get("audit_every_tasks") or DEFAULT_EVERY), a.dir)
    now, beside = _docs_split(a, cfg, flags, audits_follow)
    yield from now
    if flags["test"]:  # recall is logged for every tested stage and phase, not only audited ones
        yield [
            step(
                "plan-vs-changes",
                "script",
                None,
                f"{tool_cmd('localmodel/plan_context.py')} stage {audit_dir_of(a, cfg)} --stage-dir .work/{a.stage} --base {audit_base(a, cfg)} "
                f"--head {stage_work_branch(a, cfg)} --out .work/{a.stage}/audits/plan-vs-changes.md --workspace "
                f"{shlex.quote(os.path.abspath(a.dir))} --verdict",
                {DONE},
                None,
                "after the tests: planned tasks vs changed files and the context recall, by script (best effort; logs context-recall for every stage)",
            )
        ]
    if not audits_follow:
        yield from examiner_rounds(a, cfg, flags, tasks, evs)  # an entry is proved also when the stage has no audits
        return
    if not landed(Path(a.dir), a.stage):  # these phases are built again on every step, and a finding could not reach the merged branch any more
        yield from audit_rounds(a, cfg, flags, tasks, evs, beside)
