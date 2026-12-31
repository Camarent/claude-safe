#!/usr/bin/env python3
"""final_check: the stage's final verification by script, no model. Replaces the tester when the project sets `gates`.

    python3 -I /root/.claude/tools/audit/final_check.py --dir WORKSPACE --stage S
Runs, in the repo folder, every command of `gates` in `<workspace>/pipeline.json` (each as one shell command) and then every `each` check:
`"each": [{"glob": "workspace/*/course.json", "cmd": "my-validator {dir} --strict"}]` runs `cmd` once per match, `{dir}` = the match's folder.
A gate or `each` entry may set `"parallel": "<group>"`: all commands of one group run concurrently (at most tool setting gate_group_max_workers at a time),
so a group must never share a build dir. Each command goes through qrun (tiny summary or failure excerpts). `test_env` is exported. All commands run
even after a failure so one report shows everything; a red command runs once more (`gate_flake_rerun`). Then the Test lines of every merged task of the
stage run once (each merge ran only those its files touch), except a line already green on this tree. `VERDICT: DONE` only when all pass, else
`VERDICT: FAIL` with the failing commands first. With `--ci NAME` (setting `final_gates` = "ci") the CI of the pushed stage branch of NAME gives the
verdict, and the commands run here only when CI gives none; the Test lines run here also when it is green."""

import argparse
import contextlib
import glob
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # -I drops the script dir
import testrun
from pipeline import gate_mode, gate_record, gate_timing, merged_tests, pipeline_moved
from pipeline.configuration import (
    DONE,
    ENV_GATE_KIND,
    EV_GATE_CMD,
    GATE_FLAKE_RERUN_KEY,
    GATE_KIND_FULL,
    GATE_NOT_START_MARK,
    GATE_NOT_START_RC,
    GATE_PARALLEL_KEY,
    GATE_TIME_GROWTH_KEY,
    GATE_TIME_WARN_KEY,
    KILLED_EXITS,
    METRICS_LOG,
    TEST_ENV_KEY,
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
    tool_setting,
    workspace_of,
)
from pipeline.util import TOOLS, append_jsonl, limit_env, script_limit_name, script_timeout, strip_qrun_prefix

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


def run_all(cmds, repo, env, runner=run_group, groups=None, workspace=None):
    """-> [(cmd, returncode, seconds, qrun text)] in config order. Every command runs, red or not, so the report lists all reds together (`report`
    names the gates). Commands in the same GROUPS ({cmd: group}) entry run concurrently; output is collected per command, so results stay deterministic.
    WORKSPACE: the project folder whose limits hold; None = the settings of the cwd, and the group size of the workspace REPO is in."""
    out: list[tuple[int, tuple]] = []  # (config index, result)
    most = tool_setting("GATE_GROUP_MAX_WORKERS", workspace or workspace_of(repo))
    for unit in _units(cmds, groups or {}):
        if len(unit) == 1:
            res = [_run_one(cmds[unit[0]], repo, env, runner, workspace)]
        else:
            with ThreadPoolExecutor(max_workers=min(len(unit), most)) as pool:
                res = list(pool.map(lambda i: _run_one(cmds[i], repo, env, runner, workspace), unit))
        out.extend(zip(unit, res, strict=True))
    return [r for _, r in sorted(out, key=lambda x: x[0])]


def log_gate_cmds(path, kind, results, names, task="", flaky=(), limits=None, skipped=False):
    """Append one `gate_cmd` metrics record per command of RESULTS ([(cmd, rc, seconds, text)]) to the metrics file PATH: KIND (`task`, `merge` or `full`), the
    gate name, exit code, seconds, the gate time level (unit, merge or full), the gate `mode`, `concurrent` (gate commands running at once when the command
    started, 1 when it ran alone or never ran here), `skipped` (SKIPPED: the command was not run), and `flaky` when the command was red once and green on
    its rerun (its `rc` is then 0). Returns the gate time warning lines of the runs over their LIMITS (gate_time_warn_s;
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
            append_jsonl(path, {**rec, "flaky": True} if cmd in flaky else rec)
            if limits is not None and (w := gate_timing.warn(level, secs, limits)):
                warns.append(f"{names.get(cmd, cmd)}: {w}")
    return warns


WARN_MARKER = r"(?i)\bwarn(ing)?s?\b"
WARN_BAD_RC = (124, 127, *KILLED_EXITS)  # timeout, cannot run, killed (the memory limit): never a warning, never rerun
FLAKY_LINE = "gate {name}: flaky, red once and green on an unchanged rerun, not counted: {cmd}"
TREE_CHANGED_NOTE = "green on the rerun, but files changed since the first run: still red"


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


def reusable(cmds, passed, groups):
    """-> the part of PASSED ({cmd: green record}) that CMDS need not run again: nothing after a gate that has to run, because it may read what that gate
    writes. A command listed twice always runs."""
    keep = {}
    for unit in _units(cmds, groups):
        hits = {c: passed[c] for c in (cmds[i] for i in unit) if c in passed and cmds.count(c) == 1}
        keep.update(hits)
        if len(hits) < len(unit):
            break
    return keep


def _second_result(first, second, repo, before):
    """-> the result that counts of a command's runs FIRST and SECOND: SECOND, but FIRST with a note when red turned green on other files than BEFORE."""
    if first[1] and not second[1] and (before is None or gate_record.tree_state(repo) != before):
        return (*first[:3], f"{first[3]}\n{TREE_CHANGED_NOTE}")
    return second


def rerun_red(results, repo, env, before, groups=None, runner=run_group):
    """-> (results, flaky commands). Each red command runs once more in REPO, unchanged; a timeout or `cannot run` (WARN_BAD_RC) never does. Green then is
    a flake, and every gate after it runs again too: its first run may have read what the red run left behind. The last run of a command counts, with its
    seconds. A green rerun is no proof, and the command stays red, when the files are not as in BEFORE (gate_record.tree_state)."""
    last = list(results)
    flaky: list[str] = []
    for unit in _units([r[0] for r in results], groups or {}):
        again = [i for i in unit if last[i][1] not in WARN_BAD_RC and (last[i][1] or flaky)]  # the red ones, and after a flake the green ones too
        new = run_all([last[i][0] for i in again], repo, env, runner=runner, groups=groups) if again else []
        for i, second in zip(again, new, strict=True):
            was_red, last[i] = last[i][1], _second_result(last[i], second, repo, before)
            if was_red and not last[i][1]:
                flaky.append(last[i][0])
    return last, flaky


def run_gates(cfg, cmds, repo, env, groups=None, runner=run_group):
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
    lines = [*head, f"{len(results) - len(bad)} of {len(results)} commands passed"]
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


def _merged_lines(a, cfg, repo) -> tuple[list[tuple], list[str]]:
    """-> (results as run_all gives them, notes) of the Test lines of all merged tasks of the stage, run once on the merged tree. Nothing for fewer than
    UNION_MIN_TASKS tasks. An unreadable merged-task record raises RuntimeError."""
    merged = merged_tests.merged_set(a.dir, a.stage) if a.stage else []
    if len(merged) < merged_tests.UNION_MIN_TASKS:
        return [], []
    texts = merged_tests.briefs(a.dir, a.stage, merged)
    cmds = list(dict.fromkeys(c for text in texts for c in testrun.test_lines(text)))
    started = time.monotonic()
    results, notes = testrun.run_every_merged_line(repo, cmds, testrun.slots_of("\n".join(texts), cfg), cfg.get(TEST_ENV_KEY) or {})
    return results, [*notes, f"Test lines of {len(merged)} merged tasks: {time.monotonic() - started:.1f}s"]


def _run_final_gates(a, cfg, repo, cmds, gates) -> tuple[list[tuple], list[str]]:
    """-> (results, notes) of the final gate commands CMDS (GATES: {cmd: name}), logged for the stage."""
    env = final_env(cfg, a.dir, repo)
    if a.stage:
        env[ENV_GATE_KIND] = GATE_KIND_FULL  # qrun records the run as a full gate run (gate_timing: full limit)
    results, flaky = run_gates(cfg, cmds, repo, env, groups=gate_groups(cfg, repo, merge=True, final=True))
    results, growth_ok = growth_check(cfg, results, gates)
    if a.stage:
        for w in log_gate_cmds(
            os.path.join(a.dir, WORK_DIR, a.stage, METRICS_LOG), GATE_KIND_FULL, results, gates, flaky=flaky, limits=cfg[GATE_TIME_WARN_KEY]
        ):
            print(w, file=sys.stderr)  # a slow gate is a warning line; the report and the exit code stay as they are
    return results, [*growth_ok, *flaky_lines(flaky, gates)]


def _verify(a) -> str:
    """The final verification of `main`. -> the report. Raises ConfigError or RuntimeError when a setting or a record of the pipeline is unusable."""
    verdict, ci_text = _ci_answer(a)
    if verdict and verdict != DONE:
        return f"VERDICT: {verdict}\n{ci_text}"
    cfg = project(a.dir)
    repo = repo_dir(a.dir, cfg)
    if verdict:  # CI ran the gates, not the Test lines
        results, notes = _merged_lines(a, cfg, repo)
        return "\n".join([report(results), ci_text, *notes]) if results else f"VERDICT: {verdict}\n{ci_text}"
    cmds = commands(cfg, repo, merge=True, final=True)
    if not cmds and ci_text:  # there is no code to fix: the lead must see why CI gave no answer
        return f"VERDICT: BLOCKED\n{ci_text}, and pipeline.json has no gates to run here"
    if not cmds:
        return "VERDICT: FAIL\nno `gates`, `gates_merge` or `gates_final` in pipeline.json: nothing to run"
    gates = gate_names(cfg, merge=True, final=True)
    validate_growth(cfg, gates)  # a bad setting is found before any gate runs: nothing to time or record
    results, notes = _run_final_gates(a, cfg, repo, cmds, gates)
    if not not_started(results):  # also after a red gate: the one fix round must see every failure
        lines, more = _merged_lines(a, cfg, repo)
        results, notes = [*results, *lines], [*notes, *more]
    return "\n".join([report(results, gates), *([f"{ci_text}: the gates ran here"] if ci_text else []), *notes])


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=".")
    ap.add_argument("--stage", default="")
    ap.add_argument("--ci", default="", metavar="NAME", help="read the CI of the stage branch of NAME (feature or stage) first")
    ap.add_argument("--base-head", help=argparse.SUPPRESS)  # ignored: a driver started before this option went still sends it; drop after one release
    a = ap.parse_args(argv)
    try:
        print(_verify(a))
    except (ConfigError, RuntimeError) as err:
        print(f"VERDICT: BLOCKED\n{err}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
