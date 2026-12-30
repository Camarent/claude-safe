"""The merge steps of a wave: the script merge (merge_wave.py), its index refresh, the partial merge of a stuck wave and the late-batch helpers. graph.py decides when each one runs."""

import os
import re
import shlex
import subprocess
import sys

from . import gitx, graph_merge_fix
from .audit_phases import last_report
from .configuration import (
    BATCH_KEY_PREFIX,
    DONE,
    EV_DISPATCH,
    EV_REPORT,
    EV_SKIP,
    FAIL,
    INDEX_TIMEOUT_S,
    MERGE_RED_MARK,
    MERGE_REPEAT_SUFFIX,
    MODEL_HAIKU,
    MODEL_SONNET,
    WAVE_KEY_PREFIX,
    project,
    tool_cmd,
)
from .driver_reexec import request_reexec
from .event_links import batch_covered
from .phases import merge_prompt
from .steps_history import history
from .steps_phase import last_verdict, run_phase, step
from .util import append_event, paths, read_text, run_py, swallowed
from .worktrees import job_info


def run_index(a) -> int:
    """Script step, no agent: refresh the code index; a failure only warns (stderr)."""
    try:
        return run_py("search/local.py", "index", "--root", a.dir, cwd=a.dir, timeout=INDEX_TIMEOUT_S).returncode
    except Exception as ex:  # noqa: BLE001  # KEEP: an index refresh failure only warns; the step returns 1 and is logged, never a pass
        print(f"warning: index refresh failed: {ex}", file=sys.stderr)
        swallowed("graph.run_index", ex)
        return 1


def _has_job_branches(a):
    """True when the repo (or a git repo nested in it, e.g. a private project) holds a branch besides the work and release branches: only then a wave has anything to merge."""
    plain, roots = graph_merge_fix.repo_roots(a)
    for root in roots:
        try:
            out = gitx.run(root, "branch", "--format=%(refname:short)").stdout
        except (OSError, subprocess.SubprocessError):
            return True  # cannot tell: let the merger look
        if set(out.split()) - plain:
            return True
    return not roots  # no git repo found: cannot tell, the merger looks


def _wave_parts(a, evs, members):
    """-> one line per task of MEMBERS for a merger prompt: its dev report and its job branch with the repos it lives in."""
    parts = []
    for t in members:
        dr = [e for e in history(evs, t["id"]) if e["ev"] == EV_REPORT and e["role"] == "dev"]
        info = job_info(a, t["id"], create=False)
        where = (
            f", branch `{info['branch']}` in "
            + ", ".join(f"{r} ({p})" for r, p in info["repos"].items())
            + ("" if project(a.dir).get("worktrees") else f"; afterwards `{tool_cmd('wt.py')} remove --stage {a.stage} --task {t['id']} --dir {a.dir}`")
            if info
            else ""
        )
        parts.append(f"{t['id']} (dev report {dr[-1]['file'] if dr else 'missing'}{where})")
    return parts


def wave_key(wave) -> str:
    """The merge key of wave N: w<N>, the key of the wave's ladder ids (merge-w<N>, fix-gate-w<N>)."""
    return f"{WAVE_KEY_PREFIX}{wave}"


def merge_wave(a, evs, members, key, n):
    """Merger after a wave: -> a run_phase action, or None once the wave is merged (also when the tasks worked in place and no job branch exists)."""
    if not _has_job_branches(a):
        return None
    sid = f"merge-{key}"
    # skipped (for good): nothing to dispatch
    if step_satisfied(evs, sid):
        return None
    # every job branch already in the work branch (live git check) and no step history: record it durably, so a later pass
    # never depends on git again (a squash merge and branch cleanup make the same check answer "not merged")
    if not history(evs, sid) and graph_merge_fix.already_merged(a, members):
        append_event(
            paths(a)[1],
            {
                "ev": EV_SKIP,
                "task": sid,
                "note": "every job branch of the wave already ancestor of the work branch (live git check): merged, nothing to dispatch",
                "auto": True,
            },
        )
        return None
    parts = _wave_parts(a, evs, members)
    if project(a.dir).get("worktrees"):
        return _script_merge(a, evs, members, key, n, parts)
    return _in_place_merge(a, evs, members, key, n, parts)


def _in_place_merge(a, evs, members, key, n, parts):
    """In-place mode: the Haiku merger merges the wave; on FAIL one Sonnet merger fix and one more merge before the lead is asked."""
    r = run_phase(
        a, evs, [step(f"merge-{key}", "merger", MODEL_HAIKU, merge_prompt(a, f"wave {key}", parts), {DONE, FAIL})], n
    )  # BLOCKED is not satisfied: run_phase asks the lead, the next wave never starts on an unmerged dev
    if r:
        return r
    if last_verdict(evs, f"merge-{key}") != FAIL:
        return None
    # one Sonnet fix (conflict or red tests) and one more merge before the lead is asked
    rep = last_report(evs, f"merge-{key}")
    r = run_phase(
        a, evs, [step(f"merge-fix-{key}", "merger", MODEL_SONNET, graph_merge_fix.merge_fix_prompt(a, key, rep, parts), {DONE}, None, "merger said FAIL")], n
    )
    if r:
        return r
    graph_merge_fix.flag_resolved(a, key)
    done, r = graph_merge_fix.superset_step(
        a, evs, members, key, n
    )  # the stage holds the job already (git confirmed): the Haiku re-merge would find nothing to commit
    if done:
        return r
    return run_phase(a, evs, [step(f"merge-{key}-2", "merger", MODEL_HAIKU, merge_prompt(a, f"wave {key}", parts), {DONE})], n)


def merge_cmd(a, ids):
    """The merge script command for a comma-joined list of task ids."""
    return f"{tool_cmd('merge_wave.py')} --dir {shlex.quote(os.path.abspath(a.dir))} --stage {a.stage} --tasks {ids}"


def _script_merge(a, evs, members, key, n, parts):
    """Worktree mode: merge, test and remove by script (merge_wave.py); one Sonnet fix on FAIL, then the script again."""
    ids = ",".join(t["id"] for t in members)
    cmd = merge_cmd(a, ids)
    r = run_phase(a, evs, [step(f"merge-{key}", "script", None, cmd, {DONE, FAIL}, None, "merge by script")], n)  # BLOCKED -> ask the lead (see above)
    if r:
        return r
    if last_verdict(evs, f"merge-{key}") != FAIL:
        return None
    rep = last_report(evs, f"merge-{key}")
    w = graph_merge_fix.MergeWave(a, evs, members, key, n, parts, cmd)
    if MERGE_RED_MARK in read_text(rep):  # red gate, not a conflict: the merger cannot fix content or lint, a fix-gate dev can
        return graph_merge_fix.fix_gate(w, rep)
    return graph_merge_fix.merger_path(w, rep)


def refresh_index(a, key):
    """Wave landed on dev: refresh the index (script, failure only warns)."""
    rc = run_index(a)
    append_event(paths(a)[1], {"ev": "script", "task": f"index-{key}", "rc": rc})
    if rc:
        print(f"warning: index refresh after wave {key} exited {rc}", file=sys.stderr)
    request_reexec(a.dir)  # the wave merge may have changed the tools this driver runs: the slot loop restarts it once no step runs (state is on disk)


def partial_merge(a, evs, settled, key, n):
    """Dependency mode: merge the finished tasks of a wave that still has a stuck one, so their dependents can start. One script run per set size."""
    todo = [t for t in settled if job_info(a, t["id"], create=False)]
    if not todo or not project(a.dir).get("worktrees"):
        return None
    ids = ",".join(t["id"] for t in todo)
    cmd = f"{tool_cmd('merge_wave.py')} --dir {shlex.quote(os.path.abspath(a.dir))} --stage {a.stage} --tasks {ids}"
    tag = f"-p{len(todo)}"
    r = run_phase(a, evs, [step(f"merge-{key}{tag}", "script", None, cmd, {DONE, FAIL}, None, "merge the finished tasks of a wave with a stuck task")], n)
    tag_dispatches(r, f"merge-{key}{tag}", [t["id"] for t in todo])  # the close of a red ladder checks them (merge_wave._wave_blocker)
    if r or last_verdict(evs, f"merge-{key}{tag}") != FAIL:
        return r
    rep = last_report(
        evs, f"merge-{key}{tag}"
    )  # same route as a full wave: a conflict gets one Sonnet merger fix and a second script merge before the lead is asked
    if MERGE_RED_MARK in read_text(rep):
        return {
            "action": "ask_main",
            "message": f"merge-{key}{tag}: a gate is red after the partial merge: read {rep}, fix it on the stage branch, then `orch.py retry --step merge-{key}{tag}`.",
        }
    w = graph_merge_fix.MergeWave(a, evs, todo, key, n, _wave_parts(a, evs, todo), cmd)
    return graph_merge_fix.merger_path(w, rep, tag)


def step_satisfied(evs, sid):
    """True when step SID was skipped or its last report is DONE (the rule run_phase uses)."""
    mine = history(evs, sid)
    reps = [e for e in mine if e["ev"] == EV_REPORT]
    return any(e["ev"] == EV_SKIP for e in mine) or bool(reps and reps[-1]["verdict"] == DONE)


def _last_index(evs, pred):
    """-> the index of the last event for which PRED holds, -1 when none."""
    return next((i for i in range(len(evs) - 1, -1, -1) if pred(evs[i])), -1)


def dev_done_index(evs, task):
    """-> the index of the task's last dev DONE report, -1 when none."""
    return _last_index(evs, lambda e: e["ev"] == EV_REPORT and e.get("task") == task and e.get("role") == "dev" and e.get("verdict") == DONE)


def late_batches(evs, key):
    """-> [(event index, step suffix, task ids or None)] of the late-merge batches of a wave, oldest first: the dispatches of `merge-w<N>-late` and `merge-w<N>-late<k>`. The dispatch records the tasks it covers (`tasks`); the ladder steps behind a batch carry longer ids."""
    pat = re.compile(rf"merge-{re.escape(key)}(-late\d*)")
    out = []
    for i, e in enumerate(evs):
        m = pat.fullmatch(str(e.get("task", ""))) if e["ev"] == EV_DISPATCH else None
        if m:
            out.append((i, m[1], e.get("tasks")))
    return out


def ladder_done(evs, key, tag=""):
    """True when a merge ladder ended: its first step, or any re-merge after a merger fix (-<k>) or a fix-gate dev (-g<k>), is DONE (or skipped). TAG "" is the wave merge, `-late<k>` a late batch; partial merges (-p<k>) never count."""
    pat = re.compile(rf"merge-{re.escape(key)}{re.escape(tag)}{MERGE_REPEAT_SUFFIX}")
    return any(step_satisfied(evs, sid) for sid in {e["task"] for e in evs if e.get("task") and pat.fullmatch(str(e["task"]))})


def _tried(evs, batches, task):
    """True when one of the late BATCHES covers TASK's last dev DONE report (batch_covered: the batch's answers list holds the report id, else the batch stands after it). A dispatch without a `tasks` list covers every task. A task with no dev DONE report counts a covering batch as tried."""
    done = dev_done_index(evs, task)
    covering = [i for i, _tag, tasks in batches if tasks is None or task in tasks]
    if done < 0:
        return bool(covering)
    return any(batch_covered(evs, i, done) for i in covering)


def pr_push_id(key) -> str:
    """The step id of the PR push after the merge of KEY: pr-push-<key>."""
    return f"pr-push-{key}"


def next_batch_key(evs) -> str:
    """-> the key of the next late batch: b<k>, k = 1 + the highest batch number of a merge id in the log (merge-b<n>, any tail). Old w<N> ids do not count."""
    nums = [int(m[1]) for m in (re.match(rf"merge-{BATCH_KEY_PREFIX}(\d+)", str(e.get("task", ""))) for e in evs) if m]
    return f"{BATCH_KEY_PREFIX}{max(nums, default=0) + 1}"


def late_batch(evs, key, lost):
    """-> (step suffix, task ids) of the late merge to run for the done-but-unmerged tasks LOST of a wave, or (None, []) when every one of them was tried already (the lead's ask is next). A batch whose ladder is still running continues under its own ids; otherwise the tasks no batch has tried since their last DONE form a new batch: `-late` the first time, `-late<k>` later, so a task finished or retried after an earlier batch gets a merge step of its own."""
    batches = late_batches(evs, key)
    if batches and not ladder_done(evs, key, batches[-1][1]):
        mine = [t for t in lost if _tried(evs, batches[-1:], t)]
        if mine:
            return batches[-1][1], mine
    pending = [t for t in lost if not _tried(evs, batches, t)]
    k = len(batches) + 1
    return (("-late" if k == 1 else f"-late{k}"), pending) if pending else (None, [])


def tag_dispatches(r, sid, lost) -> None:
    """Log on the dispatch of step `sid` which tasks the late merge batch covers."""
    for d in (r or {}).get("dispatches", []):
        if d["task"] == sid:
            d["tasks"] = list(lost)  # logged with the dispatch: which tasks this batch covers


def late_failed(a, evs, members, key, n, cmd, sid, tag):
    """The late merge step `sid` failed: a red gate goes to a fix-gate dev, a conflict to the merger path."""
    rep = last_report(evs, sid)
    w = graph_merge_fix.MergeWave(a, evs, members, key, n, _wave_parts(a, evs, members), cmd)
    if MERGE_RED_MARK in read_text(rep):  # red gate, not a conflict: a fix-gate dev
        return graph_merge_fix.fix_gate(w, rep, tag=tag)
    return graph_merge_fix.merger_path(w, rep, tag)
