#!/usr/bin/env python3
"""merge_wave: merge a wave's job branches into the work branch by script, no model.

    python3 -I /root/.claude/tools/merge_wave.py --dir WORKSPACE --stage S --tasks task-1,task-2

Per task: `wt.merge` (squash, one commit per repo, nested repos too). Then the project's `gates` and `each` checks on the main checkout.
Only when all are green are the tasks' worktrees and branches removed. Safe to re-run: merged tasks are skipped.
First output line: `VERDICT: DONE` (merged, green, removed), `VERDICT: FAIL` (a conflict, or red tests: the lead hands it to a dev) or
`VERDICT: BLOCKED` (the merge cannot start: dirty or wrong-branch main checkout, uncommitted job work).

    python3 -I /root/.claude/tools/merge_wave.py --dir WORKSPACE --stage S --close-wave N [--subject SUBJ --files a,b]

`--close-wave N` (mutually exclusive with `--tasks`) closes a red wave merge after a fixer's repair: it commits only the `--files` paths
with SUBJ (a nested repo's path in that repo), runs the merge gates, then records the wave step `merge-wN` DONE in the stage log.
Same VERDICT line; BLOCKED when a wave member is not merged, no `merge-wN` ladder report exists, or the main checkout is off the work branch.

    python3 -I /root/.claude/tools/merge_wave.py --dir WORKSPACE --stage S --close-batch KEY [--subject SUBJ --files a,b]

`--close-batch KEY` (KEY `b<k>`, a late batch) does the same for the batch's own ladder `merge-b<k>`: its members are the tasks its dispatch covers."""

import argparse
import json
import os
import re
import shlex
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I drops the script dir
import testrun
from audit import final_check
from pipeline import gate_record, gate_slots, gitx, merge_regen, worktree_base, worktree_marks, worktree_merge, worktree_refresh
from pipeline.configuration import (
    BATCH_KEY_PREFIX,
    BLOCKED,
    CLOSE_ID_PREFIX,
    CLOSE_WHY_REPAIR,
    DONE,
    ENV_GATE_KIND,
    EV_DISPATCH,
    EV_REPORT,
    EV_SKIP,
    FAIL,
    GATE_KIND_MERGE,
    GATE_NOT_START_MARK,
    MERGE_CONFLICT_MARK,
    MERGE_KEY_STEP_PREFIX,
    MERGE_RED_MARK,
    MERGE_REPEAT_SUFFIX,
    MERGE_STEP_PREFIX,
    METRICS_LOG,
    ORCH_LOG,
    SCRIPT,
    TASKS_FILE,
    TEST_ENV_KEY,
    WORK_DIR,
    all_gates_of,
    project,
    repo_dir,
    test_env,
    work_branch,
)
from pipeline.graph_merge_steps import ladder_done, late_batches, wave_key
from pipeline.tasks import parse_tasks
from pipeline.util import add_common_args, append_event, read_jsonl, write_text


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
    n, heavy_n = testrun.slots_of("", cfg)  # the merge has no brief: heavy only when the project sets `gate_heavy`
    with gate_slots.held(n, heavy_n=heavy_n):  # the merge gate takes a slot like a task test run; released on red or on an exception
        results = final_check.run_all(
            cmds, repo, env, groups=final_check.gate_groups(cfg, repo, merge=True), **kw
        )  # no nested acquire: run_all runs no slot taker
    final_check.log_gate_cmds(os.path.join(a_dir, WORK_DIR, stage, METRICS_LOG), GATE_KIND_MERGE, results, gates, ",".join(tasks))
    rules, notes = final_check.warn_ok_rules(cfg, stage)
    results, accepted = final_check.accept_warnings(results, [g["name"] for g in all_gates_of(cfg)], rules)
    lines += notes
    for g, tail in accepted:
        lines.append(f"gate {g}: red, accepted by pipeline.json `gate_warn_ok` for this stage\n" + "\n".join("  " + x for x in tail.splitlines()))
    return results


def _record_merged(a_dir, stage, task) -> None:
    """Add TASK to the stage's merged-task record. An entry means "merged once in this stage": it stays after the job worktree is removed and is never pruned."""
    recorded = worktree_marks.recorded_merged(a_dir, stage)
    if task not in recorded:
        write_text(worktree_marks.merged_log(a_dir, stage), json.dumps([*recorded, task]) + "\n")


def _merged_set(a_dir, stage, tasks) -> list[str]:
    """The tasks whose content is in the stage branch: the recorded ones, the settled ones still on the stage (a hand merge or a job already merged), and this call's TASKS. -> task names, no repeats."""
    settled = [t for t in worktree_base.read_manifest(a_dir, stage) if worktree_merge.settled_job(a_dir, stage, t)]
    return list(dict.fromkeys([*worktree_marks.recorded_merged(a_dir, stage), *settled, *tasks]))


def _merge_all(a_dir, stage, tasks, lines):
    """Merge each task into the stage branch, notes into LINES. -> (verdict, text) when a merge stops the run, else None."""
    for t in tasks:
        try:
            res = worktree_merge.merge(a_dir, stage, t)
        except worktree_merge.Conflict as e:
            return FAIL, f"{t}: {MERGE_CONFLICT_MARK}, main checkout reset to its last commit. {e}\n" + "\n".join(lines)
        except worktree_marks.Blocked as e:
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


UNION_MIN_TASKS = 2  # one task alone already ran its own Test lines


def _merged_tests_step(a_dir, stage, merged, cfg, repo, runner, lines):
    """Run the Test lines of the MERGED tasks (this call's and the ones merged earlier) once on the merged tree of REPO: each task passed alone, not together. Only for two or more merged tasks; the union follows the order of MERGED, lead-verified lines are not run. -> (verdict, text) on a red line (FAIL) or a line that could not run (BLOCKED), else None."""
    if len(merged) < UNION_MIN_TASKS:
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
            worktree_merge.remove(a_dir, stage, t)
        except RuntimeError as e:
            return BLOCKED, f"{t}: {e}\n" + "\n".join(lines)
        lines.append(f"{t}: removed")
    return None


def _settle_and_refresh(a_dir, stage, tasks, lines):
    """Note the settled tasks and rebase the stale job branches, notes into LINES."""
    settled = [t for t in tasks if worktree_merge.settled_job(a_dir, stage, t)]  # nothing left to merge: no rebase, never a conflict
    lines += [f"{t}: skipped, already on the stage branch" for t in settled]
    refreshed, stale = worktree_refresh.refresh_stale(a_dir, stage, [t for t in tasks if t not in settled])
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
    # generated files the merge made stale are regenerated and committed before the gate
    stop = merge_regen.run(a_dir, cfg, repo, lines) or _gates_step(a_dir, stage, tasks, cfg, repo, runner, lines)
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


def _wave_members(a_dir, stage, wave, evs) -> list[str]:
    """The tasks of wave WAVE in the stage task table: not `manual`, not skipped (a skip event). -> task ids in table order."""
    skipped = {e.get("task") for e in evs if e["ev"] == EV_SKIP}
    rows = parse_tasks(os.path.join(a_dir, WORK_DIR, stage, TASKS_FILE))
    return [r["id"] for r in rows if r.get("wave") == wave and "manual" not in r and r["id"] not in skipped]


def _unmerged_member(a_dir, stage, members) -> str | None:
    """The first member that is neither in the merged-task record nor settled, else None."""
    recorded = worktree_marks.recorded_merged(a_dir, stage)
    return next((t for t in members if t not in recorded and not worktree_merge.settled_job(a_dir, stage, t)), None)


PORCELAIN_MIN_RECORD = 4  # `XY name`: two status letters, a space and at least one name character


def _status_entries(path, nested) -> list[tuple[str, list[str]]]:
    """(XY, names) per changed entry of checkout PATH, from `git status --porcelain -z --untracked-files=all`: raw names (no quoting, a new folder lists its files), a rename carries its new and its old name. Untracked nested repos (NESTED) and wt.py's links do not count."""
    recs = gitx.run(path, "status", "--porcelain", "-z", "--untracked-files=all").stdout.split("\0")
    skip = {n.rstrip("/") for n in nested} | {n for n in worktree_base.LINK if os.path.islink(os.path.join(path, n))}
    entries: list[tuple[str, list[str]]] = []
    i = 0
    while i < len(recs):
        rec = recs[i]
        i += 1
        if len(rec) < PORCELAIN_MIN_RECORD:  # the empty tail after the last NUL
            continue
        xy, names = rec[:2], [rec[3:]]
        if "R" in xy or "C" in xy:  # -z: the old name follows as its own record
            names.append(recs[i])
            i += 1
        if xy == "??" and names[0].rstrip("/") in skip:
            continue
        entries.append((xy, names))
    return entries


def _dirty_paths(repo, nested) -> list[str]:
    """Changed paths of the main checkout REPO, and of each nested repo as `<nested>/<path>`."""
    out = [p for _, names in _status_entries(repo, nested) for p in names]
    for n in nested:
        p = os.path.join(repo, n)
        out += [f"{n}/{x}" for _, names in _status_entries(p, []) for x in names]
    return out


def _commit_files(repo, nested, files, subject) -> list[str]:
    """Commit FILES only (paths of REPO or `<nested>/<path>`), each in its own repo, with SUBJECT. Groups commit in sorted order, the main repo ("") first. -> the repos that got a commit. A git failure raises RuntimeError naming the repos committed before it."""
    groups: dict[str, list[str]] = {}
    for f in files:
        n = next((x for x in nested if f.startswith(x + "/")), "")
        groups.setdefault(n, []).append(f[len(n) + 1 :] if n else f)
    done: list[str] = []
    for n, rels in sorted(groups.items()):
        d = os.path.join(repo, n) if n else repo
        # a path staged as removed (`git rm`, or the old name of `git mv`) has no file to add: it is only committed
        gone = {names[-1] for xy, names in _status_entries(d, []) if xy[0] in "DR"}
        try:
            adds = [r for r in rels if r not in gone]
            if adds:
                gitx.out(d, "add", "--", *adds)
            gitx.out(d, "commit", "-q", "-m", subject, "--", *rels)
        except RuntimeError as e:
            raise RuntimeError(f"{e}. Commits made before the failure: {', '.join(done) or 'none'}") from e
        done.append(n or ".")
    return done


def _ladder(evs, key, tag="") -> list[dict]:
    """The ladder reports of merge key KEY (w<N> wave, b<k> batch) in the stage log, in log order. TAG "" is the first step, `-late<k>` a late batch."""
    pat = rf"{MERGE_KEY_STEP_PREFIX}{key}{tag}{MERGE_REPEAT_SUFFIX}"
    return [e for e in evs if e["ev"] == EV_REPORT and re.fullmatch(pat, str(e.get("task", "")))]


def _wave_blocker(a_dir, stage, wave, evs, tag) -> tuple[list[str], str]:
    """The members of wave WAVE and why the wave cannot close yet ('' when it can). A partial ladder (`-p<k>`) closes over the members the stage holds: the others wait for the wave. Raises RuntimeError from the worktree manifest."""
    members = _wave_members(a_dir, stage, wave, evs)
    if re.fullmatch(PARTIAL_TAG, tag):
        held = _merged_set(a_dir, stage, [])
        return [t for t in members if t in held], ""
    stuck = _unmerged_member(a_dir, stage, members)
    if stuck:
        return members, f"{stuck}: not merged into the stage branch and not settled: the wave cannot be closed, nothing committed"
    if not _ladder(evs, wave_key(wave)):
        return members, f"no {MERGE_STEP_PREFIX}{wave} ladder report in the stage log: the wave merge never ran, nothing committed"
    return members, ""


def _tree_blocker(repo, cfg, stage, files, nested) -> tuple[list[str], str]:
    """The --files paths that have a change to commit, and why the main checkout cannot be committed ('' when it can)."""
    want = work_branch(cfg, stage)
    cur = gitx.out(repo, "branch", "--show-current", check=False)
    if cur != want:
        return [], f"main checkout {repo} is on `{cur}`, not `{want}`: check it out, nothing committed"
    dirty = _dirty_paths(repo, nested)
    stray = [p for p in dirty if p not in files]
    if stray:
        return [], "uncommitted changes outside --files: " + ", ".join(stray[:8]) + ". Nothing committed."
    return [f for f in files if f in dirty], ""


def _commit_step(repo, nested, pending, subject, lines) -> str:
    """Commit PENDING with SUBJECT and append the report lines to LINES. -> '' or the BLOCKED text (bad subject, git failure)."""
    if not pending:
        return ""
    if not worktree_merge.subject_ok(subject):
        return f"--subject must look like `<type>(<area>): <what>`: {subject!r}. Nothing committed."
    try:
        lines += [f"committed in {r}: {subject}" for r in _commit_files(repo, nested, pending, subject)]
    except RuntimeError as e:
        return f"commit failed: {e}"
    return ""


def _close_gates(a_dir, stage, members, cfg, repo, runner, lines) -> tuple[str, str] | None:
    """The merge gates, then the merged-test lines of MEMBERS. -> the stop verdict, or None when both are green."""
    stop = _gates_step(a_dir, stage, members, cfg, repo, runner, lines)
    if stop:
        return stop
    try:
        merged = _merged_set(a_dir, stage, members)
    except RuntimeError as e:
        return BLOCKED, f"{e}\n" + "\n".join(lines)
    return _merged_tests_step(a_dir, stage, merged, cfg, repo, runner, lines)


PARTIAL_TAG = r"-p\d+"  # ladder tag of a partial merge (graph_merge_steps.partial_merge): `merge-w<N>-p<k>`


def _partial_tags(evs, wave) -> list[tuple[int, str]]:
    """The partial merge ladders of WAVE (`merge-w<N>-p<k>`) as (index of the first event, tag), oldest first."""
    pat = re.compile(rf"{MERGE_STEP_PREFIX}{wave}({PARTIAL_TAG})")
    first: dict[str, int] = {}
    for i, e in enumerate(evs):
        m = pat.fullmatch(str(e.get("task", "")))
        if m:
            first.setdefault(m[1], i)
    return sorted((i, tag) for tag, i in first.items())


def _open_tag(evs, wave) -> str | None:
    """The ladder tag --close-wave repairs: the newest partial or late ladder that has reports and is not done, else the wave ladder (""). None when no ladder of the wave is open."""
    partials = _partial_tags(evs, wave)
    key = wave_key(wave)
    late = [(i, tag) for i, tag, _ in late_batches(evs, key)]
    for _, tag in sorted([*late, *partials], reverse=True):
        if _ladder(evs, key, tag) and not ladder_done(evs, key, tag):
            return tag
    if ladder_done(evs, key):
        return None
    if not _ladder(evs, key) and any(ladder_done(evs, key, tag) for _, tag in partials):
        return None  # the partial merge was repaired and the wave merge never ran: no ladder is open
    return ""


def _already_closed(repo, sid, files) -> tuple[str, str]:
    """No ladder of step SID's merge key is open: DONE when no --files path has a change left, else BLOCKED naming the retry route (nothing is committed)."""
    dirty = _dirty_paths(repo, worktree_base.nested_repos(repo))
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
            "reason": "repair committed by --close-wave",
            "why": CLOSE_WHY_REPAIR,
            "file": file,
        },
    )


def _close_ladder(a_dir, stage, key, tag, members, subject, files, runner):
    """Close the open ladder (key KEY, tag TAG): commit FILES with SUBJECT, run the gates and merged tests, record the first step DONE. -> (verdict, text)."""
    cfg = project(a_dir)
    repo = repo_dir(a_dir, cfg)
    log = os.path.join(a_dir, WORK_DIR, stage, ORCH_LOG)
    evs = read_jsonl(log)
    nested = worktree_base.nested_repos(repo)
    pending, why = _tree_blocker(repo, cfg, stage, files, nested)
    lines: list[str] = []
    why = why or _commit_step(repo, nested, pending, subject, lines)
    if why:
        return BLOCKED, why
    stop = _close_gates(a_dir, stage, members, cfg, repo, runner, lines)
    if stop:
        return stop
    _record_close(log, f"{MERGE_KEY_STEP_PREFIX}{key}{tag}", evs, _ladder(evs, key, tag)[-1].get("file", ""))
    return DONE, "\n".join(lines)


def close_wave(a_dir, stage, wave, subject, files, runner=None):
    """Close the red merge ladder of WAVE after the fixer's repair: the newest open partial or late ladder, else the wave merge. Commit FILES with SUBJECT, run the merge gates and the merged-test lines, then record that ladder's first step DONE in the stage log. -> (verdict, text); nothing is committed or recorded on BLOCKED."""
    cfg = project(a_dir)
    repo = repo_dir(a_dir, cfg)
    evs = read_jsonl(os.path.join(a_dir, WORK_DIR, stage, ORCH_LOG))
    tag = _open_tag(evs, wave)
    if tag is None:  # no ladder open: a second call changes nothing, unless a --files path still has a change
        return _already_closed(repo, f"{MERGE_STEP_PREFIX}{wave}", files)
    try:
        members, why = _wave_blocker(a_dir, stage, wave, evs, tag)
    except RuntimeError as e:
        return BLOCKED, str(e)
    if why:
        return BLOCKED, why
    return _close_ladder(a_dir, stage, wave_key(wave), tag, members, subject, files, runner)


def _batch_members(evs, key) -> list[str]:
    """The tasks the newest dispatch of the batch ladder merge-KEY covers (its `tasks` list, logged by the late merge). [] when no dispatch has them."""
    disp = [e for e in evs if e["ev"] == EV_DISPATCH and e.get("task") == f"{MERGE_KEY_STEP_PREFIX}{key}"]
    return list(disp[-1].get("tasks") or []) if disp else []


def close_batch(a_dir, stage, key, subject, files, runner=None):
    """Close the red merge ladder of the late batch KEY (b<k>) after the fixer's repair: its own ladder merge-b<k>,
    members the tasks its dispatch covers. Same commit, gates and record as close_wave.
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
    return _close_ladder(a_dir, stage, key, "", members, subject, files, runner)


def _batch_key(text) -> str:
    """argparse type of --close-batch: a late batch key b<k>, else an argument error."""
    if not re.fullmatch(rf"{BATCH_KEY_PREFIX}\d+", text):
        raise argparse.ArgumentTypeError(f"not a batch key (b<k>): {text!r}")
    return text


def main(argv=None):
    ap = argparse.ArgumentParser()
    add_common_args(ap, stage=True)
    mode = ap.add_mutually_exclusive_group(required=True)
    mode.add_argument("--tasks")
    mode.add_argument("--close-wave", type=int, metavar="N")
    mode.add_argument("--close-batch", type=_batch_key, metavar="KEY")
    ap.add_argument("--subject", default="")
    ap.add_argument("--files", default="")
    a = ap.parse_args(argv)
    files = [f for f in a.files.split(",") if f]
    if a.close_wave is not None:
        v, text = close_wave(a.dir, a.stage, a.close_wave, a.subject, files)
    elif a.close_batch is not None:
        v, text = close_batch(a.dir, a.stage, a.close_batch, a.subject, files)
    else:
        v, text = run(a.dir, a.stage, [t for t in a.tasks.split(",") if t])
    print(f"VERDICT: {v}\n{text}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
