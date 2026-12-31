"""The parallel phase steps and the web-tester flow: the step dicts, the ops script step, run_phase, last_verdict, and the `Type: webtest`
task steps. Moved out of steps.py; steps.py re-exports the names. This module never imports pipeline.steps."""

import fnmatch
import os

from . import gitx, webtest_report
from .briefs import ENV_DRY_NO_CCN, testrun_on
from .briefs_webtest import webtest_prompt
from .configuration import (
    CAUSE_TEST_RUN,
    DONE,
    EV_DISPATCH,
    EV_REPORT,
    EV_SKIP,
    PASS,
    SKIPPED,
    WEB_CHECK_SKIP_KEY,
    WEB_TESTER,
    project,
    tool_cmd,
)
from .configuration.event_causes import EVENT_ASKED_KEY
from .event_cause import script_ids
from .run import Run
from .steps_dispatch import dispatch_task, task_type
from .steps_history import hint, history
from .steps_review import run_test_script
from .util import read_text


def is_webtest(a, task) -> bool:
    """True when the task file says `Type: webtest`: a browser check. The web-tester agent runs it (a dev cannot drive a browser); there is no job worktree, no review and no merge."""
    return task_type(a, task) == "webtest"


def _branch_head(a) -> str:
    """-> the HEAD sha of the stage checkout (the commit head_note puts in the web-tester brief), "" when git cannot read it."""
    return gitx.try_text(os.path.abspath(getattr(a, "dir", ".")), "rev-parse", "HEAD").strip()


def _only_docs_since(a, sha: str | None, head: str) -> bool:
    """True when the report commit SHA and the branch HEAD differ in files that all match the project's `web_check_skip_paths` globs (docs only by default). False when SHA is no commit id, git cannot compare, no file differs, or the setting is []."""
    if not sha or not webtest_report.SHA_RE.fullmatch(sha):
        return False
    out = gitx.try_text(os.path.abspath(getattr(a, "dir", ".")), "diff", "--name-only", "--no-renames", "-z", sha, head)
    names = [n for n in out.split("\0") if n]
    skip = project(getattr(a, "dir", "."))[WEB_CHECK_SKIP_KEY]
    return bool(names) and all(any(fnmatch.fnmatch(n, g) for g in skip) for n in names)


def _stale_web_report(a, rep) -> str | None:
    """-> the reason the web-tester report REP is stale (no HEAD line, or a HEAD that differs from the branch HEAD in more than docs files), or None when the report still holds. The dry walk has no HEAD line and no git checkout: None there."""
    if os.environ.get(ENV_DRY_NO_CCN):
        return None  # the dry-run stub report carries no HEAD line; the scratch dir is no git repo
    text, head = read_text(rep["file"]), _branch_head(a)
    why = webtest_report.stale(text, head)
    return None if why and _only_docs_since(a, webtest_report.head_line(text), head) else why


def _webtest_pending(a, task, last):
    """The last event is a dispatch with no report: wait while it runs, else the lead (it was never reported)."""
    if last["id"] in Run.of(a).in_flight:  # still running: its report is not late yet
        return {"action": "wait", "message": f"{last['id']} ({last['agent']} on {task['id']}) still running"}
    return {"action": "ask_main", "message": f"{last['id']} ({last['agent']} on {task['id']}) was dispatched but never reported" + hint(a, task["id"])}


def _webtest_report_step(a, task, mine, rid, last):
    """The web-tester report: not PASS or stale -> the lead; PASS -> the task's Test lines by script (once), else done."""
    if last["verdict"] != PASS:
        return {
            "action": "ask_main",
            "message": f"{task['id']}: web-tester verdict {last['verdict']} ({last.get('reason', '')}); report {last['file']}" + hint(a, task["id"]),
        }
    why = _stale_web_report(a, last)
    if why:
        return {"action": "ask_main", "message": f"{why}; report {last['file']}" + hint(a, task["id"])}
    if testrun_on(a) and not script_ids(mine, CAUSE_TEST_RUN):
        return run_test_script(a, task, rid, "test run (the task's Test lines check the web-tester's report on the stage branch checkout)")
    return None


def next_webtest(a, task, mine, rid) -> dict | None:
    """The steps of a `Type: webtest` task: web-tester (PASS) -> the task's Test lines by script (they validate its report) -> done. Anything else goes to the lead once; a stale report goes to the lead too."""
    if any(e["ev"] == EV_SKIP for e in mine):
        return None
    last = mine[-1] if mine else None
    if last is None:
        d = dispatch_task(a, task, rid, WEB_TESTER)
        d["prompt"] = webtest_prompt(a, task, rid)
        d["why"] = "browser task (Type: webtest): the web-tester runs it, the task's Test lines check its report"
        return d
    if last["ev"] == EV_DISPATCH:
        return _webtest_pending(a, task, last)
    if last.get("role") == WEB_TESTER:
        return _webtest_report_step(a, task, mine, rid, last)
    if last["verdict"] in (DONE, SKIPPED):
        return None
    return {
        "action": "ask_main",
        "message": f"{task['id']}: the Test lines failed on the web-tester's report; output {last['file']}" + hint(a, task["id"]),
    }


def step(sid, agent, model, prompt, ok, effort=None, why="") -> dict:
    return {"id": sid, "agent": agent, "model": model, "prompt": prompt, "ok": ok, "effort": effort, "why": why}


ALWAYS_SCRIPT = ("cleanup",)  # needs no ENV.md and no model: the ops session failed twice on a missing .work/<feature>/ENV.md


def ops_as_script(a, cfg, st, sub) -> dict:
    """The ops step ST as a no-model script step when pipeline.json `ops_scripts` lists its id or the step is in ALWAYS_SCRIPT (ops_steps.py SUB); otherwise ST unchanged (the old ops session)."""
    if st["id"] not in ALWAYS_SCRIPT and st["id"] not in (cfg.get("ops_scripts") or []):
        return st
    cmd = f"{tool_cmd('ops_steps.py')} {sub} --dir {os.path.abspath(a.dir)} --stage {a.stage}"
    return step(st["id"], "script", None, cmd, st["ok"], None, st["why"] + " (by script)")


def _phase_dispatch(st, rid) -> dict:
    return {
        "id": rid,
        "agent": st["agent"],
        "model": st["model"],
        "task": st["id"],
        "role": st["agent"],
        "effort": st["effort"],
        "why": st["why"],
        "prompt": st["prompt"].replace("{rid}", rid),
        **({EVENT_ASKED_KEY: st[EVENT_ASKED_KEY]} if EVENT_ASKED_KEY in st else {}),  # logged on the dispatch event (the findings to answer)
        **({"head": st["head"]} if st.get("head") else {}),  # logged on the dispatch event (the stage head a final-test ran on)
    }


def _phase_failed_ask(a, st, rep) -> str:
    return (
        f"{st['id']}: {st['agent']} verdict {rep['verdict']} ({rep.get('reason', '')}); report {rep['file']}"
        + (f"; tools missing, see .work/{a.stage}/audits/tools-check.md; lead: retry or skip --step tools-check" if st["id"] == "tools-check" else "")
        + hint(a, st["id"])
    )


def _phase_passed(a, st, rep) -> tuple | None:
    """A passing report REP of a parallel step: None when it stands, else the ask. The web-check gate: a report not for the branch HEAD is no pass."""
    why = _stale_web_report(a, rep) if st["agent"] == WEB_TESTER else None
    return None if why is None else ("ask", f"{why}; report {rep['file']}" + hint(a, st["id"]))


def _phase_step(a, evs, st) -> tuple[str, str] | None:
    """One parallel step: ("ask", message), ("dispatch", "") when it still needs a dispatch, ("wait", "") when its dispatch runs, None when satisfied."""
    mine = history(evs, st["id"])
    if st.get("pause"):  # lead action: satisfied only by `orch.py skip --step <id>`
        return None if any(e["ev"] == EV_SKIP for e in mine) else ("ask", st["prompt"])
    reps = [e for e in mine if e["ev"] == EV_REPORT]
    if any(e["ev"] == EV_SKIP for e in mine):
        return None
    if reps and reps[-1]["verdict"] in st["ok"]:
        return _phase_passed(a, st, reps[-1])
    return _unfinished_step(a, st, mine, reps)


def _unfinished_step(a, st, mine, reps) -> tuple[str, str] | None:
    """A parallel step with no passing report yet: ("dispatch", "") when never dispatched, ("wait", "") while its dispatch runs, else an ask."""
    if not mine:
        return ("dispatch", "")
    if mine[-1]["ev"] != EV_DISPATCH:
        return ("ask", _phase_failed_ask(a, st, reps[-1]))
    if mine[-1]["id"] in Run.of(a).in_flight:  # still running: its report is not late yet
        return ("wait", "")
    return ("ask", f"{st['id']} ({st['agent']}) was dispatched but never reported" + hint(a, st["id"]))


def run_phase(a, evs, steps, n) -> dict | None:
    """Parallel steps. -> dispatch dict (steps not yet satisfied and not failed), ask_main dict, or None when every step is satisfied."""
    ds: list = []
    asks: list = []
    waiting = False
    for st in steps:
        r = _phase_step(a, evs, st)
        if r is None:
            continue
        if r[0] == "ask":
            asks.append(r[1])
        elif r[0] == "wait":
            waiting = True
        else:
            ds.append(_phase_dispatch(st, f"a{n + 1 + len(ds)}"))
    if ds:
        return {"action": "dispatch", "dispatches": ds}
    if waiting:  # a step runs: the lead waits; asks come when nothing runs
        return {"action": "wait", "message": "parallel steps still running"}
    if asks:
        return {"action": "ask_main", "message": "\n".join(asks)}
    return None


def run_step(a, evs, st, rid) -> dict | None:
    """One step under the caller's dispatch id RID, in the shape next_step returns. -> dispatch, wait or ask_main dict, or None when satisfied."""
    r = _phase_step(a, evs, st)
    if r is None:
        return None
    if r[0] == "ask":
        return {"action": "ask_main", "message": r[1]}
    if r[0] == "wait":
        return {"action": "wait", "message": f"{st['id']} ({st['agent']}) still running"}
    return {"action": "dispatch", **_phase_dispatch(st, rid)}


def last_verdict(evs, sid) -> str | None:
    reps = [e for e in history(evs, sid) if e["ev"] == EV_REPORT]
    return reps[-1]["verdict"] if reps else None
