#!/usr/bin/env python3
"""final_check: the stage's final verification by script, no model. Replaces the tester when the project sets `gates`.

    python3 -I /root/.claude/tools/audit/final_check.py --dir WORKSPACE --stage S
Runs, in the repo folder, every command of `checks` in `<workspace>/pipeline.json` (each as one shell command).
A gate may set `"parallel": "<group>"`: all commands of one group run concurrently (at most tool setting gate_group_max_workers at a time),
so a group must never share a build dir. Each command goes through qrun (tiny summary or failure excerpts). `test_env` is exported. All commands run
even after a failure so one report shows everything; a red command runs once more (`gate_flake_rerun`). A command that passed on this very tree is
not run again, and the report says so with the time of that run (gate_keep). Then the Test lines of every merged task of the
stage run once (each merge ran only those its files touch), except a line already green on this tree; not after a red gate, and not when nothing
changed since they were all green. `--gates-only` leaves them out, `--lines-only` runs nothing else: the step before landing.
`VERDICT: DONE` only when all pass, else
`VERDICT: FAIL` with the failing commands first. With `--ci NAME` (setting `final_gates` = "ci") the CI of the pushed stage branch of NAME gives the
verdict, and the commands run here only when CI gives none; the Test lines run here also when it is green."""

import argparse
import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # -I drops the script dir
from pipeline import gate_hide, gate_keep, gate_mode, gate_record, gate_timing, pipeline_moved
from pipeline.configuration import (
    DONE,
    EV_GATE_CMD,
    FAIL,
    GATE_FLAKE_RERUN_KEY,
    GATE_KIND_FULL,
    GATE_NOT_START_MARK,
    GATE_NOT_START_RC,
    GATE_PARALLEL_KEY,
    GATE_TIME_WARN_KEY,
    KILLED_EXITS,
    METRICS_LOG,
    WORK_DIR,
    ci_gate_env,
    final_gates_of,
    gates_of,
    merge_gates_of,
    project,
    repo_dir,
    test_env,
    tool_setting,
    workspace_of,
)
from pipeline.tool_entry import exit_code
from pipeline.util import TOOLS, append_jsonl, limit_env, script_limit_name, script_timeout, strip_qrun_prefix

from audit import merged_lines
from audit.gate_tail import gate_tail

QRUN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qrun.py")


def gates(cfg, merge=False, final=False):
    """-> the gates to run: `gates`, plus `gates_merge` when MERGE (the merge gate, the preflight and the final test; never a task's gates),
    plus `gates_final` when FINAL (the final test only)."""
    return [*gates_of(cfg), *(merge_gates_of(cfg) if merge else []), *(final_gates_of(cfg) if final else [])]


def commands(cfg, merge=False, final=False):
    """-> [shell command] from `gates`, then `gates_merge` when MERGE, then `gates_final` when FINAL."""
    return [g["cmd"] for g in gates(cfg, merge, final)]


def gate_names(cfg, merge=False, final=False):
    """-> {gate cmd: gate name}; empty without `gates`. MERGE adds the `gates_merge` ones, FINAL the `gates_final` ones."""
    return {g["cmd"]: g["name"] for g in gates(cfg, merge, final)}


def gate_groups(cfg, merge=False, final=False):
    """-> {cmd: parallel group}; only the gates that name a group."""
    return {g["cmd"]: g[GATE_PARALLEL_KEY] for g in gates(cfg, merge, final) if g.get(GATE_PARALLEL_KEY)}


def _timeout(workspace=None):
    """Seconds one command may run: env ORCH_SCRIPT_TIMEOUT, default SCRIPT_TIMEOUT_S (as qrun.py, which kills its process group at that
    limit; the +60 s limit here is the backstop for qrun itself)."""
    return script_timeout(workspace=workspace)


def run_group(cmd, **kw):
    """subprocess.run in its own session; on timeout the whole process group is killed, not only the child."""
    timeout = kw.pop("timeout", None)
    kw.pop("capture_output", None)
    kw.pop("text", None)
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True, **kw) as p:
        try:
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                p.kill()
            p.communicate()
            raise
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def run_gate(cmd, **kw):
    """run_group for a gate command, which runs code of the project: the sign-in folders of the host are hidden, and its output is masked (gate_hide)."""
    try:
        done = run_group(gate_hide.words(cmd, kw.get("cwd"), kw.get("env")), **kw)
    except subprocess.TimeoutExpired as e:
        e.cmd = cmd  # the error names the command of the gate
        raise
    return subprocess.CompletedProcess(cmd, done.returncode, gate_hide.masked(done.stdout), gate_hide.masked(done.stderr))


def _fetch_failed(rc, text):
    """True when a red gate's output shows a network/db fetch failure (cargo-audit advisory-db), not a real finding."""
    from pipeline.configuration import FETCH_FAIL_MARKS

    return rc != 0 and any(m in text for m in FETCH_FAIL_MARKS)


_active_lock = threading.Lock()
_active = 0  # gate commands running now (all threads)
_concurrent: dict[str, int] = {}  # cmd -> _active when that cmd started; log_gate_cmds consumes it


def _run_one(c, repo, env, runner, workspace=None):
    """-> (cmd, rc, secs, text); a red run caused by a fetch failure is retried FETCH_RETRIES times, then labelled FETCH_FAIL_LINE."""
    from pipeline.configuration import FETCH_FAIL_LINE, FETCH_RETRIES

    me: Any = sys.modules[__name__]  # write the module attribute, no `global` (PLW0603)
    with _active_lock:
        me._active += 1
        _concurrent[c] = me._active
    try:
        res = _run_once(c, repo, env, runner, workspace)
        for _ in range(FETCH_RETRIES):
            if not _fetch_failed(res[1], res[3]):
                return res
            res = _run_once(c, repo, env, runner, workspace)
        if _fetch_failed(res[1], res[3]):
            res = (*res[:3], f"{FETCH_FAIL_LINE}\n{res[3]}")
        return res
    finally:
        with _active_lock:
            me._active -= 1


def _run_once(c, repo, env, runner, workspace=None):
    t0 = time.time()
    shell_cmd = strip_qrun_prefix(c)  # the run is already under qrun: a second cs-qrun would not be found
    if missing := pipeline_moved.missing_scripts(shell_cmd, repo, TOOLS):  # the pipeline script is gone: nothing to run
        return (c, GATE_NOT_START_RC, 0, f"{GATE_NOT_START_MARK}: missing script {', '.join(missing)}")
    env = {**limit_env(workspace), **env}  # the run's folder may hold no pipeline.json
    try:
        r = runner(
            [sys.executable, "-I", QRUN, "--", "sh", "-c", shell_cmd], cwd=repo, env=env, capture_output=True, text=True, timeout=_timeout(workspace) + 60
        )
        rc, text = r.returncode, (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        rc, text = 124, f"timed out after {_timeout(workspace):g}s ({script_limit_name()})"
    except OSError as e:
        rc, text = GATE_NOT_START_RC, f"{GATE_NOT_START_MARK}: cannot run: {e}"
    return (c, rc, round(time.time() - t0), text)


def not_started(results) -> bool:
    """-> True when RESULTS has a red result and every red result is a gate that did not start (rc GATE_NOT_START_RC, text starting with
    GATE_NOT_START_MARK): an infrastructure block, no test failure."""
    red = [(rc, text) for _, rc, _, text in results if rc]
    return bool(red) and all(rc == GATE_NOT_START_RC and text.startswith(GATE_NOT_START_MARK) for rc, text in red)


def run_all(cmds, repo, env, runner=run_gate, groups=None, workspace=None):
    """-> [(cmd, returncode, seconds, qrun text)] in config order. Every command runs, red or not, so the report lists all reds together (`report`
    names the gates). Commands in the same GROUPS ({cmd: group}) entry run concurrently; output is collected per command, so results stay deterministic.
    WORKSPACE: the project folder whose limits hold; None = the settings of the cwd, and the group size of the workspace REPO is in."""
    out: list[tuple[int, tuple]] = []  # (config index, result)
    most = tool_setting("GATE_GROUP_MAX_WORKERS", workspace or workspace_of(repo))
    for unit in gate_keep.units(cmds, groups or {}):
        if len(unit) == 1:
            res = [_run_one(cmds[unit[0]], repo, env, runner, workspace)]
        else:
            with ThreadPoolExecutor(max_workers=min(len(unit), most)) as pool:
                res = list(pool.map(lambda i: _run_one(cmds[i], repo, env, runner, workspace), unit))
        out.extend(zip(unit, res, strict=True))
    return [r for _, r in sorted(out, key=lambda x: x[0])]


def log_red_step(a_dir, stage, kind, name) -> None:
    """One `gate_cmd` record, rc 1 and 0 seconds, for a red step that ran no gate command: NAME is its gate name (`test lines`, `ci drift`, `ci`).
    Its `step` key keeps it out of the gate run times (retro gate_stats)."""
    log_gate_cmds(os.path.join(a_dir, WORK_DIR, stage, METRICS_LOG), kind, [(name, 1, 0, "")], {}, marks={name: {"step": True}})


def marks_of(flaky=(), task_red=None) -> dict[str, dict]:
    """-> {cmd: record keys} for log_gate_cmds: `flaky` (red once, green on its rerun) and TASK_RED ({cmd: bool}: red on a task tree too,
    task_tree.red_on_tasks)."""
    marks: dict[str, dict] = {c: {"flaky": True} for c in flaky}
    for cmd, red in (task_red or {}).items():
        marks.setdefault(cmd, {})["task_red"] = red
    return marks


def log_gate_cmds(path, kind, results, names, task="", marks=None, limits=None, skipped=False):
    """Append one `gate_cmd` metrics record per command of RESULTS ([(cmd, rc, seconds, text)]) to the metrics file PATH: KIND (`task`, `merge` or `full`), the
    gate name, exit code, seconds, the gate time level (unit, merge or full), the gate `mode`, `concurrent` (gate commands running at once when the command
    started, 1 when it ran alone or never ran here), `skipped` (SKIPPED: the command was not run), and the keys MARKS ({cmd: keys}, see marks_of) of
    its record: `flaky` when the command was red once and green on its rerun (its `rc` is then 0), `task_red` when it is red on a task tree too.
    Returns the gate time warning lines of the runs over their LIMITS (gate_time_warn_s;
    none when LIMITS is None); the exit codes never change. A failed write is ignored: a metric never stops a gate."""
    level = gate_timing.LEVEL_OF_KIND.get(kind, gate_timing.LEVEL_MERGE)
    warns = []
    with contextlib.suppress(OSError):
        for cmd, rc, secs, _text in results:
            rec = {
                "ev": EV_GATE_CMD,
                "ts": time.time(),
                "kind": kind,
                "task": task,
                "gate": names.get(cmd, cmd),
                "rc": rc,
                "seconds": round(secs, 1),
                "level": level,
                "mode": gate_mode.mode_of(cmd),
                "concurrent": _concurrent.pop(cmd, 1),
                "skipped": skipped,
            }
            if rc is None:
                del rec["rc"]
            rec.update((marks or {}).get(cmd, {}))
            append_jsonl(path, rec)
            if limits is not None and (w := gate_timing.warn(level, secs, limits)):
                warns.append(f"{names.get(cmd, cmd)}: {w}")
    return warns


def log_not_run(path, kind, plan, task="") -> None:
    """One `gate_cmd` record (0 seconds, `skipped`) per command of the gate_keep.Plan PLAN that does not run, with the reason in `why` and, for a kept result,
    rc 0 and the time and the seconds of the run that passed. A contained one has no rc: the check that contains it may still be red."""
    log_gate_cmds(path, kind, [(c, 0 if c in plan.kept else None, 0, "") for c in plan.not_run], plan.names, task, marks=plan.marks(), skipped=True)


WARN_BAD_RC = (124, 127, *KILLED_EXITS)  # timeout, cannot run, killed (the memory limit): never a warning, never rerun
FLAKY_LINE = "gate {name}: flaky, red once and green on an unchanged rerun, not counted: {cmd}"
TREE_CHANGED_NOTE = "green on the rerun, but files changed since the first run: still red"


def _second_result(first, second, repo, before):
    """-> the result that counts of a command's runs FIRST and SECOND: SECOND, but FIRST with a note when red turned green on other files than BEFORE."""
    if first[1] and not second[1] and (before is None or gate_record.tree_state(repo) != before):
        return (*first[:3], f"{first[3]}\n{TREE_CHANGED_NOTE}")
    return second


def rerun_red(results, repo, env, before, groups=None, runner=run_gate):
    """-> (results, flaky commands). Each red command runs once more in REPO, unchanged; a timeout or `cannot run` (WARN_BAD_RC) never does. Green then is
    a flake, and every gate after it runs again too: its first run may have read what the red run left behind. The last run of a command counts, with its
    seconds. A green rerun is no proof, and the command stays red, when the files are not as in BEFORE (gate_record.tree_state)."""
    last = list(results)
    flaky: list[str] = []
    for unit in gate_keep.units([r[0] for r in results], groups or {}):
        again = [i for i in unit if last[i][1] not in WARN_BAD_RC and (last[i][1] or flaky)]  # the red ones, and after a flake the green ones too
        new = run_all([last[i][0] for i in again], repo, env, runner=runner, groups=groups) if again else []
        for i, second in zip(again, new, strict=True):
            was_red, last[i] = last[i][1], _second_result(last[i], second, repo, before)
            if was_red and not last[i][1]:
                flaky.append(last[i][0])
    return last, flaky


def run_gates(cfg, cmds, repo, env, groups=None, runner=run_gate):
    """-> (results, flaky commands) of the gate commands CMDS in REPO: run_all, then rerun_red unless the project turned `gate_flake_rerun` off.
    The exit codes alone decide."""
    if not cfg.get(GATE_FLAKE_RERUN_KEY, True):
        return run_all(cmds, repo, env, runner=runner, groups=groups), []
    before = gate_record.tree_state(repo)
    return rerun_red(run_all(cmds, repo, env, runner=runner, groups=groups), repo, env, before, groups=groups, runner=runner)


def flaky_lines(flaky, names) -> list[str]:
    """-> one FLAKY_LINE per command of FLAKY; NAMES = {cmd: gate name}."""
    return [FLAKY_LINE.format(name=names.get(c, c), cmd=c) for c in flaky]


def _result_line(c, rc, secs, text, gates):
    """One report block for a command: a failing gate shows its output tail, any other failure its head, a pass only its name."""
    if rc and c in gates:
        return f"gate {gates[c]}: FAILED ({secs}s) {c}\n" + "\n".join("  " + line for line in gate_tail(text, 25).splitlines())
    head = "\n" + "\n".join("  " + line for line in text.splitlines()[:25]) if rc else ""
    return f"{'FAIL' if rc else 'ok'} ({secs}s) {c}" + head


def report(results, gates=None):
    """VERDICT text. A failing gate (GATES = {cmd: name}) is reported as `gate <name>: FAILED` with the output tail."""
    gates = gates or {}
    bad = [r for r in results if r[1] != 0]
    head = (
        ["VERDICT: BLOCKED", f"{GATE_NOT_START_MARK}: the gate did not run, fix the pipeline and relaunch"]
        if not_started(results)
        else [f"VERDICT: {'FAIL' if bad else 'DONE'}"]
    )
    lines = [*head, f"{len(results) - len(bad)} of {len(results)} commands passed"] if results else head  # none ran: the caller says why
    lines += [_result_line(c, rc, secs, text, gates) for c, rc, secs, text in bad + [r for r in results if r[1] == 0]]
    return "\n".join(lines)


def final_env(cfg, workspace, repo) -> dict:
    """-> the env of every final-gate command: the host env and test_env, with PATH = the CI-like PATH of REPO (ci_gate_path), as the pr-ready cov gate runs."""
    return {**os.environ, **test_env(cfg, workspace), **ci_gate_env(repo)}


def _ci_answer(a) -> tuple[str, str]:
    """-> (verdict, text) of CI for `--ci`; the verdict is "" when CI gave none, or was not asked (then no text either)."""
    if not a.ci:
        return "", ""
    from pipeline import ci_final  # the PR modules load only for a run that reads CI

    return ci_final.read(a.dir, a.stage, a.ci)


def _run_final_gates(a, cfg, repo) -> tuple[list[tuple], list[str]]:
    """-> (results, notes) of the final gate commands, logged for the stage. A kept result counts only from this very checkout and with the CI-like PATH
    of final_env: a check may be green at the merge and red without the programs that CI lacks. The notes start with the checks that did not run now
    and when each passed."""
    env = final_env(cfg, a.dir, repo)
    plan = gate_keep.plan(cfg, gates(cfg, merge=True, final=True), repo, path=env["PATH"], here=True)
    names = plan.names
    run = gate_keep.begin(cfg, plan, repo, GATE_KIND_FULL, env)
    if a.stage:
        env = run.env  # qrun records the run as a full gate run (gate_timing: full limit)
    results, flaky = run_gates(cfg, plan.run, repo, env, groups=plan.groups)
    if a.stage:
        run.finish(results)
    if a.stage:
        log = os.path.join(a.dir, WORK_DIR, a.stage, METRICS_LOG)
        log_not_run(log, GATE_KIND_FULL, plan)
        for w in log_gate_cmds(log, GATE_KIND_FULL, results, names, marks=marks_of(flaky), limits=cfg[GATE_TIME_WARN_KEY]):
            print(w, file=sys.stderr)  # a slow gate is a warning line; the report and the exit code stay as they are
    return results, [*plan.lines(repo), *flaky_lines(flaky, names), *filter(None, (gate_hide.note(repo),))]


def _lines(a, cfg, repo) -> tuple[list[tuple], list[str]]:
    """merged_lines.run of the stage; nothing with --gates-only. A red result with a stage is logged as one `test lines` step."""
    if a.gates_only:
        return [], []
    results, notes = merged_lines.run(a.dir, a.stage, cfg, repo)
    if a.stage and any(rc for _c, rc, _s, _t in results):
        log_red_step(a.dir, a.stage, GATE_KIND_FULL, "test lines")
    return results, notes


def _log_ci_red(a, verdict) -> None:
    """A FAIL of the CI answer with a stage is logged as one `ci` step; other verdicts log nothing."""
    if a.stage and verdict == FAIL:
        log_red_step(a.dir, a.stage, GATE_KIND_FULL, "ci")


def _verify(a) -> str:
    """The final verification of `main`. -> the report. Raises ConfigError or RuntimeError when a setting or a record of the pipeline is unusable."""
    verdict, ci_text = _ci_answer(a)
    if verdict and verdict != DONE:
        _log_ci_red(a, verdict)
        return f"VERDICT: {verdict}\n{ci_text}"
    cfg = project(a.dir)
    repo = repo_dir(a.dir, cfg)
    if verdict or a.lines_only:  # CI ran the gates, not the Test lines
        results, notes = _lines(a, cfg, repo)
        head = report(results) if results else f"VERDICT: {DONE}"
        notes = [*notes, *filter(None, (gate_hide.note(repo) if results else "",))]
        return "\n".join([head, *([ci_text] if ci_text else []), *notes])
    cmds = commands(cfg, merge=True, final=True)
    if not cmds and ci_text:  # there is no code to fix: the lead must see why CI gave no answer
        return f"VERDICT: BLOCKED\n{ci_text}, and pipeline.json has no gates to run here"
    if not cmds:
        return "VERDICT: FAIL\nno `checks` in pipeline.json: nothing to run"
    results, notes = _run_final_gates(a, cfg, repo)
    if any(rc for _c, rc, _s, _t in results):  # they run on the fixed code, in the step before landing at the latest
        notes = [*notes, "Test lines of the merged tasks: not run, a gate is red"] if a.stage else notes
    else:
        lines, more = _lines(a, cfg, repo)
        results, notes = [*results, *lines], [*notes, *more]
    return "\n".join([report(results, gate_names(cfg, merge=True, final=True)), *([f"{ci_text}: the gates ran here"] if ci_text else []), *notes])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".")
    ap.add_argument("--stage", default="")
    ap.add_argument("--ci", default="", metavar="NAME", help="read the CI of the stage branch of NAME (feature or stage) first")
    ap.add_argument("--base-head", help=argparse.SUPPRESS)  # ignored: a driver started before this option went still sends it; drop after one release
    part = ap.add_mutually_exclusive_group()
    part.add_argument("--gates-only", action="store_true", help="leave out the Test lines of the merged tasks")
    part.add_argument("--lines-only", action="store_true", help="run only the Test lines of the merged tasks")
    a = ap.parse_args(argv)
    try:
        print(_verify(a))
    except (ValueError, RuntimeError) as err:
        print(f"VERDICT: BLOCKED\n{err}")
    return 0


if __name__ == "__main__":
    sys.exit(exit_code("final_check", main, verdict=True))
