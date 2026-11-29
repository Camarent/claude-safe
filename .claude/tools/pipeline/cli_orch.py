"""Thin orchestrator: the main Claude session executes, this script decides. No model calls in here.

    python3 -I /root/.claude/tools/orch.py next   --stage s1 [--dir .]
    python3 -I /root/.claude/tools/orch.py report --stage s1 --id a3 [--dir .]      (no text: the agent wrote .work/s1/reports/report-a3.md)
    python3 -I /root/.claude/tools/orch.py leads --stage s1 [--key plan] --text "goal"     (local.py find hits for a brief, cached in .work/s1/leads/leads-<key>.md)
    python3 -I /root/.claude/tools/orch.py triggers [--stage s1]     (log of every Opus-class / high-effort call: why, outcome, important?)
    python3 -I /root/.claude/tools/orch.py retro --stage s1          (retro signals from the logs; `done` already says "retro needed" when any tripped)
    python3 -I /root/.claude/tools/orch.py retry|skip --stage s1 --step task-2|merge-w1|final-test|audit-sec|fix-1 [--from review] [--note "what the lead changed"] [--addendum "text for the task file"]
        (--addendum, retry only: appends an `## ADDENDUM <UTC time>` block to the step's task file and sets the note; script steps have no task file and refuse it)
        (--from review: dev is DONE, only the reviewer reruns on the existing dev result)

`next` prints ONE json line: {"action":"dispatch","dispatches":[{"id":"a3","agent":"dev","model":"haiku","prompt":"..."}, ...]}
or {"action":"done"|"ask_main","message":"..."}. All dispatches of one `next` are independent (one Graph wave): the main session
starts them together in ONE message, then calls `report` for each id. It never reads, summarizes or retypes agent output: the
agents write full reports to files and reply with one fixed line, so its context stays flat. Agents may use local.py for search.
The Graph, the rounds and the prompts are plain code (from .work/<stage>/TASKS.md). A verdict is the first line `VERDICT: X` of the
agent's report (dev: DONE|ESCALATE|BLOCKED, reviewer: PASS|FAIL|ESCALATE); without it, an `ESCALATE:` line or plain heuristics apply and
an unclear report takes the safe verdict (BLOCKED/FAIL), so a bad guess costs at most a round. 2 failed rounds go to the main session.
Extra agents (any type) can be requested by file by whoever writes it (a planner, the main session): a brief file and
.work/<stage>/requests/<name>.json {"agent":"researcher","model":"haiku"|null,"brief":".work/<stage>/brief-x.md"};
`next` validates it (agent exists in the agents dir, brief inside .work/<stage>/, dispatch budget, gate for outward-facing
agents) and emits the normal dispatch. Rejections are logged as events.
Phases (flags line in TASKS.md: `flags: ui docs index push merge test audit retro clean publish audit-low audit-high`): per wave dev -> reviewer, then `merger` squash-merges the wave into
dev and runs the tests on top; after ALL waves: tester (+web-tester with ui), docs-writer (with docs), then audit-run (script, if AUDIT.md has audit-tools), sec || ux (ux only with ui + a ```ux block in AUDIT.md), then arch always (reads their reports).
Audit verdict CLEAN | FIXES | BLOCKED: FIXES starts ONE fix cycle (architect appends fix tasks + a new wave to TASKS.md, they run as normal waves: dev -> reviewer -> merger, then only the audits that said FIXES run again, Haiku low if all fix tasks were mechanical), a second FIXES
or any BLOCKED/FAIL anywhere goes to the main session (`ask_main`). The main session (the lead) may fix the cause itself (read the named report, edit,
run a command), then `retry --step X --note TEXT` (X runs again with the note in front of its prompt) or `skip --step X`; `/run-feature` goes on from that same place.
A retry note names the file, the line and the replacement text; an intent-only note ("make it pass") is ignored by the dev.
After the audits: `master-merged` (script `pr_steps.py merge` squash-merges a green PR; otherwise a pause: the lead squash-merges the stage branch into master, then `orch.py skip --step master-merged`) -> `push-master` (merger, skipped by `no-push`/`no-merge`) -> `republish` (publisher, only with a `PUBLISH:` line) -> `index-refresh` (default on, `no-index` off; also run as a script after each wave merge, failure only warns) -> `live-check` (ui); FAIL -> ask_main.
State: .work/<stage>/orch.jsonl (append-only events).
"""

import argparse
import datetime
import os
import re
import subprocess
import sys

from . import driver_probe, gitx, lead_context, retry_note, verify_retry, worktree
from .briefs import last_report_file, lead_note_line, leads_for
from .configuration import (
    ADDENDUM_HEADING,
    ADDENDUM_TIME_FORMAT,
    AUDITOR_REMIT,
    AUDITORS,
    BLOCKED,
    CLEAN,
    DONE,
    ENV_NO_INDEX,
    EV_DISPATCH,
    EV_REPORT,
    EV_RETRY,
    FIXES,
    METRICS_LOG,
    WORK_DIR,
    project,
    repo_dir,
    test_env,
    tool_cmd,
    work_branch,
)
from .entry import resolve_open_phase
from .graph import decide
from .plan_files import is_last_phase
from .requests import take_request
from .slow_suite import REASON
from .steps import PLAN_GAP_RE
from .steps_verify import blocked_for_checks
from .triggers import is_trigger, log_trigger, retro_signals, trigger_log
from .util import TOOLS, add_subcommand, append_event, append_jsonl, jprint, now, paths, read_jsonl, read_text, stage_root, unreported, work_path, write_text
from .verdicts import ROLES, is_unclear, missing_note, verdict


def cmd_triggers(a) -> None:
    """One line per trigger: when, stage, step, agent model/effort, outcome, important?, why."""
    recs = read_jsonl(trigger_log(a))
    out = {(r["stage"], r["id"]): r["verdict"] for r in recs if r["ev"] == "outcome"}
    for r in recs:
        if r["ev"] != "trigger" or (a.stage and r["stage"] != a.stage):
            continue
        v = out.get((r["stage"], r["id"]), "pending")
        imp = "yes" if v in ("FIXES", "MISSING", "BLOCKED", "FAIL") else "no" if v != "pending" else "?"
        print(
            f"{r['ts']} {r['stage']} {r['id']} {r['step'] or 'request'} {r['agent']} {r.get('model') or 'default'}/{r.get('effort') or 'default'} -> {v} important={imp} | {r['why']}"
        )


def _incident_lines(a):
    """Retro: suspected reviewer misses (red final-test, merge-fix, blocked pr-ready) matched to the task patches `wt.py merge` saved. Never fails the retro."""
    try:
        if TOOLS not in sys.path:
            sys.path.insert(0, TOOLS)
        from retro import incidents

        return "\n".join(incidents.render(incidents.scan(os.path.abspath(getattr(a, "dir", ".")), a.stage), a.stage))
    except Exception as e:
        return f"INCIDENTS: scan failed ({e})"


def cmd_retro(a) -> None:
    sig = retro_signals(a)
    print("\n".join(f"RETRO {n}: {t}" for n, t in sig) if sig else "RETRO: no log signals tripped")
    rn = work_path(paths(a)[0], "retro-numbers.md")
    print(
        f"Transcript numbers (context, turns, cost): {rn}"
        if os.path.exists(rn)
        else f"No {rn} (flag no-retro, or the stage is not finished): run retro/retro_numbers.py --orch .work/{a.stage}/orch.jsonl yourself."
    )
    print(_incident_lines(a))
    print(f"Write .work/{a.stage}/retro/retro.md (<= 15 lines: tripped signals with numbers, one-line cause each, the pipeline change made in the same pass).")


def warm_index(a) -> None:
    """Keep the code search index fresh without anyone waiting for it: at most once a minute, start `local.py index` for the project in the background.
    Cheap when nothing changed (about a second); after a merge or on a new worktree only the changed files are re-read, and vectors come from the shared cache.
    ORCH_NO_INDEX=1 turns it off."""
    tool = os.path.join(TOOLS, "search", "local.py")
    w, _ = paths(a)
    stamp = os.path.join(w, ".index-warm")
    try:
        if os.environ.get(ENV_NO_INDEX) or not os.path.exists(tool) or not os.path.isdir(a.dir):
            return
        if os.path.exists(stamp) and now() - os.path.getmtime(stamp) < 60:
            return
        os.makedirs(w, exist_ok=True)
        open(stamp, "w").close()
        subprocess.Popen(
            [sys.executable, "-I", tool, "index", "--root", a.dir],
            stdin=subprocess.DEVNULL,
            stdout=open(os.path.join(w, "index.log"), "ab"),  # noqa: SIM115  # handle outlives this function
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError:
        pass  # a missing index only makes search slower, never blocks the stage


def _record_dispatch(a, log, evs, d):
    """Log one dispatch (and its trigger); the lead's note from `retry --note` goes in front of the re-run agent's prompt."""
    note = next((e.get("note") for e in reversed([e for e in evs if e.get("task") == d["task"] and e["ev"] == EV_RETRY])), "")
    if note and d["agent"] != "script":
        d["prompt"] = f"{lead_note_line(note, last_report_file(evs, d['task']))}\n{d['prompt']}"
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
            "trig": trig,
            "free": bool(d.get("free")),
            "head": d.get("head") or "",
            "why": d.get("why") or why_from(evs, d),
            **({"tasks": d["tasks"]} if d.get("tasks") else {}),  # a late merge batch: the tasks it covers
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


def _dispatch_action(a, log, evs, act):
    for d in act["dispatches"]:
        _record_dispatch(a, log, evs, d)
    return {
        "action": "dispatch",
        "dispatches": [
            {k: v for k, v in d.items() if k not in ("task", "role", "why", "free", "head", "tasks") and not (k == "effort" and v is None)}
            for d in act["dispatches"]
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
        return f"run `{tool_cmd('retro/feature_retro.py')} --feature-dir {WORK_DIR}/{feature}` and write {WORK_DIR}/{feature}/retro.md (last phase: the whole feature)"
    return f"run `orch.py retro --stage {a.stage}` and write .work/{a.stage}/retro/retro.md"


def _log_ask(log, evs, message):
    """Record an `ask` event unless the last event is the same ask: a lead calling `next` again before changing anything is not a new question (retro counts asks)."""
    last = evs[-1] if evs else {}
    if last.get("ev") == "ask" and last.get("message") == message:
        return
    append_event(log, {"ev": "ask", "message": message})


def cmd_next(a) -> None:
    warm_index(a)
    w, log = paths(a)
    evs = read_jsonl(log)
    pending = unreported(evs)
    if pending:
        msg = f"dispatch {pending[0]} was never reported; run `orch.py report --id {pending[0]}`"
        _log_ask(log, evs, msg)
        jprint({"action": "ask_main", "message": msg})
        return
    act = take_request(a, w, log)
    if act and act["action"] == "dispatch":
        act = {"action": "dispatch", "dispatches": [act]}
    act = act or decide(a)
    if act["action"] == "dispatch":
        act = _dispatch_action(a, log, evs, act)
    elif act["action"] == "ask_main":
        _log_ask(log, evs, act["message"][:80])
    elif act["action"] == "done":
        write_text(os.path.join(paths(a)[0], "chain.md"), chain_text(evs))
        act["message"] += _retro_suffix(a)
    jprint(act)


def why_from(evs, d) -> str:
    """One-line reason a step runs now: the last event of the same task that led here."""
    prev = [e for e in evs if e.get("task") == d["task"] and e["ev"] in ("report", "retry", "skip")]
    if not prev:
        return "first run of this step"
    e = prev[-1]
    if e["ev"] == EV_REPORT:
        return f"after {e.get('role')} {e.get('verdict')}" + (f" ({e['reason']})" if e.get("reason") else "")
    return f"{e['ev']} by lead" + (f": {e['note'][:80]}" if e.get("note") else "")


def chain_text(evs) -> str:
    """Log of every agent call in order: number, id, agent/model, task, reason, verdict."""
    out: list = []
    verdicts = {e["id"]: e.get("verdict") for e in evs if e["ev"] == EV_REPORT}
    for e in (x for x in evs if x["ev"] == EV_DISPATCH):
        out.append(
            f"{len(out) + 1}. {e['id']} {e['agent']}/{e.get('model') or 'default'} {e.get('task')}: {e.get('why') or '-'} -> {verdicts.get(e['id'], 'no report')}"
        )
    return "\n".join(out) + "\n"


def cmd_leads(a) -> None:
    """For the lead's briefs (planning architect, any agent): mandatory first search, paste the output into the brief."""
    print(leads_for(a, a.key, a.text).strip())


def cmd_chain(a) -> None:
    w, log = paths(a)
    text = chain_text(read_jsonl(log))
    write_text(os.path.join(w, "chain.md"), text)
    print(text, end="")


def _report_verdict(d, text, report_id=""):
    if d["role"] not in ROLES:
        return ("REPORTED", "") if text.strip() else ("MISSING", "no report file written")
    if not text.strip():
        return ROLES[d["role"]][1], "no report file written"
    return verdict(d["role"], text, report_id)


WHY_MAX = 300
REFRESH_PROGRESS = "orch: retry {step}: rebasing the job branch onto the stage branch (a slow rebase can take a while)"
_WHY_LINE = re.compile(r"^(?:VERDICT:\s*)?(?:BLOCKED|ESCALATE|FAIL|PASS|DONE|OK)\b:?\s*(.*)$")
_HANDOFF_LINE = re.compile(r"^\W*REPORT\s+\S+\W*$")  # the agent's last reply line `REPORT <id>`: a handoff, never a reason


def _report_why(text):
    """First line that says why: verdict-line text, else the first non-verdict line; a bare verdict word when the report says no more. Skips the `REPORT <id>` handoff line. Cut to WHY_MAX chars (a block reason names the file, command or branch; 80 cut it)."""
    verdict_word = ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or _HANDOFF_LINE.match(line):
            continue
        m = _WHY_LINE.match(line)
        if m:
            if m.group(1).strip():
                return m.group(1).strip()[:WHY_MAX]
            verdict_word = verdict_word or re.sub(r"^VERDICT:\s*", "", line).split()[0].strip("*:.")
            continue
        return line[:WHY_MAX]
    return verdict_word[:WHY_MAX]


def _auto_retry(log, evs, d, reason):
    """First unclear verdict of a role: run the agent once more. -> True when a retry was logged."""
    if (
        d["role"] not in ROLES
        or not is_unclear(reason)
        or any(e["ev"] == EV_RETRY and e.get("auto") and e.get("task") == d["task"] and e.get("role") == d["role"] for e in evs)
    ):
        return False
    append_event(
        log,
        {
            "ev": "retry",
            "task": d["task"],
            "auto": True,
            "role": d["role"],
            "note": missing_note(d["role"], reason),
            **({"from": "review"} if d["role"] == "reviewer" else {}),
        },
    )
    # a clean retry, no dev try consumed (the retry resets the task's history); the reason is kept for the retro
    append_jsonl(
        os.path.join(os.path.dirname(log), METRICS_LOG),
        {"ev": "auto_retry", "ts": now(), "id": d["id"], "task": d["task"], "role": d["role"], "reason": reason},
    )
    return True


def _materialize_audit(w, d, v, body):
    """Auditors have no Write tool: copy the report to audits/<step>.md when a FIXES/CLEAN audit left no such file. Never overwrites."""
    if d["role"] not in AUDITORS or v not in (CLEAN, FIXES) or not d["task"].startswith("audit-"):
        return
    dest = work_path(w, f"{d['task']}.md", create=True)
    if not os.path.exists(dest):
        write_text(dest, body)


def _older_only(d, v, body):
    """-> the older-file lines of an auditor's FIXES re-audit whose every severe line sits under the older-files heading (audit_phases.older_split); [] otherwise. Those findings are in files the fix commits did not touch and never block."""
    from .audit_phases import older_split  # lazy: audit_phases imports this package's graph

    if d["role"] not in AUDITORS or v != FIXES:
        return []
    severe, older = older_split(body)
    return [] if severe else older


def _remit_verdict(a, d, v, body):
    """-> (verdict, ignored lines). An auditor's FIXES caused only by FAIL lines on Plan.md checklist items outside its remit becomes CLEAN: those findings are logged as ignored, not fixed.
    An auditor's FIXES whose every severe line is a should-fix that repeats an open roadmap item (pipeline.json `roadmap_file`) becomes CLEAN the same way."""
    from .audit_phases import checklist_items, out_of_remit_split, plan_rel, roadmap_split  # lazy: audit_phases imports this package's graph

    cfg = project(a.dir)
    rel = cfg.get("roadmap_file", "")
    road = os.path.realpath(os.path.join(a.dir, rel)) if rel else ""
    inside = road and os.path.commonpath([road, os.path.realpath(a.dir)]) == os.path.realpath(a.dir)  # an absolute or ../ path never leaves the repo
    if d["role"] in AUDITORS and v == FIXES and inside and os.path.isfile(road):
        listed, severe = roadmap_split(body, read_text(road))
        if listed and len(listed) == len(severe):
            return CLEAN, listed
    older = _older_only(d, v, body)
    if older:
        return CLEAN, older

    remit = cfg.get("auditor_remit", AUDITOR_REMIT)
    if d["role"] not in remit or v != FIXES:
        return v, []
    items = checklist_items(read_text(os.path.join(a.dir, plan_rel(a.stage))))
    ignored, severe = out_of_remit_split(body, items, remit[d["role"]]) if items else ([], [])
    return (CLEAN, ignored) if ignored and not severe else (v, [])


_VERDICT_LINE = re.compile(r"^\s*VERDICT\s*:", re.M)


def _worktree_report(a, d):
    """-> the job worktree's report file of dispatch d (the dev wrote it there, not in the main checkout) when it exists, else None."""
    if not (a.dir and d.get("task")):  # no job worktree without a project dir or a task (non-dev dispatches)
        return None
    root = worktree.layout(a.dir, a.stage, d["task"])[2]
    f = work_path(os.path.join(root, WORK_DIR, a.stage), f"report-{a.id}.md")
    return f if os.path.isfile(f) else None


def _fill_report_file(a, d, f) -> None:
    """Fill the main report F of dispatch D: take the job worktree's report when F has no VERDICT line, then --text only fills a missing/blank F."""
    if not _VERDICT_LINE.search(read_text(f)):  # the main report has no VERDICT line: take the job worktree's report when it has one
        wt_f = _worktree_report(a, d)
        if wt_f and _VERDICT_LINE.search(read_text(wt_f)):
            write_text(f, read_text(wt_f))
    if a.text and not read_text(f).strip():  # --text only fills a missing/blank file
        write_text(f, a.text)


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
    if a.replace:  # relay of a researcher reply: its text replaces the existing report, the verdict is read from it
        write_text(f, a.text)
    else:
        _fill_report_file(a, d, f)
    body = read_text(f)
    v, reason = _report_verdict(d, body, a.id)
    v, ignored = _remit_verdict(a, d, v, body)
    if ignored:
        reason = f"ignored {len(ignored)} finding(s) outside the {d['role']} remit: " + "; ".join(x[:WHY_MAX] for x in ignored)
        append_event(log, {"ev": "ignored", "id": a.id, "task": d["task"], "role": d["role"], "findings": ignored})
    _materialize_audit(w, d, v, body)
    append_event(log, {"ev": "report", "id": a.id, "task": d["task"], "role": d["role"], "verdict": v, "reason": reason, "why": _report_why(body), "file": f})
    retried = _auto_retry(log, evs, d, reason)
    if d.get("trig"):
        log_trigger(a, {"ev": "outcome", "id": a.id, "step": d["task"], "agent": d["agent"], "verdict": v, "report": f})
    jprint({"recorded": a.id, "verdict": v, "why": _report_why(body), **({"retry": True} if retried else {})})


def _checks_green(a):
    """-> (note, gate command count) when the task's Test lines and the gates are green in its worktree, else None."""
    import testrun  # lazy: imports wt, which imports this package
    from audit import final_check

    v, note = testrun.run(a.stage, a.step, os.path.abspath(a.dir))
    cwd = testrun.workdir(a.dir, a.stage, a.step)
    if v != "DONE" or "skipped" in note or not cwd:
        return None
    cfg = project(a.dir)
    cmds = final_check.commands(cfg, cwd)
    results = final_check.run_all(cmds, cwd, {**os.environ, **test_env(cfg, a.dir)}, groups=final_check.gate_groups(cfg, cwd)) if cmds else []
    return None if any(r[1] for r in results) else (note, len(cmds))


def _job_has_commits(a):
    """True when the task's job branch holds commits its base branch lacks (a blocked dev with nothing committed has nothing to call done)."""
    info = worktree.live_job(a.dir, a.stage, a.step)
    if not info:
        return False
    r = gitx.try_out(info["root"], "rev-list", "--count", f"{info['base']}..{info['branch']}")
    return bool(r) and str(r).strip().isdigit() and int(str(r).strip()) > 0


def _next_retry_id(evs) -> str:
    """-> the next `retry-N` report id after the retry reports in EVS."""
    nums = [int(m.group(1)) for e in evs if (m := re.fullmatch(r"retry-(\d+)", str(e.get("id", ""))))]
    return f"retry-{max(nums, default=0) + 1}"


def _blocked_dev_is_green(a, log):
    """retry of a task whose last dev report is BLOCKED: run its Test lines and the gates in its worktree. -> True when both are green and `done` is recorded (no model call)."""
    evs = read_jsonl(log)
    reps = [e for e in evs if e.get("task") == a.step and e["ev"] == EV_REPORT and e.get("role") == "dev"]
    if not reps or reps[-1]["verdict"] != BLOCKED or not os.path.isfile(os.path.join(a.dir, WORK_DIR, a.stage, f"{a.step}.md")):
        return False
    if not blocked_for_checks(reps[-1]) or not _job_has_commits(a):
        return False
    ok = _checks_green(a)
    if not ok:
        return False
    note, n = ok
    rid = _next_retry_id(evs)
    f = work_path(paths(a)[0], f"report-{rid}.md", create=True)
    write_text(f, f"VERDICT: DONE\nretry check, no model call: {note}; {n} gate command(s) green.\n")
    append_event(
        log, {"ev": "report", "id": rid, "task": a.step, "role": "dev", "verdict": "DONE", "reason": "retry check green", "why": note[:WHY_MAX], "file": f}
    )
    jprint({"recorded": "done", "step": a.step, "log": log, "why": "Test lines and gates green: no model call"})
    return True


def _reset_fix_chain(log, a):
    """retry of merge-w{N}: its fix-gate devs and re-merges start fresh too, so the next red merge is not judged by the old g1/g2 reports."""
    m = re.fullmatch(r"merge-w(\d+)(-late\d*|-p\d+)?", a.step)  # also a late or partial merge: the same ladder under its suffix
    if not m:
        return
    n, tag = m.group(1), m.group(2) or ""
    ladder = [f"fix-gate-w{n}{tag}", f"fix-gate-w{n}{tag}-2", f"merge-w{n}{tag}-g1", f"merge-w{n}{tag}-g2"]
    if tag:  # a late or partial batch is finished once ANY step of its ladder is DONE, so the merger fix and the re-merge must restart too
        ladder += [f"merge-fix-w{n}{tag}", f"merge-w{n}{tag}-2"]
    for sid in ladder:
        append_event(log, {"ev": "retry", "task": sid, "note": f"retry of {a.step}"})


def _record_conflict(a, log, e):
    """retry hit a rebase conflict: record the step BLOCKED (a dev report, so the next retry and the lead see it) with the conflicting files and the resolve command. -> the reason text."""
    evs = read_jsonl(log)
    rid = _next_retry_id(evs)
    files = ", ".join(e.files) or "none listed (timeout)"
    if e.rebasing:  # the abort failed: the job worktree is mid-rebase, so no commit list and no rebuild line
        lines = [f"rebase still in progress in {e.path} (abort failed); git -C {e.path} rebase --abort, then retry {a.step}"]
    else:
        lines = [
            (
                f"rebase onto {e.base} conflicts in {files}; resolve: git -C {e.path} rebase {e.base}, "
                f"fix the files, git add them, git rebase --continue; then retry {a.step}"
            )
        ]
        if e.commits:  # the job's own commits: the lead picks the ones to keep; nothing is dropped here
            lines.append(f"own commits not on {e.base} (oldest first):")
            lines += [f"  {c['sha']} {c['subject']}" + (" [doc-only]" if c["doc_only"] else "") for c in e.commits]
            shas = " ".join(c["sha"] for c in e.commits)  # the lead deletes a sha from the printed line to leave that commit out; the code drops none itself
            lines.append(f"rebuild: git -C {e.path} reset --hard {e.base}")  # first move the job branch onto base
            lines.append(f"rebuild: git -C {e.path} cherry-pick {shas}")  # then re-apply the job's own commits on it
            lines.append(f"then retry: orch.py retry {a.stage} --step {a.step}")
        elif e.commits_unknown:
            lines.append(f"own commits not on {e.base}: unknown (git timed out); run git -C {e.path} log {e.base}..HEAD")
        else:
            lines.append(f"own commits not on {e.base}: none")
    reason = "\n".join(lines)
    f = work_path(paths(a)[0], f"report-{rid}.md", create=True)
    write_text(f, f"VERDICT: BLOCKED\n{reason}\n")
    append_event(log, {"ev": "report", "id": rid, "task": a.step, "role": "dev", "verdict": BLOCKED, "reason": reason, "why": reason[:WHY_MAX], "file": f})
    return reason


def _moved_or_pick(a, picks):
    """retry: the --pick rebuild, or the refresh. A rebase that conflicts on a moved stage is rebuilt here in the same call: the job's own commits are cherry-picked onto the stage tip (the steps the BLOCKED note prints). A failed re-apply leaves the branch on its old tip and raises the rebase conflict, so the note is unchanged."""
    if picks:
        return worktree.pick_commits(a.dir, a.stage, a.step, picks)
    try:
        return worktree.refresh(a.dir, a.stage, a.step, discard=True)
    except worktree.RefreshConflict as e:
        if not e.commits:  # no own commit listed (none, or the list timed out): nothing to rebuild from
            raise
        try:
            return worktree.pick_commits(a.dir, a.stage, a.step, [c["sha"] for c in e.commits])
        except RuntimeError as pe:
            print(f"orch: retry {a.step}: rebuild on {e.base} failed, branch kept on its old tip: {pe}", file=sys.stderr, flush=True)
            raise e from pe


def _refresh_job(a, log):
    """retry: rebase the job branch onto the stage branch; drop uncommitted leftovers of the dead dev (logged, commits kept). A conflict is rebuilt from the stage tip with the job's own commits; if that conflicts too, the step is recorded BLOCKED and the retry stops with the resolve command."""
    print(REFRESH_PROGRESS.format(step=a.step), file=sys.stderr, flush=True)
    picks = getattr(a, "pick", [])
    try:
        res = _moved_or_pick(a, picks)
    except worktree.RefreshConflict as e:
        reason = _record_conflict(a, log, e)
        sys.exit(f"orch: retry {a.step} BLOCKED: {reason}")
    except RuntimeError as e:
        sys.exit(f"orch: retry {a.step} BLOCKED: {e}")
    if "picked" in res:  # a --pick rebuild, or the rebuild a moved stage needed (its rebase conflicted)
        append_event(log, {"ev": "retry_refresh", "task": a.step, **res})
        jprint({"picked": a.step, **res})
        return
    if res["rebased"] or res["discarded"]:
        append_event(log, {"ev": "retry_refresh", "task": a.step, **res})
        jprint({"refreshed": a.step, **res})


def _write_addendum(a):
    """retry --addendum: append one dated block to the step's task file (same path briefs.prompt_for names). A step without one (script steps) is refused."""
    path = os.path.join(os.path.abspath(a.dir), WORK_DIR, a.stage, f"{a.step}.md")
    if not os.path.isfile(path):
        sys.exit(f"orch: retry --addendum refused: {a.step} has no task file {path} (script steps take --note only)")
    when = datetime.datetime.now(datetime.UTC).strftime(ADDENDUM_TIME_FORMAT)
    with open(path, "a", encoding="utf-8") as f:
        f.write(f"\n{ADDENDUM_HEADING.format(when=when)}\n\n{a.addendum.strip()}\n")


def _skip_guard(a):
    """skip: a skipped task never reaches the work branch: refuse while its job holds work the work branch lacks."""
    import wt  # lazy: wt imports this package

    why = wt.skip_blocker(a.dir, a.stage, a.step)
    if why:
        sys.exit(
            f"orch: skip {a.step} refused: its job branch has work the stage branch lacks ({why}). "
            f"Run `{tool_cmd('wt.py')} merge --stage {a.stage} --task {a.step} --dir {a.dir}` first to keep it, or `{tool_cmd('wt.py')} remove --force --stage {a.stage} --task {a.step} --dir {a.dir}` to discard it, then skip again."
        )


def _timed_out_unverified(log, step) -> bool:
    """skip: True when the step's newest report file says REASON (its acceptance run hit the time limit)."""
    f = last_report_file(read_jsonl(log), step)
    return bool(f) and REASON in read_text(f)


def _skip_timeout_guard(a, log) -> bool:
    """skip: a timed-out step is skipped only with a note saying who verified it and how. -> True when the step timed out."""
    timed_out = _timed_out_unverified(log, a.step)
    if timed_out and not a.note:
        sys.exit(f'orch: skip {a.step} refused: it timed out, not verified; pass --note "who verified it, how"')
    return timed_out


def _plan_gap_report(a, log) -> str:
    """-> the file of the step's newest dev report when that report holds a PLAN GAP line, else ''."""
    evs = read_jsonl(log) if os.path.isfile(log) else []
    report = last_report_file([e for e in evs if e.get("role") == "dev"], a.step)
    return report if report and PLAN_GAP_RE.search(read_text(report)) else ""


def _lint_retry_note(a, log) -> None:
    """retry --note: refuse a note that names no path[:line]; print a warning for a path outside the task's scope, or a retry that repeats a PLAN GAP the task file did not close. Runs before any write."""
    path = os.path.join(a.dir, WORK_DIR, a.stage, f"{a.step}.md")
    has_task = os.path.isfile(path)
    msgs = retry_note.lint(a.note, read_text(path) if has_task else "", path if has_task else "", _plan_gap_report(a, log))
    if retry_note.refused(a.note):
        sys.exit(msgs[0])
    for m in msgs:
        print(m, file=sys.stderr)


def _apply_addendum(a):
    """retry --addendum: write the block to the task file, then fold the addendum into the note the dev reads first."""
    _write_addendum(a)
    a.note = "\n".join(x for x in (a.note, a.addendum) if x)


def _unmerged_prereqs(a, evs):
    """retry: the other tasks the step's task file or note names (`task-N`) that are DONE (a dev DONE report) with a job branch the stage branch does not hold yet. A retry starts from the stage branch, so it would lack them. Advisory: any error gives []. -> [task ids]."""
    text = _step_text(a)
    if text is None:
        return []
    named = sorted({f"task-{n}" for n in re.findall(r"\btask-(\d+)\b", text)} - {a.step}, key=lambda t: int(t[5:]))
    done = {e.get("task") for e in evs if e["ev"] == EV_REPORT and e.get("role") == "dev" and e.get("verdict") == DONE}
    try:
        return [t for t in named if t in done and worktree.live_job(a.dir, a.stage, t) and not worktree.is_merged(a.dir, a.stage, t)]
    except (RuntimeError, OSError):
        return []


def _step_text(a):
    """-> the task file of the step plus its note, or None when the task file is missing or unreadable."""
    path = os.path.join(a.dir, WORK_DIR, a.stage, f"{a.step}.md")
    if not os.path.isfile(path):
        return None
    try:
        return read_text(path) + "\n" + (getattr(a, "note", "") or "")
    except (OSError, ValueError):
        return None


def _prereq_warning(a, ids):
    """The text of the retry warning for done-but-unmerged prerequisite tasks IDS."""
    return (
        f"{a.step} names {', '.join(ids)}, whose finished work is not merged into the stage branch yet: the retry would start from a base without it. "
        f"The driver merges a done task of an earlier wave before the next wave starts; merge now with `{tool_cmd('wt.py')} merge --stage {a.stage} --task <task> --dir {a.dir}` "
        f"or add the prerequisite to the task's `Depends:` line so it is held until merged."
    )


def _checks_for_verify(a):
    """retry --verify: the checks run only on a job that holds commits; no commits -> nothing to verify."""
    return _checks_green(a) if _job_has_commits(a) else None


def _verify_or_green(a, log):
    """retry: --verify checks the existing job commit and returns True (no dev, no reset, no refresh). Otherwise True when a BLOCKED task is green already."""
    if getattr(a, "verify", False):
        verify_retry.verify_step(a, log, _checks_for_verify)
        return True
    return not getattr(a, "from_step", "") and _blocked_dev_is_green(a, log)


def _target_stage(a) -> tuple[str, str]:
    """-> (stage, stage root) of a retry/skip: NAME or the --stage option; a feature with phases maps to its first open phase."""
    name = a.stage or getattr(a, "name", "")  # NAME (the feature, or a phase path) or the old --stage form
    if not name:
        sys.exit(f"orch: {a.cmd} needs NAME (the feature, e.g. `orch.py {a.cmd} F --step task-1`) or --stage <stage>")
    root = stage_root(a.dir, name)
    if root is None:  # a typo or a wrong cwd must not create a fresh .work/<stage>/orch.jsonl somewhere
        sys.exit(f"orch: {a.cmd} refused: no .work/{name} in {os.path.abspath(a.dir)} or any parent folder (cwd {os.getcwd()}); pass --dir <stage root>")
    try:
        return resolve_open_phase(root, name), root  # a feature with phases: its first open phase
    except ValueError as e:
        sys.exit(f"orch: {a.cmd} refused: {e}")


def _retry_prepare(a, log) -> tuple[bool, list]:
    """retry checks before any write -> (done: step was verified or green, no event needed; unmerged prereq warnings)."""
    if getattr(a, "note", ""):  # a refused note changes nothing: lint before any write
        _lint_retry_note(a, log)
    if getattr(a, "addendum", ""):  # before any other write: a refused script step changes nothing
        _apply_addendum(a)
    if _verify_or_green(a, log):
        return True, []
    warn = _unmerged_prereqs(a, read_jsonl(log))  # before the retry writes anything
    _refresh_job(a, log)
    return False, warn


def cmd_reset(a) -> None:
    """retry: forget a step's history so it runs again. skip: count the step as satisfied (the owner decided)."""
    a.stage, a.dir = _target_stage(a)
    _w, log = paths(a)
    timed_out = False
    warn: list = []
    if a.cmd == "skip":
        _skip_guard(a)
        timed_out = _skip_timeout_guard(a, log)  # before any write: a refused skip changes nothing
    else:
        done, warn = _retry_prepare(a, log)
        if done:
            return
    ev = {
        "ev": a.cmd,
        "task": a.step,
        "note": a.note,
        **({"from": "review", "role": "reviewer"} if getattr(a, "from_step", "") == "review" else {}),
        **({"timed_out": True} if timed_out else {}),
    }
    if a.cmd == "retry":
        _reset_fix_chain(log, a)
    append_event(log, ev)
    last = (read_jsonl(log) or [{}])[-1]
    if (last.get("ev"), last.get("task")) != (a.cmd, a.step):  # a silent miss made the driver report the old BLOCKED again
        sys.exit(f"orch: {a.cmd} for {a.step} was not written to {log}")
    jprint(
        {
            "recorded": a.cmd,
            "step": a.step,
            "log": log,
            "next": "the driver has exited: stop the old Monitor (TaskStop), then relaunch the driver; old BLOCKED lines are stale",
            **({"warn": _prereq_warning(a, warn)} if warn else {}),
        }
    )


def cmd_sync_stage(a) -> None:
    """sync-stage: merge the release branch into the stage's work branch in the stage checkout. Refused while a driver runs; a conflict is aborted and its files listed: the branch tip stays as it was."""
    a.stage, a.dir = _target_stage(a)
    if rival := driver_probe.other_driver(a.dir, None):  # any live driver: it may switch branches in this checkout
        sys.exit(f"orch: sync-stage refused: driver of {rival} running")
    cfg = project(a.dir)
    repo = repo_dir(a.dir, cfg)
    stage_br = work_branch(cfg, a.stage)
    main_br = cfg["branch_release"]
    prev = (gitx.try_out(repo, "symbolic-ref", "--short", "-q", "HEAD") or "").strip()
    home = prev or gitx.out(repo, "rev-parse", "HEAD")  # restored after the merge: branch name, or the commit when detached
    if gitx.try_out(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD") is not None:  # a merge this command did not start: never abort it
        sys.exit(f"orch: sync-stage refused: merge already in progress in {stage_br}, nothing changed")
    try:
        gitx.out(repo, "checkout", stage_br)
    except RuntimeError as e:
        sys.exit(f"orch: sync-stage refused: {e}")
    try:
        before = gitx.out(repo, "rev-parse", "HEAD")
        r = gitx.run(repo, "merge", "--no-edit", main_br)
        if r.returncode:
            if gitx.try_out(repo, "rev-parse", "-q", "--verify", "MERGE_HEAD") is None:  # no merge started: git refused it
                sys.exit(f"orch: sync-stage: merge of {main_br} into {stage_br} refused by git, nothing changed: {(r.stderr or r.stdout).strip()}")
            files = (gitx.try_out(repo, "diff", "--name-only", "--diff-filter=U") or "").split()
            gitx.run(repo, "merge", "--abort")
            sys.exit(f"orch: sync-stage: merge of {main_br} into {stage_br} conflicts, aborted, nothing changed; files: {', '.join(files) or 'none listed'}")
        after = gitx.out(repo, "rev-parse", "HEAD")
    finally:
        gitx.run(repo, "checkout", home)
    jprint({"synced": stage_br, "from": main_br, "before": before, "after": after})


def main(argv=None) -> None:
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
                help="with --text: overwrite the existing report of --id and record its new verdict; use it to relay a researcher reply that replaces a report already written (e.g. BLOCKED). Without it --text only fills a missing or blank report",
            )
        if name in ("retry", "skip"):
            p.add_argument("--step", required=True)
            p.add_argument(
                "--note",
                default="",
                help="for retry: name the file, the line and the replacement text; an intent-only note is ignored by the dev",
            )
            if name == "retry":
                p.add_argument("--from", dest="from_step", default="", choices=["", "review"])
                p.add_argument("--addendum", default="")
                p.add_argument(
                    "--pick",
                    nargs="+",
                    default=[],
                    metavar="SHA",
                    help="rebuild the job branch from the stage tip and cherry-pick these own commits of the job, in the given order; the other commits are dropped",
                )
                p.add_argument(
                    "--verify", action="store_true", help="run the task's Test lines and Done gates on the job commit; record DONE if green, start no dev"
                )
    a = ap.parse_args(argv)
    lead_context.check()
    a.fn(a)
