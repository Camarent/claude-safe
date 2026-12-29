#!/usr/bin/env python3
"""final_check: the stage's final verification by script, no model. Replaces the tester when the project sets `gates`.

    python3 -I /root/.claude/tools/audit/final_check.py --dir WORKSPACE --stage S
Runs, in the repo folder, every command of `gates` in `<workspace>/pipeline.json` (each as one shell command) and then every `each` check:
`"each": [{"glob": "workspace/*/course.json", "cmd": "my-validator {dir} --strict"}]` runs `cmd` once per match, `{dir}` = the match's folder.
A gate or `each` entry may set `"parallel": "<group>"`: all commands of one group run concurrently (at most GATE_GROUP_MAX_WORKERS at a time),
so a group must never share a build dir. Each command goes through qrun (tiny summary or failure excerpts). `test_env` is exported. All commands run
even after a failure so one report shows everything; `VERDICT: DONE` only when all pass, else `VERDICT: FAIL` with the failing commands first."""

import argparse
import contextlib
import glob
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # -I drops the script dir
from pipeline import gate_mode, gate_timing, gitx, pipeline_moved
from pipeline.configuration import (
    CLEAR_WHY_BAD_RC,
    CLEAR_WHY_GREEN,
    CLEAR_WHY_NO_CMD,
    ENV_GATE_KIND,
    EV_GATE_CMD,
    FAIL_ID_RES,
    FAIL_IDS_SHOWN,
    GATE_GROUP_MAX_WORKERS,
    GATE_KIND_FULL,
    GATE_NOT_START_MARK,
    GATE_NOT_START_RC,
    GATE_PARALLEL_KEY,
    GATE_TIME_GROWTH_KEY,
    GATE_TIME_WARN_KEY,
    METRICS_LOG,
    QRUN_CUT_MARK,
    QRUN_FAIL_HEAD_RE,
    WORK_DIR,
    ConfigError,
    ci_gate_env,
    each_of,
    final_gates_of,
    gates_of,
    merge_gates_of,
    project,
    repo_dir,
    test_env,
)
from pipeline.util import TOOLS, append_jsonl, limit_env, script_timeout, strip_qrun_prefix

from audit.gate_tail import gate_tail

QRUN = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "qrun.py")


def _gates(cfg, merge, final=False):
    """-> the gates to run: `gates`, plus `gates_merge` when MERGE (the merge gate, the preflight and the final test; never a task's gates),
    plus `gates_final` when FINAL (the final test only)."""
    return [*gates_of(cfg), *(merge_gates_of(cfg) if merge else []), *(final_gates_of(cfg) if final else [])]


def commands(cfg, repo, merge=False, final=False):
    """-> [shell command] from `gates`, then `gates_merge` when MERGE, then `gates_final` when FINAL, then `each`."""
    return [g["cmd"] for g in _gates(cfg, merge, final)] + [c for c, _ in _each_cmds(cfg, repo)]


def _each_cmds(cfg, repo):
    """-> [(expanded `each` command, group or None)] in config order."""
    out: list[tuple] = []
    for e in each_of(cfg):
        out.extend(
            (e["cmd"].replace("{dir}", shlex.quote(os.path.relpath(os.path.dirname(hit), repo))), e.get(GATE_PARALLEL_KEY))
            for hit in sorted(glob.glob(os.path.join(repo, e["glob"])))
        )
    return out


def gate_names(cfg, merge=False, final=False):
    """-> {gate cmd: gate name}; empty without `gates`. MERGE adds the `gates_merge` ones, FINAL the `gates_final` ones."""
    return {g["cmd"]: g["name"] for g in _gates(cfg, merge, final)}


def gate_groups(cfg, repo=None, merge=False, final=False):
    """-> {cmd: parallel group}; only gates (and, with REPO, the `each` commands expanded in it) that name a group. A repeated command keeps its first group."""
    groups = {g["cmd"]: g[GATE_PARALLEL_KEY] for g in _gates(cfg, merge, final) if g.get(GATE_PARALLEL_KEY)}
    if repo is not None:
        for c, grp in _each_cmds(cfg, repo):
            if grp:
                groups.setdefault(c, grp)
    return groups


def _timeout():
    """Seconds one command may run: env ORCH_SCRIPT_TIMEOUT, default SCRIPT_TIMEOUT_S (as qrun.py, which kills its process group at that
    limit; the +60 s limit here is the backstop for qrun itself)."""
    return script_timeout()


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


def _fetch_failed(rc, text):
    """True when a red gate's output shows a network/db fetch failure (cargo-audit advisory-db), not a real finding."""
    from pipeline.configuration import FETCH_FAIL_MARKS

    return rc != 0 and any(m in text for m in FETCH_FAIL_MARKS)


_active_lock = threading.Lock()
_active = 0  # gate commands running now (all threads)
_concurrent: dict[str, int] = {}  # cmd -> _active when that cmd started; log_gate_cmds consumes it


def _run_one(c, repo, env, runner):
    """-> (cmd, rc, secs, text); a red run caused by a fetch failure is retried FETCH_RETRIES times, then labelled FETCH_FAIL_LINE."""
    from pipeline.configuration import FETCH_FAIL_LINE, FETCH_RETRIES

    me: Any = sys.modules[__name__]  # write the module attribute, no `global` (PLW0603)
    with _active_lock:
        me._active += 1
        _concurrent[c] = me._active
    try:
        res = _run_once(c, repo, env, runner)
        for _ in range(FETCH_RETRIES):
            if not _fetch_failed(res[1], res[3]):
                return res
            res = _run_once(c, repo, env, runner)
        if _fetch_failed(res[1], res[3]):
            res = (*res[:3], f"{FETCH_FAIL_LINE}\n{res[3]}")
        return res
    finally:
        with _active_lock:
            me._active -= 1


def _run_once(c, repo, env, runner):
    t0 = time.time()
    shell_cmd = strip_qrun_prefix(c)  # the run is already under qrun: a second cs-qrun would not be found
    if missing := pipeline_moved.missing_scripts(shell_cmd, repo, TOOLS):  # the pipeline script is gone: nothing to run
        return (c, GATE_NOT_START_RC, 0, f"{GATE_NOT_START_MARK}: missing script {', '.join(missing)}")
    env = {**limit_env(), **env}  # the run's folder may hold no pipeline.json
    try:
        r = runner([sys.executable, "-I", QRUN, "--", "sh", "-c", shell_cmd], cwd=repo, env=env, capture_output=True, text=True, timeout=_timeout() + 60)
        rc, text = r.returncode, (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        rc, text = 124, f"timed out after {_timeout():g}s (ORCH_SCRIPT_TIMEOUT)"
    except OSError as e:
        rc, text = GATE_NOT_START_RC, f"{GATE_NOT_START_MARK}: cannot run: {e}"
    return (c, rc, round(time.time() - t0), text)


def not_started(results) -> bool:
    """-> True when RESULTS has a red result and every red result is a gate that did not start (rc GATE_NOT_START_RC, text starting with
    GATE_NOT_START_MARK): an infrastructure block, no test failure."""
    red = [(rc, text) for _, rc, _, text in results if rc]
    return bool(red) and all(rc == GATE_NOT_START_RC and text.startswith(GATE_NOT_START_MARK) for rc, text in red)


def _units(cmds, groups):
    """-> [[index]] in config order; commands of one group run together at the position of the group's first member."""
    units: list[list[int]] = []
    at: dict[str, int] = {}
    for i, c in enumerate(cmds):
        g = groups.get(c)
        if g and g in at:
            units[at[g]].append(i)
            continue
        if g:
            at[g] = len(units)
        units.append([i])
    return units


def run_all(cmds, repo, env, runner=run_group, groups=None):
    """-> [(cmd, returncode, seconds, qrun text)] in config order. Every command runs, red or not, so the report lists all reds together (`report`
    names the gates). Commands in the same GROUPS ({cmd: group}) entry run concurrently; output is collected per command, so results stay deterministic."""
    out: list[tuple[int, tuple]] = []  # (config index, result)
    for unit in _units(cmds, groups or {}):
        if len(unit) == 1:
            res = [_run_one(cmds[unit[0]], repo, env, runner)]
        else:
            with ThreadPoolExecutor(max_workers=min(len(unit), GATE_GROUP_MAX_WORKERS)) as pool:
                res = list(pool.map(lambda i: _run_one(cmds[i], repo, env, runner), unit))
        out.extend(zip(unit, res, strict=True))
    return [r for _, r in sorted(out, key=lambda x: x[0])]


def log_gate_cmds(path, kind, results, names, task="", base_red=(), limits=None, skipped=False):
    """Append one `gate_cmd` metrics record per command of RESULTS ([(cmd, rc, seconds, text)]) to the metrics file PATH: KIND (`task`, `merge` or `full`), the
    gate name, exit code, seconds, the gate time level (unit, merge or full), the gate `mode`, `concurrent` (gate commands running at once when the command
    started, 1 when it ran alone or never ran here), `skipped` (SKIPPED: the command was not run), and `base_red` when the command was red on the stage base
    too (its `rc` is then 0: it was cleared, not the task's failure). Returns the gate time warning lines of the runs over their LIMITS (gate_time_warn_s;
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
            append_jsonl(path, {**rec, "base_red": True} if cmd in base_red else rec)
            if limits is not None and (w := gate_timing.warn(level, secs, limits)):
                warns.append(f"{names.get(cmd, cmd)}: {w}")
    return warns


WARN_MARKER = r"(?i)\bwarn(ing)?s?\b"
WARN_BAD_RC = (124, 127)  # timeout, cannot run: never a warning
BASE_RED_MARK = "red on base"  # a gate red on the stage base too: the failure must be fixed or backlogged


def _warn_rule(stage, e):
    """-> (gate name, {"marker", "exit"}) of one gate_warn_ok entry; ConfigError on a bad type."""
    d = {"name": e} if isinstance(e, str) else e
    codes = d.get("exit", []) if isinstance(d, dict) else None
    if not isinstance(d, dict) or not isinstance(d.get("name"), str) or not isinstance(codes, list) or not all(type(x) is int for x in codes):
        raise ConfigError(f"pipeline.json: gate_warn_ok[{stage!r}]: entries are a gate name or {{name, marker, exit: [int]}}")
    marker = d.get("marker", WARN_MARKER)
    if not isinstance(marker, str):
        raise ConfigError("pipeline.json: gate_warn_ok `marker` must be a string")
    try:
        re.compile(marker)
    except re.error as err:
        raise ConfigError(f"pipeline.json: gate_warn_ok `marker` is not a regex: {err}") from err
    return d["name"], {"marker": marker, "exit": codes}


def warn_ok_rules(cfg, stage):
    """-> ({gate name: {"marker": regex, "exit": [int]}}, [note]) for STAGE from pipeline.json `gate_warn_ok` = {stage: [name | {"name", "marker", "exit"}]}.
    For a gate that exits non-zero on warnings (a `--strict` validator) when the stage itself adds the rule that warns. The key "*" is
    refused (noted, ignored): a gate must be listed per stage. Types are checked here once; a bad entry raises ConfigError."""
    raw = cfg.get("gate_warn_ok") or {}
    if not isinstance(raw, dict):
        raise ConfigError("pipeline.json: `gate_warn_ok` must be an object {stage: [gate]}")
    notes = ['gate_warn_ok key "*" ignored: list the gate under each stage'] if "*" in raw else []
    entries = raw.get(stage) or []
    if not isinstance(entries, list):
        raise ConfigError(f"pipeline.json: gate_warn_ok[{stage!r}] must be a list")
    rules = dict(_warn_rule(stage, e) for e in entries)
    return rules, notes


def _is_warning(rc, text, rule):
    if rc <= 0 or rc in WARN_BAD_RC:
        return False
    return rc in rule["exit"] or bool(re.search(rule["marker"], text))


def accept_warnings(results, names, rules):
    """-> (results with the gates accepted as plain warnings turned green, [(gate name, output tail)]).
    NAMES = gate names in the order of the first results (gates come first in config order, so two gates may share a cmd)."""
    out, accepted = [], []
    for i, (c, rc, secs, text) in enumerate(results):
        name = names[i] if i < len(names) else None
        ok = name in rules and _is_warning(rc, text, rules[name])
        if ok:
            accepted.append((name, "\n".join(text.splitlines()[-25:])))
        out.append((c, 0 if ok else rc, secs, text))
    return out, accepted


def _base_red(results, base_cmds):
    """-> the red commands that may be cleared against the base: really ran (not WARN_BAD_RC) and, when BASE_CMDS is given, one the base has too."""
    return [c for c, rc, _s, _t in results if rc != 0 and rc not in WARN_BAD_RC and (base_cmds is None or c in base_cmds)]


def _run_ids(text):
    """-> the failing test ids of one qrun output, or None when the output is cut (QRUN_CUT_MARK) and the full log its head line names cannot be read."""
    if QRUN_CUT_MARK not in text:
        return failing_test_ids(text)
    head = re.search(QRUN_FAIL_HEAD_RE, text)
    if not head:
        return None
    try:
        with open(head.group(1), encoding="utf-8", errors="replace") as fh:
            return failing_test_ids(fh.read())
    except OSError:
        return None


def _same_failures(job_text, base_text):
    """-> True when the job run fails only tests the base run fails too.
    Both runs must name test ids or both must name none: a job naming ids the base does not, or a base naming ids the job does not, is not cleared.
    A cut output is read from its full log (_run_ids); an output whose full log is unreadable is never cleared."""
    job, base = _run_ids(job_text), _run_ids(base_text)
    if job is None or base is None:
        return False
    return bool(job) == bool(base) and set(job) <= set(base)


def clear_base_red(results, repo, env, groups=None, runner=run_group, base_cmds=None):
    """-> (results with every red command that is also red on REPO (the stage base) and fails only the tests the base fails too (_same_failures) turned green,
    [those commands]). Only the red commands run again, there: a red the base already has is not the task's doing. Only a command the base has too
    (BASE_CMDS, e.g. an `each` command for a folder the task added is not) and that really ran (not a timeout or `cannot run`, WARN_BAD_RC, on either side)
    is cleared. A command with no test ids on either side counts as the base's; with test ids, the job's failing ids must all be failing ids of the base."""
    red = _base_red(results, base_cmds)
    if not red:
        return results, []
    job_text = {c: t for c, _rc, _s, t in results}
    again = run_all(red, repo, env, runner=runner, groups=groups)
    same = {c for c, rc, _s, t in again if rc != 0 and rc not in WARN_BAD_RC and _same_failures(job_text[c], t)}
    return [(c, 0 if c in same else rc, secs, text) for c, rc, secs, text in results], [c for c in red if c in same]


@contextlib.contextmanager
def base_tree(repo, head):
    """-> a temp worktree checked out at HEAD of REPO (the base a red final command is compared with), removed on exit."""
    path = tempfile.mkdtemp(prefix="finalcheck-base-")
    os.rmdir(path)  # git worktree add wants a missing folder
    gitx.out(repo, "worktree", "add", "--detach", path, head)
    try:
        yield path
    finally:
        gitx.out(repo, "worktree", "remove", "--force", path, check=False)
        shutil.rmtree(path, ignore_errors=True)
        gitx.out(repo, "worktree", "prune", check=False)


def run_final(cfg, repo, env, base=None, runner=run_group):
    """-> (results, base_red) of the final check: every command of `gates`, `gates_merge`, `gates_final` and `each` run in REPO. Results
    keep every red command red. With BASE (a base tree, e.g. base_tree at the stage base head), BASE_RED is the list of red commands that are
    red in BASE too (clear_base_red over the base's full command list, every tier included): reported `red on base` (base_red_lines) and logged
    with the base_red metric; they still block."""
    cmds = commands(cfg, repo, merge=True, final=True)
    res = run_all(cmds, repo, env, groups=gate_groups(cfg, repo, merge=True, final=True), runner=runner)
    base_red = []
    if base is not None:
        base_cmds = set(commands(cfg, base, merge=True, final=True))
        _cleared_results, base_red = clear_base_red(res, base, env, groups=gate_groups(cfg, base, merge=True, final=True), base_cmds=base_cmds, runner=runner)
    return res, base_red


def validate_growth(cfg, gates):
    """Raises ConfigError when `gate_time_growth` has a bad shape, before any gate runs: it is an object, `baseline_s` an object whose names
    are gates of GATES (gate name -> gate names of gate_names) and whose values are positive numbers, `max_pct` a number when set. GATES = {cmd: name}."""
    growth = cfg[GATE_TIME_GROWTH_KEY]
    if not isinstance(growth, dict):
        raise ConfigError(f"pipeline.json: `{GATE_TIME_GROWTH_KEY}` must be an object, got {growth!r}")
    baseline = growth.get("baseline_s", {})
    if not isinstance(baseline, dict):
        raise ConfigError(f"pipeline.json: `{GATE_TIME_GROWTH_KEY}.baseline_s` must be an object {{gate: seconds}}, got {baseline!r}")
    if "max_pct" in growth and type(growth["max_pct"]) not in (int, float):
        raise ConfigError(f"pipeline.json: `{GATE_TIME_GROWTH_KEY}.max_pct` must be a number, got {growth['max_pct']!r}")
    known = set(gates.values())
    unknown = sorted(name for name in baseline if name not in known)
    if unknown:
        raise ConfigError(f"pipeline.json: `{GATE_TIME_GROWTH_KEY}.baseline_s` names no gate: {', '.join(unknown)}")
    for name, seconds in baseline.items():
        if type(seconds) not in (int, float) or seconds <= 0:
            raise ConfigError(f"pipeline.json: `{GATE_TIME_GROWTH_KEY}.baseline_s.{name}` must be a positive number of seconds, got {seconds!r}")


def growth_check(cfg, results, gates):
    """-> (results, lines): with every command green (a red run's time means nothing), each gate over its gate_time_growth baseline
    turned red (rc 1, its growth line as the text); lines = the growth lines of the gates still within their baseline. GATES = {cmd: name}.
    Results unchanged when no baseline is set."""
    growth = cfg[GATE_TIME_GROWTH_KEY]
    baseline = growth.get("baseline_s") or {}
    if not baseline or any(rc for _c, rc, _s, _t in results):
        return results, []
    secs = {gates.get(c, c): s for c, _rc, s, _t in results}
    where = {gates.get(c, c): c for c, *_rest in results}
    out, within = list(results), []
    for name, (line, over) in zip(baseline, gate_timing.growth_lines(secs, growth), strict=True):  # growth_lines: one line per baseline, in its order
        if over:
            out = [(c, 1, s, line) if c == where[name] else (c, rc, s, t) for c, rc, s, t in out]
        else:
            within.append(line)
    return out, within


def base_red_lines(cleared, gates=None, base=""):
    """One `gate <name>: red on base` line per command red on the stage base too (BASE_RED_MARK):
    the failure must be fixed in this batch or marked with a backlog entry."""
    gates = gates or {}
    return [f"gate {gates.get(c, c)}: {BASE_RED_MARK} ({base}): {c}; fix it in this batch or mark it with a backlog entry" for c in cleared]


def failing_test_ids(text):
    """-> every failing test id a gate's output names (FAIL_ID_RES), in order, unique, not cut to FAIL_IDS_SHOWN. qrun's head line is no id."""
    body = re.sub(QRUN_FAIL_HEAD_RE, "", text)
    return list(dict.fromkeys(m for rx in FAIL_ID_RES for m in re.findall(rx, body)))


def failing_ids(text):
    """-> the failing test ids a gate's output names (FAIL_ID_RES), in order, unique, at most FAIL_IDS_SHOWN."""
    return failing_test_ids(text)[:FAIL_IDS_SHOWN]


def rerun_red(results, repo, env, groups=None, runner=run_group):
    """-> (results with every red command that is green on a second, unchanged run in REPO turned green, {flaky command: failing test ids
    of its first run}). Each red command runs once more; a timeout or `cannot run` (WARN_BAD_RC) is never rerun."""
    red = [c for c, rc, _s, _t in results if rc != 0 and rc not in WARN_BAD_RC]
    if not red:
        return results, {}
    green = {c for c, rc, _s, _t in run_all(red, repo, env, runner=runner, groups=groups) if rc == 0}
    flaky = {c: failing_ids(t) for c, rc, _s, t in results if c in green and rc != 0}
    return [(c, 0 if c in flaky else rc, secs, text) for c, rc, secs, text in results], flaky


def uncleared_reasons(results, cleared, base_cmds, base_problem=""):
    """-> {red command: why the base check did not clear it}: a timeout or `cannot run` is never cleared; a command the stage base has
    not; BASE_PROBLEM (the main checkout is no fair base); else the command is green on the base, so the failure is the task's."""
    out = {}
    for c, rc, _s, _t in results:
        if rc == 0 or c in cleared:
            continue
        if rc in WARN_BAD_RC:
            out[c] = CLEAR_WHY_BAD_RC.format(rc=rc)
        elif base_cmds is not None and c not in base_cmds:
            out[c] = CLEAR_WHY_NO_CMD
        elif base_problem:
            out[c] = base_problem
        else:
            out[c] = CLEAR_WHY_GREEN
    return out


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
    lines = [*head, f"{len(results) - len(bad)} of {len(results)} commands passed"]
    lines += [_result_line(c, rc, secs, text, gates) for c, rc, secs, text in bad + [r for r in results if r[1] == 0]]
    return "\n".join(lines)


def final_env(cfg, workspace, repo) -> dict:
    """-> the env of every final-gate command: the host env and test_env, with PATH = the CI-like PATH of REPO (ci_gate_path), as the pr-ready cov gate runs."""
    return {**os.environ, **test_env(cfg, workspace), **ci_gate_env(repo)}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".")
    ap.add_argument("--stage", default="")
    ap.add_argument("--base-head", default="")
    a = ap.parse_args(argv)
    cfg = project(a.dir)
    repo = repo_dir(a.dir, cfg)
    cmds = commands(cfg, repo, merge=True, final=True)
    if not cmds:
        print("VERDICT: FAIL\nno `gates`, `gates_merge` or `gates_final` in pipeline.json: nothing to run")
        return 0
    gates = gate_names(cfg, merge=True, final=True)
    try:
        validate_growth(cfg, gates)
    except ConfigError as err:
        print(f"VERDICT: BLOCKED\n{err}")  # a bad setting is found before any gate runs: nothing to time or record
        return 0
    env = final_env(cfg, a.dir, repo)
    if a.stage:
        env[ENV_GATE_KIND] = GATE_KIND_FULL  # qrun records the run as a full gate run (gate_timing: full limit)
    if a.base_head:
        with base_tree(repo, a.base_head) as base:
            results, cleared = run_final(cfg, repo, env, base=base)
    else:
        results, cleared = run_final(cfg, repo, env)
    results, growth_ok = growth_check(cfg, results, gates)
    if a.stage:
        for w in log_gate_cmds(
            os.path.join(a.dir, WORK_DIR, a.stage, METRICS_LOG), GATE_KIND_FULL, results, gates, base_red=cleared, limits=cfg[GATE_TIME_WARN_KEY]
        ):
            print(w, file=sys.stderr)  # a slow gate is a warning line; the report and the exit code stay as they are
    out = report(results, gates)
    lines = [*growth_ok, *base_red_lines(cleared, gates, a.base_head[:12] or repo)]
    print("\n".join([out, *lines]) if lines else out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
