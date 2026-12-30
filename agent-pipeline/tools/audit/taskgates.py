#!/usr/bin/env python3
"""taskgates: script step after a dev DONE and a green test run (always, when the project has gates or each and job worktrees). Runs the project's full gate set
(`gates` + `each`, the same commands and `parallel` groups as the merge gate) once in the task's job worktree.

    python3 -I /root/.claude/tools/audit/taskgates.py --stage S --task task-N [--dir D]

Prints `VERDICT: DONE` (all green, or the worktree content is unchanged since the last green run of this task), `VERDICT: FAIL` plus the
failing gates' output (the dev reworks it), or `VERDICT: BLOCKED` when the task has no job worktree (never run on the main checkout) or no gates exist."""

import argparse
import contextlib
import fnmatch
import hashlib
import json
import os
import re
import sys
import time

sys.path[:0] = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]  # -I drops the script dir
import testrun
from pipeline import gate_artifacts, gate_record, gate_slots, gitx, lang_failures, lang_tests, worktree_base, worktree_marks
from pipeline.configuration import (
    BASE_FLAKE_PREFIX,
    BASE_TIERS_LOCK_DIR,
    BASE_WHY_BRANCH,
    BASE_WHY_DIRTY,
    BLOCKED,
    CLEARED_UNSEEN,
    COLLISION_FILE_RE,
    COLLISION_UNSETTLED,
    DIFF_SHA_LEN,
    DONE,
    ENV_GATE_KIND,
    FAIL,
    GATE_ARTIFACT_LINE,
    GATE_BASE_CHECK_KEY,
    GATE_COLLISION_RERUNS_KEY,
    GATE_FLAKE_RERUN_KEY,
    GATE_HEAVY_SLOTS_DEFAULT,
    GATE_HEAVY_SLOTS_KEY,
    GATE_KIND_FULL,
    GATE_KIND_TASK,
    GATE_REUSE_KEY,
    GATE_SKIP_PATHS,
    GATE_TIME_WARN_KEY,
    METRICS_LOG,
    TASKGATES_SHA_NAME,
    TEST_ENV_KEY,
    WORK_DIR,
    project,
    repo_dir,
    test_env,
    work_branch,
)
from pipeline.util import read_text, swallowed, write_text

from audit import final_check, gate_failures, gatewatch

BASE_TIERS_BUSY_LINE = (
    "skipped tiers not compared with the stage base here, not green: another gate run of the stage still compares them; the next gate run reads its result"
)
BASE_TIERS_STAMP = "base-tiers.json"  # .work/<stage>/: the skipped-tier commands found red on the stage base at the first gate run of the stage


def content_sha(d, stage, task, git=gitx.try_out):
    """Hash of the task's worktree content: per repo HEAD, `git diff HEAD` and the untracked files (names and bytes). `git(repo, *args)` -> text is injectable."""
    h = hashlib.sha256()
    _cfg, _branch, parts = worktree_marks.task_parts(d, stage, task)
    for rel, _repo, w in parts:
        h.update(f"{rel}\0{git(w, 'rev-parse', 'HEAD')}\0{git(w, 'diff', 'HEAD')}\0".encode())
        for name in sorted((git(w, "ls-files", "--others", "--exclude-standard") or "").splitlines()):
            try:
                with open(os.path.join(w, name), "rb") as f:
                    h.update(name.encode() + b"\0" + f.read())
            except OSError:
                h.update(name.encode() + b"\0")
    return h.hexdigest()[:DIFF_SHA_LEN]


def no_change(d, stage, task, git=gitx.try_out):
    """True when every repo of the task's job worktree is still at its base commit with nothing changed: the gates would only repeat the base's result (a read-only task, its output is outside the repo). A git that cannot answer (timeout, missing, locked) is "changed": the gates run."""
    try:
        info = worktree_base.live_job(d, stage, task)
        _cfg, _branch, parts = worktree_marks.task_parts(d, stage, task)
        if not info or not parts:
            return False
        for _rel, repo, w in parts:
            head, base = (git(w, "rev-parse", "HEAD") or "").strip(), (git(repo, "rev-parse", "--verify", info["base"]) or "").strip()
            if not head or head != base or git(w, "status", "--porcelain") is None or worktree_marks.dirty_tree(w, repo):
                return False
    except (RuntimeError, OSError) as ex:  # a git that cannot answer means "changed": the gates run
        swallowed("taskgates.no_change", ex)
        return False
    return True


def sha_file(d, stage, task):
    return os.path.join(d, WORK_DIR, stage, TASKGATES_SHA_NAME.format(task=task))


def _extra(warn, green, env, cwd, git, names=()):
    """The text after the gate output: the gate_watch warning, and on a red run the process environment."""
    if green:
        return warn
    hooks = (git(cwd, "config", "core.hooksPath") or "").strip()
    return "\n".join(x for x in (warn, gatewatch.environment(env, cwd, hooks, names)) if x)


def _collision(cmd, text):
    """-> (what the red output of the gate CMD names as its one failed test file, package or target, the command that runs it alone); ("", "") when it names
    none or several, or when CMD cannot run one alone. A Python test file is found by its name (COLLISION_FILE_RE) and added to CMD."""
    names = set(re.findall(COLLISION_FILE_RE, text))
    if names:
        return (name := names.pop(), f"{cmd} {name}") if len(names) == 1 else ("", "")
    whole = gate_failures.full_text(text) or ""
    targets = {f.target for f in lang_failures.failures(whole)}
    if len(targets) != 1 or lang_failures.incomplete(whole):  # what an ended run did not reach would pass unseen
        return "", ""
    target = targets.pop()
    alone = lang_tests.alone(cmd, target) if target else ""
    return (" ".join(target), alone) if alone else ("", "")


def _collision_reruns(cfg, res, cwd, env, kw, run_id):
    """-> (results with each red command whose output names one test file, package or target turned green when that passes alone on a rerun, [(command, name,
    run ids, passed)]). It runs alone in the job worktree up to `gate_collision_reruns` times; the first green
    rerun ends it. When the output holds more than that
    test (a lint or coverage finding), the whole command must be green once more. Run ids: `<run_id>.1` is the first run, `.2`, `.3`... the reruns."""
    n = cfg[GATE_COLLISION_RERUNS_KEY]
    out, seen = [], []
    for c, rc, secs, text in res:
        f, alone = _collision(c, text) if rc != 0 and rc not in final_check.WARN_BAD_RC else ("", "")
        if not f or n < 1:
            out.append((c, rc, secs, text))
            continue
        ids, again_rc = [f"{run_id}.1"], rc
        for k in range(n):
            again_rc = final_check.run_all([alone], cwd, env, **kw)[0][1]
            ids.append(f"{run_id}.{k + 2}")
            if again_rc == 0:
                break
        extra = gate_failures.unexplained(text) if again_rc == 0 else ""
        if extra:  # the failed test does not explain all of the red: only the whole gate can
            again_rc = final_check.run_all([c], cwd, env, **kw)[0][1]
            ids.append(f"{run_id}.{len(ids) + 1}")
            f = f if again_rc == 0 else COLLISION_UNSETTLED.format(name=f, what=extra)
        passed = again_rc == 0
        seen.append((c, f, ids, passed))
        out.append((c, 0 if passed else rc, secs, text))
    return out, seen


def _run_gates(cfg, cmds, cwd, root, env, runner, stage, run_id):
    """-> (results, commands cleared, {red command: why it was not cleared}, {flaky command: test ids}, collisions). The gates run in the job worktree CWD; with `gate_base_check` (default on) a red command that is red on the stage base ROOT too is not this task's failure; with `gate_flake_rerun` (default on) a red command runs once more, unchanged, and one that is green then is a flake; a command still red whose output names one test file reruns that file alone (`gate_collision_reruns`, default 1)."""
    env = {**env, ENV_GATE_KIND: GATE_KIND_TASK}  # qrun records the run as a task gate run (gate_timing: unit limit)
    kw = {"runner": runner} if runner else {}
    res = final_check.run_all(cmds, cwd, env, groups=final_check.gate_groups(cfg, cwd), **kw)
    cleared, why = [], {}
    if cfg.get(GATE_BASE_CHECK_KEY, True):
        problem = _base_problem(cfg, root, stage)
        base_cmds = set(final_check.commands(cfg, root, merge=True, final=True))  # every tier of the final checks, the skipped ones included
        if problem:
            why = final_check.uncleared_reasons(res, [], base_cmds, problem)
        else:
            new: dict[str, str] = {}
            res, cleared = final_check.clear_base_red(
                res, root, env, groups=final_check.gate_groups(cfg, root), base_cmds=base_cmds, job_root=cwd, new=new, **kw
            )
            why = final_check.uncleared_reasons(res, cleared, base_cmds, new=new)
    flaky = {}
    if cfg.get(GATE_FLAKE_RERUN_KEY, True):
        res, flaky = final_check.rerun_red(res, cwd, env, groups=final_check.gate_groups(cfg, cwd), **kw)
    res, collisions = _collision_reruns(cfg, res, cwd, env, kw, run_id)  # after the flake rerun: only the reds it left
    passed = {c for c, _f, _ids, ok in collisions if ok}
    why = {c: w for c, w in why.items() if c not in flaky and c not in passed}
    return res, cleared, why, flaky, collisions


def _base_problem(cfg, root, stage, git=gitx.try_out):
    """-> "" when the main checkout ROOT is a fair stage base (on the stage's work branch and clean), else what is wrong. A dirty or other-branch checkout (a merge in progress, a lead's edit) proves nothing, so no red is cleared."""
    want = work_branch(cfg, stage)
    have = (git(root, "branch", "--show-current") or "").strip()
    if have != want:
        return BASE_WHY_BRANCH.format(have=have or "no branch", want=want)
    if (git(root, "status", "--porcelain") or "").strip():
        return BASE_WHY_DIRTY
    return ""


def _skipped_tiers(cfg, root, cmds):
    """-> the commands of the tiers the stage gates skip (`gates_merge`, `gates_final`) that are not among the task gate commands CMDS."""
    return [c for c in final_check.commands(cfg, root, merge=True, final=True) if c not in cmds]


def _read_red(stamp):
    """-> the red commands recorded in STAMP, or None when there is no readable stamp yet."""
    try:
        return json.loads(read_text(stamp))
    except (OSError, ValueError):
        return None


def _run_base_tiers(cfg, root, skipped, env, runner, wait):
    """-> (red, unchecked): the commands among SKIPPED that are red on the stage base ROOT, and those that timed out or could not run there (final_check.WARN_BAD_RC: not checked). They run inside one machine-wide heavy slot (`gate_heavy_slots`), so the base run takes the same slot as a heavy gate run, and wait for it on the WaitBudget WAIT of the step. They are full tiers, so they run with the full gate's time limit, not the task gate's."""
    env = {**env, ENV_GATE_KIND: GATE_KIND_FULL}
    kw = {"runner": runner} if runner else {}
    with gate_slots.held(0, heavy_n=cfg.get(GATE_HEAVY_SLOTS_KEY, GATE_HEAVY_SLOTS_DEFAULT), budget=wait):
        res = final_check.run_all(skipped, root, env, groups=final_check.gate_groups(cfg, root, merge=True, final=True), **kw)
    red = [c for c, rc, _s, _t in res if rc != 0 and rc not in final_check.WARN_BAD_RC]
    unchecked = [c for c, rc, _s, _t in res if rc in final_check.WARN_BAD_RC]
    return red, unchecked


def base_tier_lines(cfg, d, stage, root, cmds, env, runner=None, wait=None):
    """-> one line per skipped-tier command that is red on the stage base ROOT, and one per one that timed out or could not run there (not checked, not green). The comparison runs once per stage (stamp BASE_TIERS_STAMP in .work/<stage>), under one stage lock: a parallel call waits for it on the WaitBudget WAIT of its step, then reads the stamp the first call wrote; a wait that ends without one gives a line that says so. The stamp is written only when every command finished, so a call with an unchecked command compares again at the next gate run. Every later gate run logs the recorded lines, so a base-red tier shows at the first gate, not after every task."""
    skipped = _skipped_tiers(cfg, root, cmds)
    if not skipped:
        return []
    stamp = os.path.join(d, WORK_DIR, stage, BASE_TIERS_STAMP)
    red = _read_red(stamp)
    unchecked = []
    if red is None:
        with gate_slots.held(1, base=os.path.join(d, WORK_DIR, stage, BASE_TIERS_LOCK_DIR), budget=wait) as locked:
            red = _read_red(stamp)  # another call may have written the stamp while this one waited for the lock
            if red is None and not locked:
                return [BASE_TIERS_BUSY_LINE]
            if red is None:
                red, unchecked = _run_base_tiers(cfg, root, skipped, env, runner, wait)
                if not unchecked:
                    with contextlib.suppress(OSError):  # a stamp that cannot be written just makes the next gate run compare again
                        write_text(stamp, json.dumps(red) + "\n")
    names = final_check.gate_names(cfg, merge=True, final=True)
    lines = [f"gate {names.get(c, c)}: red on the stage base too ({root}), skipped tier surfaced at the first gate of the stage: {c}" for c in red]
    lines += [f"gate {names.get(c, c)}: not checked on the stage base ({root}, timed out or could not run), not green: {c}" for c in unchecked]
    return lines


def docs_only(d, stage, task, git=gitx.try_out):
    """True when every file the task changed against its base (tracked or new, in every repo) matches GATE_SKIP_PATHS: a docs-only task. A git that cannot answer, or no change at all, is False: the gates run."""
    try:
        info = worktree_base.live_job(d, stage, task)
        _cfg, _branch, parts = worktree_marks.task_parts(d, stage, task)
        if not info or not parts:
            return False
        names = []
        for _rel, _repo, w in parts:
            out = git(w, "diff", "--name-only", info["base"])
            new = git(w, "ls-files", "--others", "--exclude-standard")
            if out is None or new is None:
                return False
            names += out.splitlines() + new.splitlines()
    except (RuntimeError, OSError) as ex:  # a git that cannot answer means "changed": the gates run
        swallowed("taskgates.docs_only", ex)
        return False
    return bool(names) and all(any(fnmatch.fnmatch(n, g) for g in GATE_SKIP_PATHS) for n in names)


def _skip_reason(cfg, d, stage, task, git):
    """-> (why the gates need not run, "") or ("", content hash of the worktree): no change against the base, a docs-only change (the merge gate and CI still run the gates), or the same content as the last green run."""
    if not cfg.get("worktrees"):
        return "", ""
    if no_change(d, stage, task, git):
        return "the job worktree has no change against its base: gates not run (they would repeat the base's result; the merge gate runs the real code)", ""
    if docs_only(d, stage, task, git):
        return "docs-only, task gate skipped; merge gate and CI still run it", ""
    sha = content_sha(d, stage, task, git)
    if sha == read_text(sha_file(d, stage, task)).strip():
        return f"worktree unchanged since the last green gate run ({sha}): not run again", sha
    return "", sha


def _flake_line(c, res, names, why):
    """`base-flake: <failing test ids>` (the command when its output names none) plus WHY it is not the task's."""
    text = next((t for cmd, _rc, _s, t in res if cmd == c), "")
    ids = ", ".join(final_check.failing_ids(text)) or c
    return f"\n{BASE_FLAKE_PREFIX} {ids} (gate {names.get(c, c)}: {why})"


def _unseen_line(c, res, names):
    """-> the NOT CHECKED line of the cleared command C whose output may hide a new failure, "" when it may not."""
    why = gate_failures.unseen(next((t for cmd, _rc, _s, t in res if cmd == c), ""))
    return CLEARED_UNSEEN.format(name=names.get(c, c), why=why) if why else ""


def _gate_text(res, names, cleared, why, root, flaky=(), collisions=()):
    """The gate report plus one line per command cleared against the stage base, one per flaky command, one per collision rerun, and one per red command that was not cleared (and why)."""
    return (
        final_check.report(res, names)
        + "".join(
            f"\ngate {names.get(c, c)}: red on the stage base too ({root}), not counted against this task: {c}"
            + _flake_line(c, res, names, "red on the stage base too")
            + _unseen_line(c, res, names)
            for c in cleared
        )
        + "".join(_flake_line(c, res, names, "red once, green on an unchanged rerun in the job worktree; not counted against this task") for c in flaky)
        + "".join(_collision_line(f, ids, passed) for _c, f, ids, passed in collisions)
        + "".join(f"\ngate {names.get(c, c)}: not cleared against the stage base: {w}" for c, w in why.items())
    )


def _collision_line(f, ids, passed):
    """`collision: <file> passed on rerun, first run id <id>` when the alone rerun was green; else the failed rerun with every run id."""
    if passed:
        return f"\ncollision: {f} passed on rerun, first run id {ids[0]}"
    return f"\ncollision: {f} failed on every rerun; run ids {', '.join(ids)}"


def _brief_text(d, stage, task):
    """-> the task brief text ("" when there is none: no Heavy line, so the gate run is not heavy)."""
    return read_text(os.path.join(d, WORK_DIR, stage, f"{task}.md"))


def _gate_commands(cfg, d, stage, task, cwd):
    """-> (gate commands, ""), or ([], (verdict, text)) when the gates may not run for this task here."""
    if cwd is None:
        return [], (BLOCKED, "no job worktree for this task: the gates would run on the main checkout, so they were not run")
    cmds = final_check.commands(cfg, cwd)
    if not cmds:
        return [], (BLOCKED, "no `gates` in pipeline.json: nothing to run")
    outside = testrun.outside_writes(d, stage, task)  # a project without the test-run step is still guarded
    if outside:
        return [], testrun.outside_verdict(outside)
    return cmds, None


def _stamp_green(d, stage, task, text, sha):
    """Write the content hash of a green run, so an unchanged worktree is not run again."""
    if text.startswith("VERDICT: DONE") and sha:
        write_text(sha_file(d, stage, task), sha + "\n")


def _with_artifacts(verdict, out, cwd, d, stage, task, started, cfg):
    """-> OUT plus the last line GATE_ARTIFACT_LINE (the absolute artifact folder) when a non-DONE run kept files; a green run copies nothing. A copy error never changes the verdict."""
    if verdict == DONE:
        return out
    folder = gate_artifacts.collect(cwd, d, stage, task, started, cfg)
    return out + "\n" + GATE_ARTIFACT_LINE.format(folder) if folder else out


def _run_or_reuse(cfg, d, cwd, cmds, gates):
    """-> the `_run_gates` tuple for CMDS plus the set of reused commands. GATES(fresh commands) runs them;
    a command already green on the identical tree is not run again and reads as passed with a note."""
    reused = gate_record.passed_gates(cwd, cmds, cfg.get(TEST_ENV_KEY) or {}) if cfg.get(GATE_REUSE_KEY, True) else {}  # raw setting, as qrun records it
    res, cleared, why, flaky, collisions = gates([c for c in cmds if c not in reused])
    ran = iter(res)
    res = [(c, 0, 0.0, gate_record.skip_note(cwd, reused[c])) if c in reused else next(ran) for c in cmds]
    return res, cleared, why, flaky, collisions, set(reused)


def _tier_text(base_problem, tier_lines):
    """-> the skipped-tier lines as a text tail ('' when none); TIER_LINES() is not asked when the stage base itself has a problem (BASE_PROBLEM)."""
    if base_problem:
        return ""
    tiers = tier_lines()
    return "\n" + "\n".join(tiers) if tiers else ""


def _log_gates(metrics, res, reused, names, task, base_red, warn_s):
    """-> the slow-gate warnings. A reused command was not run: its record says skipped, so retro gate_stats keeps it out of the run times."""
    fresh = [r for r in res if r[0] not in reused]
    done = [r for r in res if r[0] in reused]
    return final_check.log_gate_cmds(metrics, GATE_KIND_TASK, fresh, names, task, base_red, warn_s) + final_check.log_gate_cmds(
        metrics, GATE_KIND_TASK, done, names, task, base_red, warn_s, skipped=True
    )


def run(stage, task, d, runner=None, git=gitx.try_out, run_id=None):
    """-> (verdict word, text). `runner` (final_check.run_group signature) and `git` are injectable for tests; `run_id` prefixes the run ids of the collision reruns (default: this process id)."""
    cfg = project(d)
    cwd = testrun.workdir(d, stage, task)
    cmds, refusal = _gate_commands(cfg, d, stage, task, cwd)
    if refusal:
        return refusal
    skip, sha = _skip_reason(cfg, d, stage, task, git)
    if skip:
        return DONE, skip
    started = time.time()  # the gate artifacts are the files written in the worktree from here on
    env = {**os.environ, **test_env(cfg, d)}
    root, watch = repo_dir(d, cfg), cfg.get("gate_watch") or []
    before = gatewatch.snapshot(root, watch)
    slots = testrun.slots_of(_brief_text(d, stage, task), cfg)
    # a heavy task gate holds its slots for the gate run only; a non-heavy one takes none (heavy_n 0 = no heavy cap, normal slot still held)
    with gate_slots.held(slots.normal if slots.heavy is not None else 0, heavy_n=slots.heavy, budget=slots.wait):
        res, cleared, why, flaky, collisions, reused = _run_or_reuse(
            cfg, d, cwd, cmds, lambda fresh: _run_gates(cfg, fresh, cwd, root, env, runner, stage, run_id or str(os.getpid()))
        )
    tier_text = _tier_text(_base_problem(cfg, root, stage, git or gitx.try_out), lambda: base_tier_lines(cfg, d, stage, root, cmds, env, runner, slots.wait))
    names = final_check.gate_names(cfg)
    metrics, base_red, warn_s = os.path.join(d, WORK_DIR, stage, METRICS_LOG), [*cleared, *flaky], cfg[GATE_TIME_WARN_KEY]
    slow = _log_gates(metrics, res, reused, names, task, base_red, warn_s)
    text = _gate_text(res, names, cleared, why, root, flaky, collisions) + tier_text
    green = text.startswith("VERDICT: DONE")
    _stamp_green(d, stage, task, text, sha)
    note = text.split("\n", 1)[1]
    extra = _extra(gatewatch.warning(cwd, before, gatewatch.snapshot(root, watch), git) if watch else "", green, env, cwd, git, test_env(cfg, d))
    verdict = BLOCKED if final_check.not_started(res) else (DONE if green else FAIL)  # a gate that did not start blocks the task: not red tests
    out = "\n".join(x for x in (note, *slow, extra) if x)  # slow: warnings only, the verdict is green or red as before
    return verdict, _with_artifacts(verdict, out, cwd, d, stage, task, started, cfg)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--stage", required=True)
    ap.add_argument("--task", required=True)
    ap.add_argument("--dir", default=".")
    a = ap.parse_args(argv)
    v, note = run(a.stage, a.task, os.path.abspath(a.dir))
    print(f"VERDICT: {v}\n{note}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
