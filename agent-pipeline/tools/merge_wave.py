#!/usr/bin/env python3
"""merge_wave: merge a wave's job branches into the work branch by script, no model.

    python3 -I /root/.claude/tools/merge_wave.py --dir WORKSPACE --stage S --tasks task-1,task-2

Per task: `wt.merge` (squash, one commit per repo, nested repos too). Then the project's `gates` and `each` checks on the main checkout.
Only when all are green are the tasks' worktrees and branches removed. Safe to re-run: merged tasks are skipped.
First output line: `VERDICT: DONE` (merged, green, removed), `VERDICT: FAIL` (a conflict, or red tests: the lead hands it to a dev) or
`VERDICT: BLOCKED` (the merge cannot start: dirty or wrong-branch main checkout, uncommitted job work)."""

import argparse
import json
import os
import shlex
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I drops the script dir
import testrun
import wt
from audit import final_check
from pipeline import gate_record, merge_regen
from pipeline.configuration import (
    BLOCKED,
    DONE,
    ENV_GATE_KIND,
    FAIL,
    GATE_KIND_MERGE,
    GATE_NOT_START_MARK,
    MERGE_CONFLICT_MARK,
    MERGE_RED_MARK,
    MERGED_TASKS_LOG,
    METRICS_LOG,
    TEST_ENV_KEY,
    WORK_DIR,
    all_gates_of,
    project,
    repo_dir,
    test_env,
)
from pipeline.util import add_common_args, write_text


def _drop_merged(a_dir, stage, tasks):
    """After a red gate: remove the worktree and branch of every task whose content is already in the stage branch. -> report lines. A refused removal is only noted."""
    out = []
    for t in tasks:
        if not wt.is_merged(a_dir, stage, t):
            continue
        try:
            wt.remove(a_dir, stage, t)
            out.append(f"{t}: removed (its content is in the stage branch)")
        except RuntimeError as e:
            out.append(f"{t}: not removed: {e}")
    return out


def _passed_gates(repo, cmds, env=None):
    """CMDS whose green run (a qrun record) is on the merged tree of REPO -> {cmd: record}. The base (stage-branch HEAD) is not compared: a squash merge makes a new HEAD, the tree is what was tested. No tree (not a repo): no skip. A command that does not parse has no record."""
    tree = gate_record.tree_hash(repo)
    hits: dict[str, dict] = {}
    if not tree:
        return hits
    for c in cmds:
        try:
            argv = shlex.split(c)
        except ValueError:
            continue
        rec = gate_record.find_passed(repo, argv, tree=tree, env=env)
        if rec:
            hits[c] = rec
    return hits


def _log_skipped(a_dir, stage, tasks, skipped, gates):
    """A skipped gate command still gets its gate_cmd metrics record (rc 0, seconds 0)."""
    final_check.log_gate_cmds(
        os.path.join(a_dir, WORK_DIR, stage, METRICS_LOG), GATE_KIND_MERGE, [(c, 0, 0, "") for c in skipped], gates, ",".join(tasks), skipped=True
    )


def _gate_results(a_dir, stage, tasks, cfg, repo, cmds, gates, runner, lines):
    """Run the merge gate commands CMDS (`gates`, `gates_merge`, `each`) in REPO. -> the results, with a command accepted by `gate_warn_ok` turned green; LINES gets the notes."""
    kw = {"runner": runner} if runner else {}
    env = {**os.environ, **test_env(cfg, a_dir), ENV_GATE_KIND: GATE_KIND_MERGE}  # qrun records the run as a merge gate run (gate_timing: merge limit)
    results = final_check.run_all(cmds, repo, env, groups=final_check.gate_groups(cfg, repo, merge=True), **kw)
    final_check.log_gate_cmds(os.path.join(a_dir, WORK_DIR, stage, METRICS_LOG), GATE_KIND_MERGE, results, gates, ",".join(tasks))
    rules, notes = final_check.warn_ok_rules(cfg, stage)
    results, accepted = final_check.accept_warnings(results, [g["name"] for g in all_gates_of(cfg)], rules)
    lines += notes
    for g, tail in accepted:
        lines.append(f"gate {g}: red, accepted by pipeline.json `gate_warn_ok` for this stage\n" + "\n".join("  " + x for x in tail.splitlines()))
    return results


def _merged_log(a_dir, stage) -> Path:
    return Path(a_dir, WORK_DIR, stage, MERGED_TASKS_LOG)


def _recorded_merged(a_dir, stage) -> list[str]:
    """The tasks recorded as merged into the stage branch by earlier calls, in order. No record yet: []."""
    p = _merged_log(a_dir, stage)
    if not p.is_file():
        return []
    try:
        recorded = json.loads(p.read_text(encoding="utf-8"))
    except ValueError as e:
        raise RuntimeError(f"merged-task record {p} unreadable ({e}): restore it or remove it") from e
    if not (isinstance(recorded, list) and all(isinstance(t, str) for t in recorded)):
        raise RuntimeError(f"merged-task record {p} unreadable (not a list of task names): restore it or remove it")
    return recorded


def _record_merged(a_dir, stage, task) -> None:
    """Add TASK to the stage's merged-task record. An entry means "merged once in this stage": it stays after the job worktree is removed and is never pruned."""
    recorded = _recorded_merged(a_dir, stage)
    if task not in recorded:
        write_text(_merged_log(a_dir, stage), json.dumps([*recorded, task]) + "\n")


def _merged_set(a_dir, stage, tasks) -> list[str]:
    """The tasks whose content is in the stage branch: the recorded ones, the settled ones still on the stage (a hand merge or a job already merged), and this call's TASKS. -> task names, no repeats."""
    settled = [t for t in wt.read_manifest(a_dir, stage) if wt.settled_job(a_dir, stage, t)]
    return list(dict.fromkeys([*_recorded_merged(a_dir, stage), *settled, *tasks]))


def _merge_all(a_dir, stage, tasks, lines):
    """Merge each task into the stage branch, notes into LINES. -> (verdict, text) when a merge stops the run, else None."""
    for t in tasks:
        try:
            res = wt.merge(a_dir, stage, t)
        except wt.Conflict as e:
            return FAIL, f"{t}: {MERGE_CONFLICT_MARK}, main checkout reset to its last commit. {e}\n" + "\n".join(lines)
        except wt.Blocked as e:
            return BLOCKED, f"{t}: {e}\n" + "\n".join(lines)
        try:
            _record_merged(a_dir, stage, t)
        except RuntimeError as e:
            return BLOCKED, f"{t}: {e}\n" + "\n".join(lines)
        lines.append(f"{t}: {res}")
    return None


def _gate_step(a_dir, stage, tasks, cfg, repo, cmds, runner, lines):
    """Run the merge gate CMDS not already green on the merged tree. -> (verdict, text) on a red gate, else None."""
    gates = final_check.gate_names(cfg, merge=True)
    passed = _passed_gates(repo, cmds, cfg.get(TEST_ENV_KEY) or {})  # the merged tree was green on this base: no second run
    for c, rec in passed.items():
        lines.append(f"gate {gates.get(c, c)}: skipped, {gate_record.skip_note(repo, rec)}")
    _log_skipped(a_dir, stage, tasks, passed, gates)
    results = _gate_results(a_dir, stage, tasks, cfg, repo, [c for c in cmds if c not in passed], gates, runner, lines)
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


def _merged_tests_step(a_dir, stage, merged, cfg, repo, runner, lines):
    """Run the Test lines of the MERGED tasks (this call's and the ones merged earlier) once on the merged tree of REPO: each task passed alone, not together. Only for two or more merged tasks; the union follows the order of MERGED, lead-verified lines are not run. -> (verdict, text) on a red line (FAIL) or a line that could not run (BLOCKED), else None."""
    if len(merged) < 2:
        return None
    briefs = [Path(a_dir, WORK_DIR, stage, f"{t}.md") for t in merged]
    texts = [b.read_text(encoding="utf-8", errors="replace") for b in briefs if b.is_file()]  # no brief (a task with no dev work): no Test lines
    cmds = list(dict.fromkeys(c for text in texts for c in testrun.test_lines(text)))
    if not cmds:
        return None
    red, skipped = testrun.run_merged_lines(repo, cmds, runner, testrun.slots_of("\n".join(texts), cfg), cfg.get(TEST_ENV_KEY) or {})
    lines += skipped
    if red:
        verdict, detail = red
        if verdict == BLOCKED:  # a line that could not run is not red tests: the job branches stay for the lead
            return BLOCKED, "\n".join(lines) + "\n" + detail
        lines += _drop_merged(a_dir, stage, merged)  # the same as a red gate: the work is in the stage branch
        return FAIL, f"{MERGE_RED_MARK} (merged job branches removed)\n" + "\n".join(lines) + "\n" + detail
    return None


def _remove_all(a_dir, stage, tasks, lines):
    """Remove the worktree of each task, notes into LINES. -> (BLOCKED, text) when a removal is refused, else None."""
    for t in tasks:
        try:
            wt.remove(a_dir, stage, t)
        except RuntimeError as e:
            return BLOCKED, f"{t}: {e}\n" + "\n".join(lines)
        lines.append(f"{t}: removed")
    return None


def _settle_and_refresh(a_dir, stage, tasks, lines):
    """Note the settled tasks and rebase the stale job branches, notes into LINES."""
    settled = [t for t in tasks if wt.settled_job(a_dir, stage, t)]  # nothing left to merge: no rebase, never a conflict
    lines += [f"{t}: skipped, already on the stage branch" for t in settled]
    refreshed, stale = wt.refresh_stale(a_dir, stage, [t for t in tasks if t not in settled])
    lines += [f"{t}: job branch rebased onto the stage branch (its base was behind)" for t in refreshed]
    lines += [f"{t}: job branch is behind the stage branch and the rebase conflicts: {why}" for t, why in stale.items()]


def _gates_step(a_dir, stage, tasks, cfg, repo, runner, lines):
    """Run the merge gate commands of the merged tree, notes into LINES. -> (verdict, text) to stop with, else None."""
    cmds = final_check.commands(cfg, repo, merge=True)  # the merge gate also runs `gates_merge`
    if not cmds:
        lines.append("no `gates` in pipeline.json: nothing was run")
        return None
    return _gate_step(a_dir, stage, tasks, cfg, repo, cmds, runner, lines)


def run(a_dir, stage, tasks, runner=None):
    """-> (verdict, report text)."""
    lines: list[str] = []
    _settle_and_refresh(a_dir, stage, tasks, lines)
    stop = _merge_all(a_dir, stage, tasks, lines)
    if stop:
        return stop
    cfg = project(a_dir)
    repo = repo_dir(a_dir, cfg)
    stop = merge_regen.run(a_dir, cfg, repo, lines)  # generated files the merge made stale: regenerated and committed before the gate
    if stop:
        return stop
    stop = _gates_step(a_dir, stage, tasks, cfg, repo, runner, lines)
    if stop:
        return stop
    try:
        merged = _merged_set(a_dir, stage, tasks)
    except RuntimeError as e:
        return BLOCKED, f"{e}\n" + "\n".join(lines)
    # two tasks can break a test neither broke alone; settled and earlier-merged tasks too, the merged tree is new
    stop = _merged_tests_step(a_dir, stage, merged, cfg, repo, runner, lines)
    if stop:
        return stop
    stop = _remove_all(a_dir, stage, tasks, lines)
    if stop:
        return stop
    return DONE, "\n".join(lines)


def main(argv=None):
    ap = argparse.ArgumentParser()
    add_common_args(ap, stage=True)
    ap.add_argument("--tasks", required=True)
    a = ap.parse_args(argv)
    v, text = run(a.dir, a.stage, [t for t in a.tasks.split(",") if t])
    print(f"VERDICT: {v}\n{text}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
