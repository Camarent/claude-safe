"""plan.py run: a fresh headless architect session (Sonnet first, Opus only on its ESCALATE) that writes the plan only through plan.py; check and rerun."""

import os
import re
import shlex
import sys
from contextlib import contextmanager

from . import claude, metrics, plan_criteria, plan_fix_guard, plan_gap_keys, plan_pack, plan_review, plan_shape, scratch
from . import session as session_mod
from .briefs_text import report_ask, scratch_note
from .configuration import (
    ARCHITECT,
    ENV_NO_CONTEXT,
    ESCALATE_DRAFT_CHARS,
    EXIT_LIMIT,
    FEATURE_HANDOFF_FILE,
    GAPS_FILE,
    MODEL_OPUS,
    MODEL_SONNET,
    PLAN_CONTEXT_FILE,
    PLAN_FILE,
    PLAN_REVIEW_GAPS_FILE,
    PLAN_REVIEW_REPORT_FILE,
    PLAN_REVIEW_SKIPPED_NOTICE,
    REQUEST_FILE,
    TASKS_FILE,
    VIBE_PATH_RULE,
    project,
    repo_dir,
    tool_cmd,
)
from .configuration.entry_flow import CRITERIA_RULE
from .configuration.limits_run import PLAN_GAP_FIX_KEY
from .configuration.plan_tool import OPUS_PLAN_NOTE
from .configuration.publish import publish_words
from .configuration.verdicts import PLAN_REVIEWER
from .ctx import Ctx
from .feature_entries import stage_entries
from .phase_context import brief_digest
from .plan_brief_rules import brief_rules
from .plan_check import errors_of
from .plan_check_feature import check_feature
from .plan_check_publish import publish_problems_in, tasks_files
from .plan_check_stage import check_stage
from .plan_check_task import repo_of
from .plan_edges import ASKED_ENV, EDGE_RULE, record_asked
from .plan_files import feature_dir, read_phases, tasks_path
from .plan_fix import fix_stage
from .plan_phases import PlanError
from .plan_run_repair import autofix_tests, script_repair, stage_dirs, testrun_problems
from .plan_run_stats import explore_stats
from .report_input import reports_env
from .request_entries import ensure, planner_rules
from .run import Run
from .stage_recall import context_paths
from .tasks import parse_flags
from .util import TOOLS, read_text, swallowed, write_text
from .verdicts import stricter_verdict, verdict

PLAN = tool_cmd("plan.py")
PLAN_OPUS = "plan-opus"  # session id of the planner on Opus
PLAN_FIX = "plan-fix"  # plan-step name and session tag of one plan-fix architect round; the summary counts them
PLAN_REVIEW = "plan-review"  # the plan step and the session id of a plan review
LIVE_RUN_RULE = (  # the architect brief: the refusal is the plan run's job, not the architect's
    "Do not check whether a plan run is still going (no process listing): the plan run refuses to start while another one runs."
)
PLAN_FIX_RULE = "Do not rewrite a spec premise you did not verify, and keep lead edits."  # the sentence every plan-fix prompt gives the architect
EFFORT = {MODEL_SONNET: "medium", MODEL_OPUS: "high"}
# Checklist of the rules `plan.py check` enforces, in the architect brief: the architect fixes these before the check runs.
BRIEF_CHECKLIST = (
    "CHECKLIST (the rules `plan.py check` enforces; fix each before you reply):\n"
    "- Test line: one command that runs the task's own test file(s) from the project root; no bare absolute main-checkout paths.\n"
    "- Done and Test: name every file the task edits; `--also` holds the files no other field names. "
    f"The script writes Predicted paths and Affected tests from them; `--depends` is yours: a task depends on the task whose code it uses. {EDGE_RULE}\n"
    "- Docs tasks: a docs task that cites new code depends on the task that adds that code and names its file.\n"
    "- Size: each task fits one agent turn budget (about 25 turns); split a larger task.\n"
    f"- Run `{PLAN} check` on the plan and fix every `[error]` it prints before you reply; an `[advisory]` never blocks.\n"
)


PLAN_VERDICTS = ("DONE", "BLOCKED", "ESCALATE")  # the words verdict_of returns
PLAN_REPORT_FILE = "plan-last.md"  # the report of the last architect session, in the feature folder


def build_prompt(a, model, goal, extra="") -> str:
    extra = planner_rules(a.dir, feature_dir(a)) + extra  # every architect round of a feature plans from its entries
    feature = a.feature
    usage = f"SYNTAX (the flags of these subcommands, read from the plan.py parser; use these):\n{a.usage}"  # a.usage: set by cli_plan.cmd_run
    small = (
        f"SMALL route (you expect the task count to fit the task limit in the rules below, and no gate below applies; one stage): "
        f"`{PLAN} stage-init --stage {feature}`, then all tasks in one `{PLAN} batch --stage {feature} --file F` (it prints the check); after changes "
        f"`{PLAN} check --stage {feature}`."
    )
    big = (
        f"BIG route (more tasks than that limit, or a gate applies): `{PLAN} plan-init --feature {feature} --goal ...`, "
        f"then one `{PLAN} phase --feature {feature} --name N --goal G --done-when CMD --depends A,B --paths p1,p2 --tasks N` per phase "
        "(--tasks = your estimate of its tasks). Size a phase at about 15-20 tasks: "
        "order inside it is the task graph, so cut a phase only at an uncertainty gate, an owner step or a real-data run; "
        "a phase under about 10 tasks starts its goal with `gate: <reason>`, and the reason is exactly one of: "
        "uncertainty gate, owner step or real-data run, separate repo, 30-task cap "
        '("a later phase follows" is not a gate). One phase alone is a stage: use the small route. '
        f"Then `{PLAN} check --feature {feature}`."
    )
    ask = report_ask("your report", "|".join(PLAN_VERDICTS), os.path.abspath(os.path.join(feature_dir(a), PLAN_REPORT_FILE)))
    return (
        f"Plan this request. Project dir: {os.path.abspath(a.dir)}; plan folder: .work/{feature}. Model: {model}.\n"
        f"Decide the size yourself, then take exactly ONE route. {small} {big}\n"
        f"Write the plan ONLY through plan.py commands; the verdict is one of {'|'.join(PLAN_VERDICTS)} "
        f"(ESCALATE with a reason only on Sonnet, by the Escalation rule of your agent file: Opus then plans it). "
        f"Before an ESCALATE write .work/{feature}/ESCALATE.md for Opus: why you escalate, "
        f"the files and facts you found (path and one line each), the decisions you already made, what is still open. "
        f"Opus will not repeat your exploration. "
        f"{VIBE_PATH_RULE}\n"
        f"{LIVE_RUN_RULE}\n"
        f"{BRIEF_CHECKLIST}{usage}{brief_rules(project(a.dir))}\n{extra}\n{ask}{scratch_note(scratch.own_scratch(feature_dir(a), a.dir))}\nREQUEST:\n{goal}"
    )


def verdict_of(text) -> str:
    if re.search(r"^ESCALATE\b", text or "", re.M):
        word = "ESCALATE"
    else:
        m = re.findall(r"VERDICT:\s*(DONE|BLOCKED|ESCALATE)", text or "")
        word = m[-1] if m else ""
    return stricter_verdict(word, text or "", PLAN_VERDICTS)


def session(a, c, model, prompt, tag) -> str:
    step(c, tag, "start", model=model)
    work_dirs = (
        (os.path.dirname(feature_dir(a)),) if tag == PLAN_FIX else ()
    )  # plan-fix reads the project's other stages' task files: its `.work` is a read root
    path = os.path.join(feature_dir(a), PLAN_REPORT_FILE)
    _drop(path)  # the report of an earlier session must not read as this one's
    u = session_mod.session_of(a)(
        claude.claude_args(ARCHITECT, model, EFFORT[model], prompt, a.dir, scratch=scratch.made_scratch(feature_dir(a), a.dir), add_dirs=work_dirs),
        a.dir,
        # every brief here holds EDGE_RULE
        env_extra={**session_mod.report_env(ARCHITECT, path, tag), **session_mod.plan_env(ARCHITECT, feature_dir(a)), **ASKED_ENV},
        role=PLAN_FIX if tag == PLAN_FIX else None,
    )
    report = read_text(path)
    if not report:  # no report: the last words of the session stand in, as in the driver
        write_text(path, (u["result"] or "")[-2000:])
    v = "ERROR" if u["error"] else verdict(ARCHITECT, report)[0] if report else verdict_of(u["result"])
    metrics.session_line(c, tag, "architect", model, u, verdict=v)
    step(c, tag, "done", model=model, verdict=v, secs=round(u.get("seconds", 0)), usd=round(u.get("cost_usd", 0), 4))
    return v


def step(c, name, state, **kw) -> None:
    """One plan-step line in metrics.jsonl (state start|done); `wave.py status --stage <feature>` prints them."""
    metrics.event(c, "plan-step", step=name, state=state, **kw)


def publish_problems(a, goal) -> list[str]:
    """-> problem when the request has a `PUBLISH:` line that no TASKS.md of the plan carries."""
    return publish_problems_in(feature_dir(a), goal)


def ensure_publish(a, goal) -> bool:
    """Append the request's missing `PUBLISH:` URLs to the plan's last TASKS.md (script, not agent: the architect may omit the line). -> True when it wrote."""
    d = feature_dir(a)
    if not publish_problems_in(d, goal):
        return False
    have = set().union(*(publish_words(read_text(t)) for t in tasks_files(d)))
    todo = [u for u in sorted(publish_words(goal)) if u not in have]
    files = [t for t in tasks_files(d) if os.path.exists(t)]
    if not todo or not files:
        return False
    text = read_text(files[-1])
    write_text(files[-1], text + ("" if text.endswith("\n") else "\n") + f"PUBLISH: {' '.join(todo)}\n")
    return True


def check_now(a, goal="") -> tuple[int, list[str]]:
    """Check what the architect wrote: Plan.md means the big route, else the one stage; plus the request's `PUBLISH:` line."""
    d = feature_dir(a)
    ensure_publish(a, goal)
    refusals = []
    for sd in stage_dirs(a):  # repair the mechanical findings first: the architect never sees them
        if os.path.isdir(sd):
            try:
                fix_stage(sd, repo_of(sd))
            except PlanError as e:  # the plan refused the fix: report it as a problem, do not abort cs-plan run
                refusals.append(str(e))
    n, probs = check_feature(a, d) if os.path.exists(os.path.join(d, PLAN_FILE)) else check_stage(d)
    return n + len(refusals), [*refusals, *probs, *publish_problems(a, goal)]


def code_context(a, goal) -> str:
    """Write .work/<feature>/plan-context.md (the answer pack for the request) and -> the prompt sentence naming it, or "" when there is none. Never raises."""
    if os.environ.get(ENV_NO_CONTEXT):
        return ""
    try:
        sys.path.insert(0, TOOLS)
        from search.ctx_config import ctx_config, ensure_index

        try:
            repo = repo_dir(a.dir, project(a.dir))
        except (OSError, ValueError):
            repo = a.dir
        out = os.path.join(feature_dir(a), "plan-context.md")
        os.makedirs(os.path.dirname(out), exist_ok=True)
        cfg = ctx_config(a.dir)
        c = Ctx(Run(stage=a.feature, dir=a.dir, session=getattr(a, "session", None)))
        step(c, "context", "start")
        ensure_index(a.dir)
        from localmodel import plan_context

        text = plan_context.goal_context(repo, goal, cfg, out + ".explore.log")
        if text:
            write_text(out, text)
        elif os.path.exists(out):
            os.remove(out)  # an earlier run's file would be read as this request's context
        tm = re.search(r"built in (\d+) s: index (\d+) s, local model (\d+) s", text)
        step(
            c,
            "context",
            "done",
            secs=int(tm[1]) if tm else 0,
            index_secs=int(tm[2]) if tm else 0,
            local_model_secs=int(tm[3]) if tm else 0,
            code_files=len(context_paths(text)),
        )
        tm = re.search(r"built in (\d+) s: index (\d+) s, local model (\d+) s", text)
        metrics.event(
            Ctx(Run(stage=a.feature, dir=a.dir, session=getattr(a, "session", None))),
            "context",
            chars=len(text),
            code_files=len(context_paths(text)),
            secs_total=int(tm[1]) if tm else 0,
            secs_index=int(tm[2]) if tm else 0,
            secs_model=int(tm[3]) if tm else 0,
            local_model=os.environ.get("STRATA") != "0",
            **explore_stats(),
        )
        if not text:
            return ""
        return (
            f"Read this first: .work/{a.feature}/plan-context.md, the definitions, files, tests and docs the request points at, "
            "made by script with `lp find`. "
            "It is a start, not the answer: on past features it named about 40 % of the files the plan ended with, "
            "and about one listed file in three was right. "
            'So search each part of the request yourself with `lp find "question"`, then follow the names with `lp nav`.\n'
        )
    except Exception as ex:  # noqa: BLE001  # KEEP: the code context is optional; logged, the plan runs without it
        swallowed("plan_run.code_context", ex)
        return ""


def blocked_report(a) -> str:
    """-> the text printed when the architect is BLOCKED: its OWNER.md, else its report."""
    return f"plan: BLOCKED\n{read_text(os.path.join(feature_dir(a), 'OWNER.md')) or read_text(os.path.join(feature_dir(a), PLAN_REPORT_FILE))}".rstrip()


def fix_goal(a, goal, c) -> str:
    """The request as a plan-fix architect gets it: a 1024-byte digest of request.md and the feature's plan-context.md (absent: request only), and after an
    Opus plan the files that hold its decisions."""
    d = feature_dir(a)
    files = [name for name in (PLAN_FILE, TASKS_FILE) if os.path.exists(os.path.join(d, name))]
    note = OPUS_PLAN_NOTE.format(feature=a.feature, files=", ".join(files)) if any(s["id"] == PLAN_OPUS for s in c.sess) else ""
    return brief_digest(goal, read_text(os.path.join(d, PLAN_CONTEXT_FILE))) + note


def testrun_fix(a, c, model, goal, tr) -> tuple[int, list[str]]:
    """Plan-fix session for the Test lines `testrun` rejects (`tr`), then -> (tasks, problems): check_now plus the testrun problems that remain."""
    with plan_fix_round(a):
        session(
            a,
            c,
            model,
            build_prompt(
                a,
                model,
                fix_goal(a, goal, c),
                "The plan you wrote passed `check`, but `testrun` rejects these Test lines; fix them through plan.py commands. "
                + PLAN_FIX_RULE
                + "\n"
                + "\n".join(tr),
            ),
            PLAN_FIX,
        )
    n, probs = check_now(a, goal)
    return n, ([*probs, *testrun_problems(a)] if not errors_of(probs) else probs)


def testrun_check(a, c, model, goal, n, probs) -> tuple[int, list[str]]:
    """-> (tasks, problems) after `testrun` over the Test lines, but only when `check` found no errors; else unchanged."""
    if errors_of(probs) or not (tr := testrun_problems(a)):
        return n, probs
    if autofix_tests(a):  # a Test line whose runner is missing at HEAD is fixed by script, not by a plan-fix session
        n, probs = check_now(a, goal)
        if errors_of(probs) or not (tr := testrun_problems(a)):
            return n, probs
    return testrun_fix(a, c, model, goal, tr)


def review_fix(a, c, model, goal, ask) -> None:
    """Plan-fix session for the gaps of the plan review that ASK names; what it changed in the criteria of the backlog entries is recorded (plan_criteria)."""
    d = feature_dir(a)
    before = plan_criteria.snapshot(d)
    extra = f"{ask} {CRITERIA_RULE} {PLAN_FIX_RULE}\n"
    with plan_fix_round(a):
        session(a, c, model, build_prompt(a, model, fix_goal(a, goal, c), extra), PLAN_FIX)
    plan_criteria.note(d, stage_entries(a.dir, a.feature), before)


def review_plan(a, c, model, goal, n, probs) -> tuple[int, list[str], list[str]]:
    """Plan review of a valid plan: phase review when Plan.md exists, else the one-phase review. One fix round on FAIL, one fix step for the gaps still left,
    then check again.
    -> (tasks, problems, gap lines); gaps never fail the plan. A reviewer error keeps the plan as it is."""
    d = feature_dir(a)
    kind = plan_review.KIND_PHASE if os.path.exists(os.path.join(d, PLAN_FILE)) else plan_review.KIND_SINGLE
    report_path = os.path.join(d, PLAN_REVIEW_REPORT_FILE)
    ui = parse_flags(tasks_path(d))["ui"]
    own = scratch.made_scratch(d, a.dir)

    def review(review_model, prompt) -> str:
        _drop(report_path)  # an old report must not read as this review's verdict
        u = session_mod.session_of(a)(
            claude.claude_args(PLAN_REVIEWER, review_model, None, prompt + scratch_note(own), a.dir, scratch=own),
            a.dir,
            None,
            role=PLAN_REVIEWER,
            env_extra=reports_env([report_path]),
        )
        report = read_text(report_path)
        metrics.session_line(c, PLAN_REVIEW, PLAN_REVIEWER, review_model, u, verdict=plan_review.parse_verdict(report))
        if plan_review.parse_verdict(report) != plan_review.VERDICT_EMPTY:  # a report with no verdict is no review
            plan_gap_keys.record_gaps(d, plan_review.parse_gaps(report))
        return report

    def dispatch(review_model, k) -> str:
        return review(review_model, plan_review.build_prompt(k, a.feature, report_path, ui=ui, root=a.dir))

    def fix(_report) -> None:
        review_fix(a, c, model, goal, f"The plan review wrote {report_path}: fix every GAP line in it through plan.py commands.")

    def close(review_model, gaps) -> str:
        plan_gap_keys.record_fix(d)
        review_fix(a, c, model, goal, plan_review.gap_fix_note(gaps))
        return review(review_model, plan_review.build_gap_prompt(a.feature, report_path, gaps))

    step(c, PLAN_REVIEW, "start", kind=kind)
    res = plan_review.run_review(kind, dispatch, fix, n_tasks=n, close=close if project(a.dir).get(PLAN_GAP_FIX_KEY) else None)
    step(c, PLAN_REVIEW, "done", kind=kind, verdict=res.verdict, gaps=len(res.gaps), rounds=res.rounds, model=res.model)
    if res.rounds:
        n, probs = check_now(a, goal)
    return n, probs, [f"plan-review: gap {g.removeprefix('GAP:').strip()}" for g in res.gaps]


def escalation_note(a) -> str:
    """Opus brief lines after a Sonnet ESCALATE: its reason (its report) and its draft
    (Plan.md, TASKS.md, cut), with the rule to amend, not replan."""
    fd = feature_dir(a)
    reason = read_text(os.path.join(fd, PLAN_REPORT_FILE)).strip()
    draft = "".join(f"--- {name}\n{read_text(os.path.join(fd, name))[:ESCALATE_DRAFT_CHARS]}\n" for name in (PLAN_FILE, TASKS_FILE))
    return (
        f"Sonnet escalated this request to you. Its report, with the reason: {reason}\n"
        f"Its draft, cut at {ESCALATE_DRAFT_CHARS} chars per file:\n{draft}"
        "Amend that draft to fix the reason above; do not replan from scratch.\n"
    )


def _architect_session(a, c, model, goal, extra):
    """Run the architect; a Sonnet ESCALATE reruns it once on Opus with the handoff. -> (model used, verdict)."""
    v = session(a, c, model, build_prompt(a, model, goal, extra), PLAN_OPUS if model == MODEL_OPUS else "plan")
    if v == "ESCALATE" and model == MODEL_SONNET:
        model = MODEL_OPUS
        hand = os.path.join(feature_dir(a), FEATURE_HANDOFF_FILE)
        if os.path.exists(hand):
            extra += (
                f"Sonnet escalated this request to you and left a handoff: read .work/{a.feature}/{FEATURE_HANDOFF_FILE} first, "
                "trust its facts, and do not repeat its exploration.\n"
            )
        extra += escalation_note(a)
        v = session(a, c, model, build_prompt(a, model, goal, extra), PLAN_OPUS)
    if v == "DONE":
        record_asked(feature_dir(a))
    return model, v


@contextmanager
def plan_fix_round(a):
    """A plan-fix round: the Done: lines of the feature folder before it; after it a lead-edited one is restored
    and the changes are printed (plan_fix_guard)."""
    d = feature_dir(a)
    snap = plan_fix_guard.snapshot(d)
    try:
        yield
    finally:
        for line in plan_fix_guard.settle(snap, d):
            print(line)


def _plan_fix(a, c, model, goal, probs):
    """One plan-fix session: the architect repairs the plan through plan.py after `check` failed."""
    checklist = plan_gap_keys.gap_checklist(feature_dir(a))
    with plan_fix_round(a):
        session(
            a,
            c,
            model,
            build_prompt(
                a,
                model,
                fix_goal(a, goal, c),
                "The plan you wrote failed `check`; fix it through plan.py commands. "
                + PLAN_FIX_RULE
                + "\n"
                + "\n".join(probs)
                + ("\n" + checklist if checklist else ""),
            ),
            PLAN_FIX,
        )


def _plan_problems_out(probs) -> int:
    """Print the plan PROBS and the notice that the plan review did not run -> exit code 2."""
    print("\n".join(probs))
    print(PLAN_REVIEW_SKIPPED_NOTICE)
    return 2


def run(a) -> int:
    """Plan the request. -> exit code: 0 plan valid, 2 blocked or still invalid after one rerun, EXIT_LIMIT (3) plan valid but plan-review
    gaps remain after the fix rounds."""
    goal = read_text(a.prompt_file)
    model = getattr(a, "model", MODEL_SONNET) or MODEL_SONNET  # --model opus: known ahead to need Opus, skip the Sonnet pass
    if a.dry_run:
        prompt = build_prompt(a, model, goal, "")
        cmd = ["claude", *claude.claude_args("architect", model, EFFORT[model], prompt, a.dir, scratch=scratch.own_scratch(feature_dir(a), a.dir))]
        print(f"model: {model}\n" + prompt + "\n\n" + " ".join(shlex.quote(x) for x in cmd[:-1]) + " <prompt>")
        return 0
    write_text(os.path.join(feature_dir(a), REQUEST_FILE), goal)
    ensure(a.dir, a.feature, feature_dir(a), goal)  # a feature not made from the backlog gets its entries from the request
    plan_criteria.clear(feature_dir(a))
    plan_gap_keys.clear_history(feature_dir(a))  # a new run is a new review cycle: an earlier run's repeat must not fail this one
    c = Ctx(Run(stage=a.feature, dir=a.dir, session=getattr(a, "session", None)))
    step(c, "startup", "start")
    extra = plan_pack.write(a, goal, a.feature) + code_context(a, goal)
    step(c, "startup", "done")
    _, v = _architect_session(a, c, model, goal, extra)
    model = MODEL_SONNET  # a plan fix follows named findings: Sonnet repairs the plan of either model
    if v == "BLOCKED":
        print(blocked_report(a))
        return 2
    plan_fix_guard.save_state(feature_dir(a))  # the plan as written: a lead edit from here is restored by a plan-fix round
    step(c, "check", "start")
    n, probs = check_now(a, goal)
    step(c, "check", "done", tasks=n, errors=len(errors_of(probs)))
    if errors_of(probs) and script_repair(a, probs):
        n, probs = check_now(a, goal)
    if errors_of(probs):
        _plan_fix(a, c, model, goal, probs)
        n, probs = check_now(a, goal)
    n, probs = testrun_check(a, c, model, goal, n, probs)
    if errors_of(probs):
        return _plan_problems_out(probs)
    n, probs, gaps = review_plan(a, c, model, goal, n, probs)
    if errors_of(probs):
        print("\n".join(probs))
        return 2
    plan_shape.record_over(c, probs)
    rounds = sum(1 for s in c.sess if s["id"] == PLAN_FIX)
    print("\n".join([*probs, f"OK {n} tasks (plan-fix rounds: {rounds})"]))
    return _gaps_block(a, gaps) if gaps else _clear_gaps(a)


def _gaps_block(a, gaps) -> int:
    """Plan-review gaps still open after the fix rounds: the GAPS: block as the run's last output, also written to GAPS_FILE.
    The stale PLAN_REVIEW_GAPS_FILE goes: the final pass owns the gaps. -> EXIT_LIMIT."""
    block = "\n".join(["GAPS:", *gaps])
    write_text(os.path.join(feature_dir(a), GAPS_FILE), block + "\n")
    _drop_review_gaps(a)
    print(block)
    return EXIT_LIMIT


def _clear_gaps(a) -> int:
    """No gaps left: drop the GAPS_FILE and the PLAN_REVIEW_GAPS_FILE of an earlier run so they do not outlive their gaps. -> 0."""
    _drop(os.path.join(feature_dir(a), GAPS_FILE))
    _drop_review_gaps(a)
    return 0


def _drop_review_gaps(a) -> None:
    """Remove PLAN_REVIEW_GAPS_FILE from the feature root and from every phase folder: cli_feature writes it into phases/<dir>."""
    d = feature_dir(a)
    for folder in [d, *(os.path.join(d, "phases", p["dir"]) for p in read_phases(a))]:
        _drop(os.path.join(folder, PLAN_REVIEW_GAPS_FILE))


def _drop(path) -> None:
    """Remove path when it exists."""
    if os.path.exists(path):
        os.remove(path)
