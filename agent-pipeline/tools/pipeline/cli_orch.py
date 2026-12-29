"""Thin orchestrator: the main Claude session executes, this script decides. No model calls in here.

    python3 -I /root/.claude/tools/orch.py next   --stage s1 [--dir .]
    python3 -I /root/.claude/tools/orch.py report --stage s1 --id a3 [--dir .]      (no text: the agent wrote .work/s1/reports/report-a3.md)
    python3 -I /root/.claude/tools/orch.py leads --stage s1 [--key plan] --text "goal"
        (local.py find hits for a brief, cached in .work/s1/leads/leads-<key>.md)
    python3 -I /root/.claude/tools/orch.py triggers [--stage s1]     (log of every Opus-class / high-effort call: why, outcome, important?)
    python3 -I /root/.claude/tools/orch.py retro --stage s1          (retro signals from the logs; `done` already says "retro needed" when any tripped)
    python3 -I /root/.claude/tools/orch.py retry|skip --stage s1 --step task-2|merge-w1|final-test|audit-sec|fix-1
        [--from review] [--note "what the lead changed"] [--addendum "text for the task file"]
        (--addendum, retry only: appends an `## ADDENDUM <UTC time>` block to the step's task file
        and sets the note; script steps have no task file and refuse it)
        (--from review: dev is DONE, only the reviewer reruns on the existing dev result)

`next` prints ONE json line: {"action":"dispatch","dispatches":[{"id":"a3","agent":"dev","model":"haiku","prompt":"..."}, ...]}
or {"action":"done"|"ask_main","message":"..."}. All dispatches of one `next` are independent (one Graph batch): the main session
starts them together in ONE message, then calls `report` for each id. It never reads, summarizes or retypes agent output: the
agents write full reports to files and reply with one fixed line, so its context stays flat. Agents may use local.py for search.
The Graph, the rounds and the prompts are plain code (from .work/<stage>/TASKS.md). A verdict is the first line `VERDICT: X` of the
agent's report (dev: DONE|ESCALATE|BLOCKED, reviewer: PASS|FAIL|ESCALATE); without it, an `ESCALATE:` line or plain heuristics apply and
an unclear report takes the safe verdict (BLOCKED/FAIL), so a bad guess costs at most a round. 2 failed rounds go to the main session.
Extra agents (any type) can be requested by file by whoever writes it (a planner, the main session): a brief file and
.work/<stage>/requests/<name>.json {"agent":"researcher","model":"haiku"|null,"brief":".work/<stage>/brief-x.md"};
`next` validates it (agent exists in the agents dir, brief inside .work/<stage>/, dispatch budget, gate for outward-facing
agents) and emits the normal dispatch. Rejections are logged as events.
Phases (flags line in TASKS.md: `flags: ui docs index push merge test audit retro clean publish audit-low audit-high`):
per batch dev -> reviewer, then `merger` squash-merges the batch into
dev and runs the tests on top; after ALL batches:
tester (+web-tester with ui), docs-writer (with docs), then audit-run (script, if AUDIT.md has audit-tools),
sec || ux (ux only with ui + a ```ux block in AUDIT.md), then arch always (reads their reports).
Audit verdict CLEAN | FIXES | BLOCKED: FIXES starts ONE fix cycle (architect appends fix tasks + a new batch to TASKS.md,
they run as normal batches: dev -> reviewer -> merger, then only the audits that said FIXES run again,
Haiku low if all fix tasks were mechanical), a second FIXES
or any BLOCKED/FAIL anywhere goes to the main session (`ask_main`). The main session (the lead) may fix the cause itself (read the named report, edit,
run a command), then `retry --step X --note TEXT` (X runs again with the note in front of its prompt) or `skip --step X`;
`/run-feature` goes on from that same place.
A retry note names the file, the line and the replacement text; an intent-only note ("make it pass") is ignored by the dev.
After the audits: `master-merged` (script `pr_steps.py merge` squash-merges a green PR;
otherwise a pause: the lead squash-merges the stage branch into master, then `orch.py skip --step master-merged`)
-> `push-master` (merger, skipped by `no-push`/`no-merge`) -> `republish` (publisher, only with a `PUBLISH:` line) ->
`index-refresh` (default on, `no-index` off; also run as a script after each batch merge, failure only warns) -> `live-check` (ui); FAIL -> ask_main.
State: .work/<stage>/orch.jsonl (append-only events).
"""

import argparse
import os
import re
import sys

from . import cli_orch_cmds, cli_orch_logs, cli_orch_retry, cli_orch_verdicts, cli_retry, lead_context, rebase_fix, retry_note, worktree_base
from .audit_intake import intake_report
from .briefs import last_report_file, lead_note_line, leads_for
from .cli_orch_logs import chain_text, cmd_triggers, why_from
from .cli_orch_warm import warm_index
from .cli_retry import WHY_MAX, cmd_sync_stage
from .configuration import (
    ARCHITECT,
    AUDITORS,
    BACKLOG_WRAPPER,
    CHAIN_FILE,
    CLEAN,
    CLEANUP_WT_DIR,
    DONE,
    ESCALATE,
    EV_DISPATCH,
    EV_REPORT,
    EV_RETRY,
    EV_SESSION_END,
    FAIL,
    FIXES,
    JOB_DIR_MIN_PARTS,
    KIND_AUDIT,
    KIND_FIX_PLAN,
    MANUAL_RETRY_KEY,
    PASS,
    RETRY_DISCARD_FLAG,
    RETRY_FROM_FLAG,
    REVIEWER,
    SCRIPT_REPEAT_MAX,
    SESSION_END_UNKNOWN,
    SKIP_REMINDER,
    WORK_DIR,
    tool_cmd,
)
from .configuration.verdicts import EVENT_MARKS_KEY
from .entry import name_of_stage
from .event_cause import dispatch_fields, report_fields, same_ask
from .event_links import dispatch_links
from .graph import decide, while_running
from .nits_store import NITS_ERROR_KEY, report_nits
from .plan_files import is_last_phase, plan_digest
from .plan_start_gate import plan_check_ask, start_blocking_problems
from .remit_split import remit_verdict
from .report_marks import record_marks
from .requests import take_request
from .run import Run
from .steps_fields import fix_round_fields, mark_round_origin, step_kind
from .triggers import is_trigger, log_trigger, retro_signals
from .util import add_subcommand, append_event, jprint, live_dispatch_ids, paths, read_jsonl, read_text, unreported, work_path, write_text
from .verdicts import has_verdict_line


def cmd_retro(a) -> None:
    sig = retro_signals(a)
    print("\n".join(f"RETRO {n}: {t}" for n, t in sig) if sig else "RETRO: no log signals tripped")
    rn = work_path(paths(a)[0], "retro-numbers.md")
    print(
        f"Transcript numbers (context, turns, cost): {rn}"
        if os.path.exists(rn)
        else f"No {rn} (flag no-retro, or the stage is not finished): run retro/retro_numbers.py --orch .work/{a.stage}/orch.jsonl yourself."
    )
    print(cli_orch_logs.incident_lines(a))
    print(f"Write .work/{a.stage}/retro/retro.md (<= 15 lines: tripped signals with numbers, one-line cause each, the pipeline change made in the same pass).")


def _record_dispatch(a, log, evs, d):
    """Log one dispatch (and its trigger); the lead's note from `retry --note` goes in front of the re-run agent's prompt."""
    note = retry_note.latest_note(evs, d["task"])
    if note and d["agent"] != "script":
        d["prompt"] = f"{lead_note_line(note, last_report_file(evs, d['task']))}\n{d['prompt']}"
    d["kind"] = step_kind(d)
    trig = is_trigger(d)
    append_event(
        log,
        {
            "ev": "dispatch",
            "id": d["id"],
            "task": d["task"],
            "role": d["role"],
            "agent": d["agent"],
            "model": d["model"],
            "kind": d["kind"],
            "trig": trig,
            "free": bool(d.get("free")),
            "head": d.get("head") or "",
            "why": (why := d.get("why") or why_from(evs, d)),  # computed once: the cause and extra_round fields read it too
            **dispatch_fields(why),
            **dispatch_links(evs, d),  # the report this dispatch reacts to (answers)
            **({"tasks": d["tasks"]} if d.get("tasks") else {}),  # a late merge batch: the tasks it covers
            **fix_round_fields(paths(a)[0], evs, d),
        },
    )
    if trig:
        log_trigger(
            a,
            {
                "ev": "trigger",
                "id": d["id"],
                "step": d["task"],
                "agent": d["agent"],
                "model": d["model"],
                "effort": d.get("effort"),
                "why": d.get("why", ""),
            },
        )


def _repeating_script(evs, d) -> bool:
    """True when the script step `d` already ran SCRIPT_REPEAT_MAX times with the same `why` since the task's last agent report
    or manual `retry`:
    its result is not being read, and running it again would loop."""
    if d["agent"] != "script":
        return False
    why, runs = d.get("why") or why_from(evs, d), 0
    for e in reversed(evs):
        if e.get("task") != d["task"]:
            continue
        if (e["ev"] == EV_REPORT and e.get("role") != "script") or (e["ev"] == EV_RETRY and e.get(MANUAL_RETRY_KEY)):
            break
        runs += e["ev"] == EV_DISPATCH and e.get("role") == "script" and e.get("why") == why
    return runs >= SCRIPT_REPEAT_MAX


def _dispatch_action(a, log, evs, act):
    if stuck := next((d for d in act["dispatches"] if _repeating_script(evs, d)), None):
        orch, name, step_id = tool_cmd("orch.py"), name_of_stage(a.stage), stuck["task"]
        msg = (
            f"{step_id}: the same script step ran {SCRIPT_REPEAT_MAX} times with no new agent report; see orch.jsonl. "
            f"Fix the cause, then `{orch} retry {name} --step {step_id}`, or drop the step with `{orch} skip {name} --step {step_id}`"
        )
        _log_ask(log, evs, msg)
        return {"action": "ask_main", "message": msg}
    for d in act["dispatches"]:
        _record_dispatch(a, log, evs, d)
    return {
        "action": "dispatch",
        "dispatches": [
            {k: v for k, v in d.items() if k not in ("task", "why", "free", "head", "tasks") and not (k == "effort" and v is None)} for d in act["dispatches"]
        ],
    }


def _retro_suffix(a):
    """-> text to append to the final message when retro signals tripped, else ''."""
    if os.path.exists(work_path(paths(a)[0], "retro.md")):  # retro already written: never ask again
        return ""
    sig = retro_signals(a)
    if not sig:
        return ""
    seen: dict = {}
    for n, t in sig:
        seen.setdefault(n, []).append(t)
    why = "; ".join(f"{n}" + (f" x{len(ts)}" if len(ts) > 1 else "") + f" - {ts[0][:90]}" for n, ts in seen.items())  # each trigger once, with its reason
    return f"; retro needed [{why}]: {_retro_step(a)}"


def _retro_step(a):
    """-> the retro step the lead runs: the whole feature for its last phase (feature_retro.py reads every phase), else this stage's retro."""
    w, _ = paths(a)
    if is_last_phase(w):
        feature = os.path.dirname(os.path.dirname(a.stage))
        return (
            f"run `{tool_cmd('retro/feature_retro.py')} --feature-dir {WORK_DIR}/{feature}` "
            f"and write {WORK_DIR}/{feature}/retro.md (last phase: the whole feature)"
        )
    return f"run `orch.py retro --stage {a.stage}` and write .work/{a.stage}/retro/retro.md"


def _log_ask(log, evs, message):
    """Record an `ask` event unless the last event is the same ask: a lead calling `next` again
    before changing anything is not a new question (retro counts asks)."""
    if not (evs and same_ask(evs[-1], message)):
        append_event(log, {"ev": "ask", "message": message})


def _session_end_note(evs, dispatch_id) -> str:
    """-> the suffix naming why the session of an unreported dispatch ended (its last session_end event), or that the reason is unknown."""
    ends = [e for e in evs if e["ev"] == EV_SESSION_END and e.get("id") == dispatch_id]
    return f"; session ended: {ends[-1]['reason'] if ends else SESSION_END_UNKNOWN}"


def next_decision(a) -> dict:
    warm_index(a)
    w, log = paths(a)
    a, evs = Run.of(a).at(in_flight=Run.of(a).in_flight | live_dispatch_ids(w)), read_jsonl(log)  # a running driver run: wait for its dispatches
    pending = [i for i in unreported(evs) if i not in a.in_flight]
    dead = pending[0] if pending else ""
    msg = f"dispatch {dead} was never reported; run `orch.py report --id {dead}`{_session_end_note(evs, dead)}" if pending else plan_check_ask(w, evs)
    if msg:
        if (ask := while_running(a, {"action": "ask_main", "message": msg}))["action"] == "ask_main":
            _log_ask(log, evs, msg)
        return ask
    act = take_request(a, w, log)
    if act and act["action"] == "dispatch":
        act = {"action": "dispatch", "dispatches": [act]}
    act = act or decide(a)
    if act["action"] == "dispatch":
        act = _dispatch_action(a, log, evs, act)
    elif act["action"] == "ask_main":
        _log_ask(log, evs, act["message"][:80])
    elif act["action"] == "done":
        write_text(os.path.join(paths(a)[0], CHAIN_FILE), chain_text(evs))
        act["message"] += _retro_suffix(a)
    return act


def cmd_next(a) -> dict:
    jprint(d := next_decision(a))
    return d


def cmd_leads(a) -> None:
    """For the lead's briefs (planning architect, any agent): mandatory first search, paste the output into the brief."""
    print(leads_for(a, a.key, a.text).strip())


def cmd_chain(a) -> None:
    w, log = paths(a)
    text = chain_text(read_jsonl(log))
    write_text(os.path.join(w, CHAIN_FILE), text)
    print(text, end="")


def _materialize_audit(w, d, v, body):
    """Auditors have no Write tool: copy the report to audits/<step>.md when a FIXES/CLEAN audit left no such file. Never overwrites."""
    if d["role"] not in AUDITORS or v not in (CLEAN, FIXES) or step_kind(d) != KIND_AUDIT:
        return
    dest = work_path(w, f"{d['task']}.md", create=True)
    if not os.path.exists(dest):
        write_text(dest, body)


def _worktree_report(a, d):
    """-> the job worktree's report file of dispatch d (the dev wrote it there, not in the main checkout) when it exists, else None."""
    if not (a.dir and d.get("task")):  # no job worktree without a project dir or a task (non-dev dispatches)
        return None
    root = worktree_base.layout(a.dir, a.stage, d["task"])[2]
    f = work_path(os.path.join(root, WORK_DIR, a.stage), f"report-{a.id}.md")
    return f if os.path.isfile(f) else None


def _fill_report_file(a, d, f) -> None:
    """Fill the main report F of dispatch D: take the job worktree's report when F has no VERDICT line, then --text only fills a missing/blank F."""
    if not has_verdict_line(read_text(f)):  # the main report has no VERDICT line: take the job worktree's report when it has one
        wt_f = _worktree_report(a, d)
        if wt_f and has_verdict_line(read_text(wt_f)):
            write_text(f, read_text(wt_f))
    if a.text and not read_text(f).strip():  # --text only fills a missing/blank file
        write_text(f, a.text)


_OVERRIDE_VERDICT = re.compile(rf"^\s*(?:VERDICT\s*:\s*)?({PASS}|{FAIL}|{ESCALATE})\b")


def _override_verdict(a, d, f):
    """-> (verdict, reason) of a lead override: --text names PASS, FAIL or ESCALATE and is appended to the reviewer report file `f`."""
    m = _OVERRIDE_VERDICT.match(a.text)
    if not m:
        sys.exit("orch: --override needs --text starting with PASS, FAIL or ESCALATE")
    if d["role"] != REVIEWER:
        sys.exit(f"orch: --override applies to a reviewer report, {a.id} is a {d['role']} report")
    write_text(f, read_text(f).rstrip("\n") + "\n\n" + a.text.strip() + "\n")
    return m.group(1), f"lead override: {a.text.strip()}"[:WHY_MAX]


PLAN_CHECK_RETRY = "plan_check"  # key of a retry event that carries the start-check problems of a fix plan


def plan_check_after_report(w, log, evs, d, v) -> None:
    """A fix-plan architect report DONE: the start checks run on stage folder W at once. Problems go back as the note of one more
    fix-plan run (one retry event, the retry note path); a clean plan changes nothing."""
    if d["role"] != ARCHITECT or step_kind(d) != KIND_FIX_PLAN or v != DONE:
        return
    if d.get("plan") == plan_digest(w):  # the round wrote no task: the stage plan is unchanged, nothing new to check
        return
    probs = start_blocking_problems(w, fix_plan=True)
    if probs and not any(e["ev"] == EV_RETRY and e.get(PLAN_CHECK_RETRY) and e["task"] == d["task"] for e in evs):
        append_event(log, {"ev": EV_RETRY, "task": d["task"], "note": "\n".join(probs), PLAN_CHECK_RETRY: True})


def cmd_report(a) -> None:
    w, log = paths(a)
    evs = read_jsonl(log)
    d = [e for e in evs if e["ev"] == EV_DISPATCH and e["id"] == a.id]
    if not d:
        sys.exit(f"orch: unknown dispatch id {a.id}")
    d = d[0]
    if a.replace and not a.text:
        sys.exit("orch: --replace needs --text (the reply to record)")
    f = work_path(w, f"report-{a.id}.md", create=True)
    if a.override:  # lead verdict on a reviewer report: the --text note is the verdict, nothing is re-parsed or remit-filtered
        v, reason = _override_verdict(a, d, f)
        body = read_text(f)
        ignored = []
        append_event(log, {"ev": "override", "id": a.id, "task": d["task"], "role": d["role"], "verdict": v, "note": a.text.strip()[:WHY_MAX], "file": f})
    else:
        if a.replace:  # relay of a researcher reply: its text replaces the existing report, the verdict is read from it
            write_text(f, a.text)
        else:
            _fill_report_file(a, d, f)
        body = read_text(f)
        v, reason = cli_orch_verdicts.report_verdict(d, body, a.id)
        v, ignored = remit_verdict(a, d, v, body)
    if ignored:
        reason = f"ignored {len(ignored)} finding(s) outside the {d['role']} remit: " + "; ".join(x[:WHY_MAX] for x in ignored)
        append_event(log, {"ev": "ignored", "id": a.id, "task": d["task"], "role": d["role"], "findings": ignored})
    v, reason, intake_fields = intake_report(a.dir, a.stage, w, d, body, v, reason, evs)  # auditor reports: the nits answers (audit_intake)
    _materialize_audit(w, d, v, body)
    nits_err = report_nits(a.dir, a.stage, a.id, body) if d["role"] == REVIEWER else ""  # every reviewer report: its nit and inherited items
    rep = {"ev": "report", "id": a.id, "task": d["task"], "role": d["role"], "verdict": v, "reason": reason}
    nits_field = {**({NITS_ERROR_KEY: nits_err} if nits_err else {}), **intake_fields}
    append_event(
        log, {**rep, **report_fields(reason), "why": cli_orch_verdicts.report_why(body), "file": f, EVENT_MARKS_KEY: record_marks(body, v), **nits_field}
    )
    mark_round_origin(w, d)  # a fix-plan round: the tasks it added get the Origin header, any verdict
    plan_check_after_report(w, log, evs, d, v)
    retried = cli_orch_verdicts.auto_retry(log, evs, d, reason)
    if d.get("trig"):
        log_trigger(a, {"ev": "outcome", "id": a.id, "step": d["task"], "agent": d["agent"], "verdict": v, "report": f})
    jprint({"recorded": a.id, "verdict": v, "why": cli_orch_verdicts.report_why(body), **({"retry": True} if retried else {})})


def cmd_reset(a) -> None:
    """retry: forget a step's history so it runs again. skip: count the step as satisfied (the owner decided)."""
    a.stage, a.dir = cli_retry.target_stage(a)
    _w, log = paths(a)
    timed_out = False
    warn: list = []
    if a.cmd == "skip":
        cli_orch_retry.skip_guard(a)
        timed_out = cli_orch_retry.skip_timeout_guard(a, log)  # before any write: a refused skip changes nothing
    else:
        done, warn = cli_orch_cmds.retry_prepare(a, log)
        if done:
            return
    ev = {
        "ev": a.cmd,
        "task": a.step,
        "note": a.note,
        **({MANUAL_RETRY_KEY: True} if a.cmd == "retry" else {}),
        **({"from": "review", "role": "reviewer"} if getattr(a, "from_step", "") == "review" else {}),
        **({"timed_out": True} if timed_out else {}),
    }
    chain = cli_orch_cmds.reset_fix_chain(log, a) if a.cmd == "retry" else []
    if conflict := getattr(a, "conflict", None):
        rebase_fix.reset(log, a.step)
        ev["conflict"] = conflict
    append_event(log, ev)
    last = (read_jsonl(log) or [{}])[-1]
    if (last.get("ev"), last.get("task")) != (a.cmd, a.step):  # a silent miss made the driver report the old BLOCKED again
        sys.exit(f"orch: {a.cmd} for {a.step} was not written to {log}")
    if a.cmd == "retry":
        cli_orch_cmds.announce_queued(a, chain)
    if a.cmd == "skip":
        print(SKIP_REMINDER.format(backlog=BACKLOG_WRAPPER, step=a.step), file=sys.stderr)
    jprint(
        {
            "recorded": a.cmd,
            "step": a.step,
            "log": log,
            "next": "the driver has exited: stop the old Monitor (TaskStop), then relaunch the driver; old BLOCKED lines are stale",
            **({"warn": cli_orch_retry.prereq_warning(a, warn)} if warn else {}),
        }
    )


def _refuse_in_job_worktree(cwd: str, cmd: str) -> None:
    """retry/skip write the main checkout's orch log: refuse from inside a job worktree dir (<main>/<CLEANUP_WT_DIR>/...)."""
    parts = os.path.abspath(cwd).split(os.sep)
    if cmd not in ("retry", "skip") or CLEANUP_WT_DIR not in parts:
        return
    at = len(parts) - 1 - parts[::-1].index(CLEANUP_WT_DIR)  # the last worktree-dir component
    if len(parts) - at - 1 < JOB_DIR_MIN_PARTS:  # a job dir is <wt>/<stage>/<task>: a main checkout that lives under a `.wt` dir is not one
        return
    main_checkout = os.sep.join(parts[:at]) or os.sep
    sys.exit(f"orch {cmd}: cwd is a job worktree; run it from the main checkout {main_checkout} instead")


def main(argv=None) -> dict | None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (
        ("next", cmd_next),
        ("report", cmd_report),
        ("retry", cmd_reset),
        ("skip", cmd_reset),
        ("sync-stage", cmd_sync_stage),
        ("triggers", cmd_triggers),
        ("retro", cmd_retro),
        ("chain", cmd_chain),
        ("leads", cmd_leads),
    ):
        p = add_subcommand(
            sub, name, fn, stage_required=(name not in ("triggers", "retry", "skip", "sync-stage"))
        )  # retry/skip/sync-stage: NAME or --stage, checked in the command
        if name in ("retry", "skip", "sync-stage"):
            p.add_argument("name", nargs="?", default="", metavar="NAME", help="the feature (its open phase gets the step) or a phase path F/phases/NN")
        if name == "leads":
            p.add_argument("--key", default="plan")
            p.add_argument("--text", required=True)
        if name == "report":
            p.add_argument("--id", required=True)
            p.add_argument("--text", default="")
            p.add_argument(
                "--replace",
                action="store_true",
                help="with --text: overwrite the existing report of --id and record its new verdict; use it to relay a researcher reply "
                "that replaces a report already written (e.g. BLOCKED). Without it --text only fills a missing or blank report",
            )
            p.add_argument(
                "--override",
                action="store_true",
                help="with --text for a reviewer --id: the lead's verdict. --text starts with PASS, FAIL or ESCALATE; "
                "it is recorded as the verdict and appended to the report, which is not re-parsed",
            )
        if name in ("retry", "skip"):
            p.add_argument("--step", required=True)
            p.add_argument(
                "--note",
                default="",
                help="for retry: name the file, the line and the replacement text; an intent-only note is ignored by the dev",
            )
            if name == "retry":
                p.add_argument(
                    "--note-file",
                    default="",
                    help="for retry: a file under the stage notes folder (RETRY_NOTE_DIR) that holds the long note; "
                    "its text is read for the path lint and the dev gets the file path",
                )
                p.add_argument(RETRY_FROM_FLAG, dest="from_step", default="", choices=["", "review"])
                p.add_argument(
                    RETRY_DISCARD_FLAG,
                    dest="discard",
                    action="store_true",
                    help="for retry: drop the uncommitted tracked edits in the job worktree; without it a retry with such edits is refused",
                )
                p.add_argument("--addendum", default="")
                p.add_argument(
                    "--field", action="append", default=[], help="for retry: a task-file field to set (as cs-plan edit-task --field); pair each with --value"
                )
                p.add_argument("--value", action="append", default=[], help="for retry: the value of the --field before it")
                p.add_argument(
                    "--pick",
                    nargs="+",
                    default=[],
                    metavar="SHA",
                    help="rebuild the job branch from the stage tip "
                    "and cherry-pick these own commits of the job, in the given order; the other commits are dropped",
                )
                p.add_argument(
                    "--verify", action="store_true", help="run the task's Test lines and Done gates on the job commit; record DONE if green, start no dev"
                )
    a = ap.parse_args(argv)
    _refuse_in_job_worktree(os.getcwd(), a.cmd)
    lead_context.check()
    return a.fn(a)  # cmd_next returns its decision as a value: an in-process caller reads it, not stdout
