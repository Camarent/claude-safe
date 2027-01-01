#!/usr/bin/env python3
"""merge_wave: merge a wave's job branches into the work branch by script, no model.

    python3 -I /root/.claude/tools/merge_wave.py --dir WORKSPACE --stage S --tasks task-1,task-2

Per task: `wt.merge` (squash, one commit per repo, nested repos too). Then the project's `gates` on the main checkout.
Only when all are green are the tasks' worktrees and branches removed. Safe to re-run: merged tasks are skipped.
First output line: `VERDICT: DONE` (merged, green, removed), `VERDICT: FAIL` (a conflict, or red tests: the lead hands it to a dev) or
`VERDICT: BLOCKED` (the merge cannot start: dirty or wrong-branch main checkout, uncommitted job work).

    python3 -I /root/.claude/tools/merge_wave.py --dir WORKSPACE --stage S --close-batch KEY [--subject SUBJ --files a,b]

`--close-batch KEY` (KEY `b<k>`, mutually exclusive with `--tasks`) closes a red batch merge after a fixer's repair: it commits only the
`--files` paths with SUBJ (a nested repo's path in that repo), runs the merge gates, then records the step `merge-b<k>` DONE in the stage log.
Its members are the tasks the batch dispatch covers. Same VERDICT line; BLOCKED when a member is not merged, no `merge-b<k>` ladder report
exists, or the main checkout is off the work branch."""

import argparse
import json
import os
import re
import sys
import time
from dataclasses import dataclass, replace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I drops the script dir
import testrun
from audit import final_check
from pipeline import ci_drift, gate_record, gate_slots, merge_commit, merged_tests, task_tree, worktree_base, worktree_marks, worktree_merge, worktree_refresh
from pipeline.configuration import (
    BATCH_KEY_PREFIX,
    BLOCKED,
    CLOSE_ID_PREFIX,
    CLOSE_WHY_REPAIR,
    DONE,
    ENV_GATE_KIND,
    ENV_QRUN_NO_RECORD,
    EV_DISPATCH,
    EV_REPORT,
    FAIL,
    GATE_KIND_MERGE,
    GATE_NOT_START_MARK,
    GATE_REUSE_KEY,
    MERGE_CONFLICT_MARK,
    MERGE_KEY_STEP_PREFIX,
    MERGE_RED_MARK,
    MERGE_REPEAT_SUFFIX,
    MERGE_SLOT_WAIT_MAX_S,
    METRICS_LOG,
    ORCH_LOG,
    PROJECT_DEFAULTS,
    SCRIPT,
    TEST_ENV_KEY,
    WORK_DIR,
    project,
    repo_dir,
    test_env,
)
from pipeline.graph_merge_steps import ladder_done
from pipeline.util import add_common_args, append_event, read_jsonl, write_text

CLOCK = time.monotonic  # seconds; the merge report times its steps with it (a test patches it)


def _drop_merged(a_dir, stage, tasks):
    """After a red gate: remove the worktree and branch of every task whose content is already in the stage branch. -> report lines. A refused removal is only noted."""
    out = []
    for t in tasks:
        if not worktree_marks.is_merged(a_dir, stage, t):
            continue
        try:
            worktree_merge.remove(a_dir, stage, t)
            out.append(f"{t}: removed (its content is in the stage branch)")
        except RuntimeError as e:
            out.append(f"{t}: not removed: {e}")
    return out


def _passed_gates(repo, cmds, env=None):
    """CMDS whose green run (a qrun record) is on the merged tree of REPO -> {cmd: record}, keyed as gate_record.passed_gates. The base (stage-branch HEAD) is not compared: a squash merge makes a new HEAD, the tree is what was tested. No tree (not a repo): no skip."""
    return gate_record.passed_gates(repo, cmds, env)


def _log_skipped(a_dir, stage, tasks, skipped, gates):
    """A skipped gate command still gets its gate_cmd metrics record (rc 0, seconds 0)."""
    final_check.log_gate_cmds(
        os.path.join(a_dir, WORK_DIR, stage, METRICS_LOG), GATE_KIND_MERGE, [(c, 0, 0, "") for c in skipped], gates, ",".join(tasks), skipped=True
    )


@dataclass(frozen=True, slots=True)
class _GateRun:
    """One merge gate run: the wave's folder, stage and tasks, the project config, the repo the gates test and the runner (None: the default)."""

    a_dir: str
    stage: str
    tasks: list
    cfg: dict
    repo: str
    runner: object


def _gate_results(run, cmds, gates, lines):
    """Run the merge gate commands CMDS (`gates`, `gates_merge`) in `run.repo`. -> the results; LINES gets the notes."""
    kw = {"runner": run.runner} if run.runner else {}
    env = {**os.environ, **test_env(run.cfg, run.a_dir), ENV_GATE_KIND: GATE_KIND_MERGE}  # qrun records the run as a merge gate run (gate_timing: merge limit)
    slots = testrun.slots_of("", run.cfg)  # the merge has no brief, so it is not heavy
    started = CLOCK()
    with gate_slots.held(
        slots.normal, heavy_n=slots.heavy, budget=gate_slots.WaitBudget(MERGE_SLOT_WAIT_MAX_S)
    ):  # the merge gate takes a slot like a task test run; released on red or on an exception
        lines.append(f"gate slot wait: {CLOCK() - started:.1f}s")
        results, flaky = final_check.run_gates(
            run.cfg, cmds, run.repo, env, groups=final_check.gate_groups(run.cfg, merge=True), **kw
        )  # no nested acquire: run_gates runs no slot taker
        task_red = _task_red(run, results, env)  # a red command runs again in each task tree: the record says whether it was red there too
    for c, _rc, secs, _text in results:
        lines.append(f"gate {gates.get(c, c)}: {secs:.1f}s")
    final_check.log_gate_cmds(
        os.path.join(run.a_dir, WORK_DIR, run.stage, METRICS_LOG),
        GATE_KIND_MERGE,
        results,
        gates,
        ",".join(run.tasks),
        marks=final_check.marks_of(flaky, task_red),
    )
    lines += final_check.flaky_lines(flaky, gates)
    return results


def _task_red(run, results, env) -> dict[str, bool]:
    """-> {cmd: True when the task trees are red on it and show every line of the merge run's failure} for the red commands of RESULTS, run in
    the job worktrees of the merged tasks (task_tree.red_on_tasks); the lines of all red trees count together, so two tasks with a fault each
    match. A task tree red for another reason gives False, and so does a failure with no
    failure text (a silent gate: its signature is empty, nothing shows it is the same failure). The rerun writes no gate-run
    record (ENV_QRUN_NO_RECORD): a green record of the task tree would let the next merge skip the gate."""
    red = [c for c, rc, _secs, _text in results if rc and rc not in final_check.WARN_BAD_RC]  # a timeout or cannot-run says nothing of the code
    merge_sig = {c: task_tree.failure_signature(text) for c, _rc, _secs, text in results if c in red}
    runner = run.runner or final_check.run_group
    tree_env = {**env, ENV_QRUN_NO_RECORD: "1"}
    checked = task_tree.red_on_tasks(
        run.a_dir,
        run.stage,
        run.tasks,
        red,
        lambda root, cmds: final_check.run_all(cmds, root, tree_env, runner=runner),
        final_check.WARN_BAD_RC,
    )
    same = {}
    for c, (tree_red, text) in checked.items():
        sig = task_tree.failure_signature(text)
        same[c] = tree_red and bool(merge_sig[c]) and set(merge_sig[c].splitlines()) <= set(sig.splitlines())
    return same


def _record_merged(a_dir, stage, task) -> None:
    """Add TASK to the stage's merged-task record. An entry means "merged once in this stage": it stays after the job worktree is removed and is never
    pruned."""
    recorded = worktree_marks.recorded_merged(a_dir, stage)
    if task not in recorded:
        write_text(worktree_marks.merged_log(a_dir, stage), json.dumps([*recorded, task]) + "\n")


def _merge_all(a_dir, stage, tasks, repo, lines):
    """Merge each task into the stage branch, notes into LINES. -> (verdict, text) when a merge stops the run, else None."""
    for t in tasks:
        try:
            recorded = worktree_marks.recorded_merged(a_dir, stage)
        except RuntimeError as e:  # before the merge: the task could not be recorded after it
            return BLOCKED, f"{t}: {e}\n" + "\n".join(lines)
        try:
            res = merged_tests.merge(a_dir, stage, t, repo, recorded)
        except worktree_merge.ConflictError as e:
            return FAIL, f"{t}: {MERGE_CONFLICT_MARK}, main checkout reset to its last commit. {e}\n" + "\n".join(lines)
        except worktree_marks.BlockedError as e:
            return BLOCKED, f"{t}: {e}\n" + "\n".join(lines)
        _record_merged(a_dir, stage, t)
        lines.append(f"{t}: {res}")
    return None


def _gate_step(a_dir, stage, tasks, cfg, repo, cmds, runner, lines):
    """Run the merge gate CMDS not already green on the merged tree. -> (verdict, text) on a red gate, else None."""
    gates = final_check.gate_names(cfg, merge=True)
    passed = (
        _passed_gates(repo, cmds, cfg.get(TEST_ENV_KEY) or {}) if cfg.get(GATE_REUSE_KEY, PROJECT_DEFAULTS[GATE_REUSE_KEY]) else {}
    )  # gate_reuse on: the merged tree was green on this base, no second run
    passed = final_check.reusable(cmds, passed, final_check.gate_groups(cfg, merge=True))
    for c, rec in passed.items():
        lines.append(f"gate {gates.get(c, c)}: skipped, {gate_record.skip_note(repo, rec)}")
    _log_skipped(a_dir, stage, tasks, passed, gates)
    run = _GateRun(a_dir, stage, tasks, cfg, repo, runner)
    results = _gate_results(run, [c for c in cmds if c not in passed], gates, lines)
    if final_check.not_started(results):  # a gate that could not start is an infrastructure block, not red tests
        return BLOCKED, f"{GATE_NOT_START_MARK}: the merge gate did not run, fix the pipeline and relaunch\n" + "\n".join(lines) + "\n" + final_check.report(
            results, gates
        )
    if any(r[1] for r in results):
        lines += _drop_merged(
            a_dir, stage, tasks
        )  # the work is in the stage branch: a fix goes there, a leftover worktree would only block the driver as "unmerged"
        return FAIL, f"{MERGE_RED_MARK} (merged job branches removed)\n" + "\n".join(lines) + "\n" + final_check.report(results, gates)
    return None


def _merged_tests_step(a_dir, stage, tasks, cfg, repo, runner, lines):
    """Run the Test lines of TASKS and of the earlier-merged tasks they may have broken (merged_tests.selected) once on the merged tree of REPO: each task
    passed alone, not together. They follow the merge order, lead-verified lines are not run. -> (verdict, text) on a red line (FAIL), a line that could
    not run or an unreadable record (BLOCKED), else None: the commits of REPO are then noted as green."""
    tested = merged_tests.heads(repo)
    try:
        chosen, count = merged_tests.selected(a_dir, stage, cfg, repo, tasks)
    except RuntimeError as e:
        return BLOCKED, f"{e}\n" + "\n".join(lines)
    texts = merged_tests.briefs(a_dir, stage, chosen)
    cmds = list(dict.fromkeys(c for text in texts for c in testrun.test_lines(text)))
    if cmds:
        lines.append(f"merged tests: the Test lines of {', '.join(chosen)} ({len(chosen)} of {count} merged tasks)")
        slots = replace(testrun.slots_of("\n".join(texts), cfg), wait=gate_slots.WaitBudget(MERGE_SLOT_WAIT_MAX_S))
        red, skipped = testrun.run_merged_lines(repo, cmds, runner, slots, cfg.get(TEST_ENV_KEY) or {})
        lines += skipped
        if red:
            verdict, detail = red
            if verdict == BLOCKED:  # a line that could not run is not red tests: the job branches stay for the lead
                return BLOCKED, "\n".join(lines) + "\n" + detail
            final_check.log_red_step(a_dir, stage, GATE_KIND_MERGE, "test lines")
            lines += _drop_merged(a_dir, stage, chosen)  # the same as a red gate: the work is in the stage branch
            return FAIL, f"{MERGE_RED_MARK} (merged job branches removed)\n" + "\n".join(lines) + "\n" + detail
    merged_tests.mark_green(a_dir, stage, tested)
    return None


def _remove_all(a_dir, stage, tasks, lines):
    """Remove the worktree of each task, notes into LINES. -> (BLOCKED, text) when a removal is refused, else None."""
    for t in tasks:
        try:
            worktree_merge.remove(a_dir, stage, t)
        except RuntimeError as e:
            return BLOCKED, f"{t}: {e}\n" + "\n".join(lines)
        lines.append(f"{t}: removed")
    return None


def _settle_and_refresh(a_dir, stage, tasks, lines):
    """Note the settled tasks and rebase the stale job branches, notes into LINES. It never stops the merge."""
    settled = [t for t in tasks if worktree_merge.settled_job(a_dir, stage, t)]  # nothing left to merge: no rebase, never a conflict
    lines += [f"{t}: skipped, already on the stage branch" for t in settled]
    refreshed, stale = worktree_refresh.refresh_stale(a_dir, stage, [t for t in tasks if t not in settled])
    lines += [f"{t}: job branch rebased onto the stage branch (its base was behind)" for t in refreshed]
    lines += [f"{t}: job branch is behind the stage branch and the rebase conflicts: {why}" for t, why in stale.items()]


CI_DRIFT_PREFIX = "ci-drift:"  # the report line of a CI command no gate covers (ci_drift.drift)


def _ci_drift_step(a_dir, stage, tasks, cfg, lines):
    """Check the CI workflows against the gates on the merged tree, notes into LINES. -> (verdict, text) on drift (FAIL, handled as a red gate), else None."""
    started = CLOCK()
    problems = ci_drift.drift(a_dir, cfg)
    lines.append(f"ci drift check: {CLOCK() - started:.1f}s")
    if not problems:
        return None
    final_check.log_red_step(a_dir, stage, GATE_KIND_MERGE, "ci drift")
    lines += _drop_merged(a_dir, stage, tasks)  # the same as a red gate: the work is in the stage branch
    return FAIL, f"{MERGE_RED_MARK} (merged job branches removed)\n" + "\n".join(lines) + "\n" + "\n".join(f"{CI_DRIFT_PREFIX} {p}" for p in problems)


def _gates_step(a_dir, stage, tasks, cfg, repo, runner, lines):
    """Run the merge gate commands of the merged tree, then the CI drift check, notes into LINES. -> (verdict, text) to stop with, else None."""
    cmds = final_check.commands(cfg, merge=True)  # the merge gate also runs `gates_merge`
    if not cmds:
        lines.append("no `gates` in pipeline.json: nothing was run")
        return None
    stop = _gate_step(a_dir, stage, tasks, cfg, repo, cmds, runner, lines)
    return stop or _ci_drift_step(a_dir, stage, tasks, cfg, lines)


def _timed(lines, name, step):
    """Run STEP, which gives (verdict, text) to stop with or None, and note its seconds as NAME in LINES. A stop text already holds LINES, so it gets the
    note too."""
    started = CLOCK()
    stop = step()
    lines.append(f"{name}: {CLOCK() - started:.1f}s")
    return (stop[0], f"{stop[1]}\n{lines[-1]}") if stop else None


def _with_total(merge) -> tuple[str, str]:
    """-> the (verdict, report text) of MERGE, with the seconds of all of it as the last line."""
    started = CLOCK()
    verdict, text = merge()
    return verdict, f"{text}\nwhole merge: {CLOCK() - started:.1f}s"


def _tests_part(a_dir, stage, tasks, cfg, repo, runner, lines):
    """_merged_tests_step with its time: two tasks can break a test neither broke alone."""
    return _timed(lines, "merged tests", lambda: _merged_tests_step(a_dir, stage, tasks, cfg, repo, runner, lines))


def _run_parts(a_dir, stage, tasks, runner, lines):
    """Every part of a merge in order, each with its seconds in LINES. -> the (verdict, text) of the part that stops it, else None."""
    cfg = project(a_dir)
    repo = repo_dir(a_dir, cfg)
    parts = (
        lambda: _timed(lines, "settle and refresh", lambda: _settle_and_refresh(a_dir, stage, tasks, lines)),
        lambda: _timed(lines, "squash merges", lambda: _merge_all(a_dir, stage, tasks, repo, lines)),
        lambda: _gates_step(a_dir, stage, tasks, cfg, repo, runner, lines),
        lambda: _tests_part(a_dir, stage, tasks, cfg, repo, runner, lines),
        lambda: _timed(lines, "removal", lambda: _remove_all(a_dir, stage, tasks, lines)),
    )
    return next((stop for part in parts if (stop := part())), None)


def run(a_dir, stage, tasks, runner=None):
    """-> (verdict, report text); the report names the seconds of each part and of the whole merge."""
    lines: list[str] = []
    return _with_total(lambda: _run_parts(a_dir, stage, tasks, runner, lines) or (DONE, "\n".join(lines)))


def _unmerged_member(a_dir, stage, members) -> str | None:
    """The first member that is neither in the merged-task record nor settled, else None."""
    recorded = worktree_marks.recorded_merged(a_dir, stage)
    return next((t for t in members if t not in recorded and not worktree_merge.settled_job(a_dir, stage, t)), None)


def _ladder(evs, key) -> list[dict]:
    """The ladder reports of merge key KEY (b<k>) in the stage log, in log order."""
    pat = rf"{MERGE_KEY_STEP_PREFIX}{key}{MERGE_REPEAT_SUFFIX}"
    return [e for e in evs if e["ev"] == EV_REPORT and re.fullmatch(pat, str(e.get("task", "")))]


def _close_gates(a_dir, stage, members, cfg, repo, runner, lines) -> tuple[str, str] | None:
    """The merge gates, then the Test lines of MEMBERS and of the tasks they may have broken. -> the stop verdict, or None when both are green."""
    return _gates_step(a_dir, stage, members, cfg, repo, runner, lines) or _tests_part(a_dir, stage, members, cfg, repo, runner, lines)


def _already_closed(repo, sid, files) -> tuple[str, str]:
    """No ladder of step SID's merge key is open: DONE when no --files path has a change left, else BLOCKED naming the retry route (nothing is committed)."""
    dirty = merge_commit.dirty_paths(repo, worktree_base.nested_repos(repo))
    left = [f for f in files if f in dirty]
    if left:
        return (
            BLOCKED,
            f"{sid}: already closed, but {', '.join(left)} still has changes: nothing committed. Run `orch.py retry` for the step that holds the fix.",
        )
    return DONE, f"{sid}: already closed"


def _record_close(log, sid, evs, file) -> None:
    """Append the report event that records step SID DONE for the repaired ladder."""
    append_event(
        log,
        {
            "ev": EV_REPORT,
            "id": f"{CLOSE_ID_PREFIX}{sid}-{len(evs) + 1}",
            "task": sid,
            "role": SCRIPT,
            "verdict": DONE,
            "reason": "repair committed by --close-batch",
            "why": CLOSE_WHY_REPAIR,
            "file": file,
        },
    )


def _close_ladder(a_dir, stage, key, members, subject, files, runner):
    """Close the open ladder (key KEY): commit FILES with SUBJECT, run the gates and merged tests, record the first step DONE. -> (verdict, text)."""
    cfg = project(a_dir)
    repo = repo_dir(a_dir, cfg)
    log = os.path.join(a_dir, WORK_DIR, stage, ORCH_LOG)
    evs = read_jsonl(log)
    nested = worktree_base.nested_repos(repo)
    lines: list[str] = []

    def commit():
        pending, why = merge_commit.tree_blocker(repo, cfg, stage, files, nested)
        why = why or merge_commit.commit_step(repo, nested, pending, subject, lines)
        return (BLOCKED, why) if why else None

    stop = _timed(lines, "commit", commit) or _close_gates(a_dir, stage, members, cfg, repo, runner, lines)
    if stop:
        return stop
    _record_close(log, f"{MERGE_KEY_STEP_PREFIX}{key}", evs, _ladder(evs, key)[-1].get("file", ""))
    return DONE, "\n".join(lines)


def _batch_members(evs, key) -> list[str]:
    """The tasks the newest dispatch of the batch ladder merge-KEY covers (its `tasks` list). [] when no dispatch has them."""
    disp = [e for e in evs if e["ev"] == EV_DISPATCH and e.get("task") == f"{MERGE_KEY_STEP_PREFIX}{key}"]
    return list(disp[-1].get("tasks") or []) if disp else []


def close_batch(a_dir, stage, key, subject, files, runner=None):
    """Close the red merge ladder of the batch KEY (b<k>) after the fixer's repair: its own ladder merge-b<k>,
    members the tasks its dispatch covers. Commit FILES with SUBJECT, run the merge gates and the merged-test lines, then record the first step DONE.
    -> (verdict, text); nothing is committed or recorded on BLOCKED."""
    cfg = project(a_dir)
    repo = repo_dir(a_dir, cfg)
    evs = read_jsonl(os.path.join(a_dir, WORK_DIR, stage, ORCH_LOG))
    sid = f"{MERGE_KEY_STEP_PREFIX}{key}"
    if not _ladder(evs, key):
        return BLOCKED, f"no {sid} ladder report in the stage log: the batch merge never ran, nothing committed"
    if ladder_done(evs, key):  # a second call changes nothing, unless a --files path still has a change
        return _already_closed(repo, sid, files)
    members = _batch_members(evs, key)
    try:
        stuck = _unmerged_member(a_dir, stage, members)
    except RuntimeError as e:
        return BLOCKED, str(e)
    if stuck:
        return BLOCKED, f"{stuck}: not merged into the stage branch and not settled: the batch cannot be closed, nothing committed"
    return _with_total(lambda: _close_ladder(a_dir, stage, key, members, subject, files, runner))


def _batch_key(text) -> str:
    """argparse type of --close-batch: a batch key b<k>, else an argument error."""
    if not re.fullmatch(rf"{BATCH_KEY_PREFIX}\d+", text):
        raise argparse.ArgumentTypeError(f"not a batch key (b<k>): {text!r}")
    return text


def main(argv=None):
    ap = argparse.ArgumentParser()
    add_common_args(ap, stage=True)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--tasks")
    mode.add_argument("--close-batch", type=_batch_key, metavar="KEY")
    ap.add_argument("--subject", default="")
    ap.add_argument("--files", default="")
    a = ap.parse_args(argv)
    files = [f for f in a.files.split(",") if f]
    if a.close_batch is not None:
        v, text = close_batch(a.dir, a.stage, a.close_batch, a.subject, files)
    else:
        v, text = run(a.dir, a.stage, [t for t in a.tasks.split(",") if t])
    print(f"VERDICT: {v}\n{text}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
