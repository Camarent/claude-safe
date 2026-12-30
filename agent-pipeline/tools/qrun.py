#!/usr/bin/env python3
"""qrun: run a command, log full output, print a tiny summary or failure excerpts."""

import argparse
import contextlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I drops the script dir
import time

from pipeline import gate_record, gitx, proc_tree, run_memory, slow_suite, worker_limits, worker_pool
from pipeline.configuration import (
    ENV_ACCEPT_ROOT,
    ENV_GATE_KIND,
    ENV_QRUN_NO_RECORD,
    ENV_SLOW_LOG,
    ENV_TEST_WORKERS,
    GATE_KIND_FULL,
    GATE_KIND_MERGE,
    GATE_KIND_MUTATION,
    GATE_TIMEOUT_S,
    JOB_WT_PATH_PARTS,
    MEMORY_STOP_EXIT,
    MUTATION_GATE_TIMEOUT_S,
    QRUN_ENV,
    QRUN_LOG_MAX_AGE_S,
    QRUN_LOG_MAX_COUNT,
    QRUN_LOG_MIN_KEEP,
    QRUN_NO_MUTANT_MSG,
    QRUN_PG_DIR_ENV,
    QRUN_PG_FLAG,
    QRUN_PG_START_KEY,
    QRUN_PG_VAR_KEY,
    QRUN_TMP_BASE,
    QRUN_TMP_MAX_PATH,
    QRUN_TMP_PREFIX,
    TEST_ENV_KEY,
    TEST_RUNNERS,
    test_runners,
)
from pipeline.configuration.languages import NO_FILES
from pipeline.lang_failures import picked_nothing, ran_no_test
from pipeline.scratch import dead_owner_dirs, new_scratch_dir
from pipeline.util import command_timeout, script_timeout, write_text
from qrun_parts import (
    FAILWORD,
    RUFF_KEEP,
    cargo_excerpts,
    generic_excerpts,
    node_excerpts,
    summary,
)

ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
PR_SET_CHILD_SUBREAPER = 36  # prctl option (Linux): orphaned descendants reparent to qrun, so the /proc walk still finds them


def _nearest_pipeline():
    """-> (dir, cfg) of the nearest pipeline.json above the cwd; (None, {}) when there is none or it is not a JSON object."""
    d = os.getcwd()
    while True:
        path = os.path.join(d, "pipeline.json")
        if os.path.exists(path):
            break
        if os.path.dirname(d) == d:
            return None, {}
        d = os.path.dirname(d)
    try:
        with open(path, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError):
        return None, {}
    return (d, cfg) if isinstance(cfg, dict) else (None, {})


def _test_env():
    """`test_env` of the nearest pipeline.json above the cwd, relative values made absolute against its `repo` folder; vars already set win; inside a job worktree the worktree is the root.
    Lets a Test line drop the `VAR=. cmd` prefix that the agents' sandbox denies."""
    d, cfg = _nearest_pipeline()
    if d is None:
        return {}
    try:
        root = os.path.join(d, cfg.get("repo") or "")
        parts = os.path.relpath(os.getcwd(), d).split(os.sep)
        repo_name = os.path.basename(os.path.abspath(root))
        if os.environ.get(ENV_ACCEPT_ROOT):  # acceptance check: its fresh worktree is the root, as a job worktree is for a gate
            root = os.environ[ENV_ACCEPT_ROOT]
        # inside a job worktree `.wt/<stage>/<task>/<repo>`: that copy is the root, not the main checkout;
        # a stage may hold slashes, so take the first repo-named part from the task level on
        elif parts[0] == ".wt" and len(parts) >= JOB_WT_PATH_PARTS:
            end = next(
                (i + 1 for i in range(JOB_WT_PATH_PARTS - 1, len(parts)) if parts[i] == repo_name), JOB_WT_PATH_PARTS
            )  # no repo-named part: the job worktree's own repo folder
            root = os.path.join(d, *parts[:end])
        return {k: os.path.normpath(os.path.join(root, str(v))) for k, v in (cfg.get("test_env") or {}).items() if k not in os.environ}
    except (ValueError, AttributeError):
        return {}


class _PgError(Exception):
    """`--postgres` cannot start its instance: the message is the qrun output line."""


def _pg_settings():
    """-> (env var, start command) from pipeline.json; _PgError when a key is missing or malformed."""
    _, cfg = _nearest_pipeline()
    var, start = cfg.get(QRUN_PG_VAR_KEY), cfg.get(QRUN_PG_START_KEY)
    if not isinstance(var, str) or not var or not isinstance(start, list) or not start or not all(isinstance(a, str) for a in start):
        raise _PgError(f"qrun: {QRUN_PG_FLAG} needs `{QRUN_PG_VAR_KEY}` (string) and `{QRUN_PG_START_KEY}` (list of strings) in pipeline.json")
    return var, start


@contextlib.contextmanager
def _postgres(deadline):
    """Start a scratch Postgres with the pipeline.json start command, yield {VAR: url} for the command's env. The command runs in a fresh instance dir (also set as QRUN_PG_DIR) and prints the URL as its last stdout line. The start waits until DEADLINE (a time.monotonic value shared with the run). On exit, also on a timeout or SIGTERM, kill what it started and remove the instance dir."""
    var, start = _pg_settings()
    inst = tempfile.mkdtemp(prefix=_scratch_prefix())  # pruned by _prune_dead_scratch if qrun dies before this finally
    _become_subreaper()
    try:
        try:
            p = subprocess.Popen(
                start, cwd=inst, env={**os.environ, QRUN_PG_DIR_ENV: inst}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL
            )
        except OSError as e:
            raise _PgError(f"qrun: {QRUN_PG_FLAG}: cannot run the start command: {e}") from e
        try:
            out = p.communicate(timeout=max(0.0, deadline - time.monotonic()))[0]
        except subprocess.TimeoutExpired as e:
            raise _PgError(f"qrun: {QRUN_PG_FLAG}: start command timeout after {_timeout():g} s") from e
        lines = [x for x in out.decode("utf-8", "replace").splitlines() if x.strip()]
        if p.returncode != 0 or not lines:
            raise _PgError(f"qrun: {QRUN_PG_FLAG}: start command exit {p.returncode}, no URL printed")
        yield {var: lines[-1].strip()}
    finally:
        proc_tree.kill_below(os.getpid())
        shutil.rmtree(inst, ignore_errors=True)


def _parallelize(cmd, cwd):
    """`python[3] [-I] -m unittest discover` (no other args) in a folder with ptest.py runs `python3 -I ptest.py` there instead (parallel). Any other arg (`-s`, `-k`, `-p`, ...) keeps the command: ptest runs its own default dir."""
    if not cmd or os.path.basename(cmd[0]) not in ("python", "python3"):
        return cmd
    rest = cmd[2:] if cmd[1:2] == ["-I"] else cmd[1:]  # the three-part `-m unittest discover` never fits a shorter command
    if rest != ["-m", "unittest", "discover"]:
        return cmd
    if not os.path.isfile(os.path.join(cwd, "ptest.py")):
        return cmd
    print("qrun: unittest discover -> ptest (parallel)", file=sys.stderr)
    return ["python3", "-I", "ptest.py"]


@contextlib.contextmanager
def _workers(cmd):
    """Hold the share of the host's test workers (worker_pool.held) of a CMD that is a test run by the project's `test_runners` or MORE_TEST_RUNNERS;
    any other command holds none. -> (the command to run, its env values); the worker count reaches the command through worker_limits."""
    patterns = tuple(p for p in test_runners(_nearest_pipeline()[1]) if p != TEST_RUNNERS[0])
    if not worker_limits.runs_tests(shlex.join(cmd), patterns):
        yield cmd, {}
        return
    with worker_pool.held(os.environ, wanted=worker_limits.named_files(cmd)) as env:
        if ENV_TEST_WORKERS not in env:
            yield cmd, env
            return
        found = worker_limits.limited(cmd, os.environ, int(env[ENV_TEST_WORKERS]))
        if found.note:
            print(f"qrun: more than {env[ENV_TEST_WORKERS]} test workers may run: {found.note}", file=sys.stderr)
        yield found.cmd, {**env, **found.env}


def _timeout():
    """Seconds one run may take: env ORCH_SCRIPT_TIMEOUT (same name as the pipeline script steps), default SCRIPT_TIMEOUT_S. Outside a driver run (ENV_DRIVER_RUN) and a merge or full gate (ENV_GATE_KIND) it is never above GATE_TIMEOUT_S (below the agent tool timeout); a reviewer mutation check (ENV_GATE_KIND) is never above MUTATION_GATE_TIMEOUT_S."""
    kind = os.environ.get(ENV_GATE_KIND)
    if kind == GATE_KIND_MUTATION:
        return min(script_timeout(), MUTATION_GATE_TIMEOUT_S)
    if kind in (GATE_KIND_MERGE, GATE_KIND_FULL):  # merge_wave and final_check set the kind: no agent tool call waits on them
        return script_timeout()
    return min(script_timeout(), command_timeout(GATE_TIMEOUT_S))


def _kill_tree(p):
    """Kill P and everything it started (also orphans, qrun is their subreaper), then reap it; return its output. P stays in qrun's own process group, so a kill of that group (a session timeout, Ctrl-C) reaches it too."""
    proc_tree.kill_below(os.getpid())
    return proc_tree.reap(p)


def _on_term(_signum, _frame):
    raise SystemExit(128 + signal.SIGTERM)


def _become_subreaper():
    """Make qrun the parent of orphaned descendants (best effort: not on a host without prctl)."""
    with contextlib.suppress(AttributeError, ImportError, OSError):
        import ctypes

        ctypes.CDLL(None, use_errno=True).prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0)


def _scratch_prefix():
    """`qrun-tmp-<pid>-`: the pid lets a later qrun (and cleanup) tell a dead run's TMPDIR from a live one's."""
    return f"{QRUN_TMP_PREFIX}{os.getpid()}-"


def _new_scratch():
    """A fresh TMPDIR for one command: see new_scratch_dir (QRUN_TMP_BASE first, the tempfile default when it does not fit)."""
    return new_scratch_dir(QRUN_TMP_BASE, QRUN_TMP_PREFIX, QRUN_TMP_MAX_PATH)


def _prune_dead_scratch(roots):
    """Remove the qrun TMPDIRs of dead processes under ROOTS: a killed qrun cannot clean up its own dir."""
    for root in roots:
        for d in dead_owner_dirs(root, QRUN_TMP_PREFIX):
            shutil.rmtree(d, ignore_errors=True)


def _run(cmd, log, extra_env=None, deadline=None):
    """Run CMD with its own TMPDIR (removed when it ends, also on a crash or kill), write the ANSI-stripped output to LOG; return (output lines, exit code). A timeout, SIGTERM or Ctrl-C kills the command and everything it started. EXTRA_ENV wins over the rest of the env. DEADLINE (a time.monotonic value) bounds the run when given, else the run gets a full _timeout()."""
    scratch = _new_scratch()
    wait = _timeout() if deadline is None else max(0.0, deadline - time.monotonic())
    try:
        return _run_in(cmd, log, scratch, extra_env or {}, wait)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


def _run_in(cmd, log, scratch, extra_env, wait):
    """The run of _run, with SCRATCH as the command's TMPDIR (a pipeline.json test_env TMPDIR still wins) and at most WAIT seconds."""
    _become_subreaper()
    try:
        p = subprocess.Popen(
            cmd,
            env={
                **os.environ,
                **QRUN_ENV,
                "TMPDIR": scratch,
                "COVERAGE_FILE": os.path.join(scratch, ".coverage"),
                **_test_env(),
                **extra_env,
                ENV_SLOW_LOG: "",  # one row per slow command: an inner qrun adds no second one
            },
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
        )
    except OSError as e:
        raw, rc = (f"qrun: cannot run: {e}\n").encode(), 127
    else:
        old = signal.signal(signal.SIGTERM, _on_term)
        try:
            raw, rc = run_memory.communicate(p, wait, lambda: proc_tree.descendants(os.getpid()), run_memory.limit_mb), p.returncode
        except subprocess.TimeoutExpired:
            raw, rc = _kill_tree(p) + f"qrun: timeout after {_timeout():g} s (ORCH_SCRIPT_TIMEOUT)\n".encode(), 124
        except run_memory.MemoryLimitError as e:
            raw, rc = _kill_tree(p) + f"qrun: {e}\n".encode(), MEMORY_STOP_EXIT
        except BaseException:
            _kill_tree(p)
            raise
        finally:
            signal.signal(signal.SIGTERM, old)
    text = ANSI.sub("", raw.decode("utf-8", "replace"))
    write_text(log, text)
    return text.splitlines(), rc


EMPTY_EXIT = 3  # the command exited 0, but its tests were skipped or none ran


def _recorded_exit(rc, argv, lines):
    """-> the exit code to record for the run ARGV: RC, or EMPTY_EXIT when it is green, picked its tests by name and its output LINES say that none ran."""
    return EMPTY_EXIT if not rc and picked_nothing(argv, "\n".join(lines)) else rc


def _report_ok(lines, sm, log, argv):
    """Output lines and exit code for the command ARGV that exited 0. A test name filter that matched no test is no pass; a run without one that held no test
    (a package that has none) passes with a visible note."""
    text = "\n".join(lines)
    if why := picked_nothing(argv, text):
        return [f"SKIPPED/EMPTY: {why}", f"(log: {log})"], EMPTY_EXIT
    runner = ran_no_test(text)
    if runner and runner != NO_FILES:  # without a file it is an empty run, as any run of zero tests
        return [f"OK exit 0, but no test ran ({runner}) (log: {log})", *lines[-2:]], 0
    if sm and (sm[1] == 0 or sm[2] > 0):
        why = "zero tests detected" if sm[1] == 0 else f"{sm[2]} skipped"
        return [f"SKIPPED/EMPTY: {why} ({sm[0]})", f"(log: {log})"], EMPTY_EXIT
    if sm:
        return [f"OK {sm[0]} (log: {log})"], 0
    return [f"OK exit 0 (log: {log})", *lines[-2:]], 0


def ruff_excerpts(lines):
    """Every ruff finding line ('path:line:col: CODE msg'), its '-->' location and its 'help:' fix line."""
    return [line.rstrip() for line in lines if RUFF_KEEP.match(line)]


def _failure_excerpts(lines, sm):
    ex = node_excerpts(lines) if sm and sm[0].startswith("node") else []
    if not ex and sm and sm[0].startswith("ruff"):
        ex = ruff_excerpts(lines)
    if not ex:
        ex = cargo_excerpts(lines)
    if not ex:
        ex = generic_excerpts(lines) if any(FAILWORD.search(line) for line in lines) else lines[-15:]
    if not ex:
        ex = lines[-15:]
    return ex


def _report_fail(lines, sm, rc, log, max_lines):
    out = [f"FAIL exit {rc} (log: {log})"]
    ex = _failure_excerpts(lines, sm)
    room = max(max_lines - 2, 1)
    if len(ex) > room:
        more = len(ex) - (room - 1)
        ex = [*ex[: room - 1], f"... {more} more lines in {log}"]
    out.extend(ex)
    if sm:
        out.append(sm[0])
    return out


LOG_MAX_COUNT = QRUN_LOG_MAX_COUNT
LOG_MAX_AGE = QRUN_LOG_MAX_AGE_S  # logs (failures included) stay readable this long ...


def _prune_old_logs(directory, max_age=LOG_MAX_AGE, min_keep=QRUN_LOG_MIN_KEEP, max_count=LOG_MAX_COUNT):
    """Delete qrun-*.log regular files in DIRECTORY: all but the MAX_COUNT newest (fresh ones too, so a long run cannot fill /tmp); older than MAX_AGE seconds are also deleted, but the MIN_KEEP newest stay whatever their age (best effort)."""
    cutoff = time.time() - max_age
    logs = []
    with contextlib.suppress(OSError):
        for e in os.scandir(directory):
            if e.name.startswith("qrun-") and e.name.endswith(".log") and e.is_file(follow_symlinks=False):
                with contextlib.suppress(OSError):
                    logs.append((e.stat(follow_symlinks=False).st_mtime, e.path))
    logs.sort(reverse=True)
    for i, (mtime, path) in enumerate(logs):
        if i >= max_count or (i >= min_keep and mtime < cutoff):
            with contextlib.suppress(OSError):
                os.unlink(path)


def _tree_before(cwd):
    """Tree hash of cwd before the run -> str, or None (not a repo, or the hash failed): a record never changes the run."""
    with contextlib.suppress(Exception):
        return gate_record.tree_hash(cwd)
    return None


def _test_env_setting() -> dict:
    """The `test_env` setting of the nearest pipeline.json, unresolved: the gate-run record keys on it; {} when there is none."""
    _, cfg = _nearest_pipeline()
    return cfg.get(TEST_ENV_KEY) or {}


def _record_run(cwd, argv, rc, tree, secs=None, level=None, kind=None, env=None):
    """Append the gate-run record; a failure is dropped: qrun's exit code and output never depend on it."""
    with contextlib.suppress(Exception):
        gate_record.record(cwd, argv, rc, tree=tree, timing=(secs, level), kind=kind, env=env)


def _tested_folder(cmd_word, cwd):
    """The folder whose git tree a command tests: that of the command word when git tracks that file there, else cwd."""
    word_path = os.path.join(cwd, cmd_word)
    if "/" not in cmd_word or not os.path.isfile(word_path):
        return cwd
    folder = os.path.dirname(word_path)
    tracked = gitx.try_run(folder, "ls-files", "--error-unmatch", "--", os.path.basename(word_path))  # `--`: a basename like `-x` is a path, not an option
    if tracked is not None and tracked.returncode == 0:
        return folder
    return cwd  # untracked (an interpreter link, a git-ignored tool): it tests the cwd tree


def _clean_tree(folder):
    """Top level of the git work tree holding FOLDER when it has no uncommitted change, else None (also when FOLDER is no work tree)."""
    top = gitx.try_text(folder, "rev-parse", "--show-toplevel").strip()
    if not top:
        return None
    status = gitx.try_run(top, "status", "--porcelain")
    if status is None or status.returncode or status.stdout.strip():
        return None
    return top


def main(argv=None):
    ap = argparse.ArgumentParser(prog="qrun")
    ap.add_argument("--log")
    ap.add_argument("--max-lines", type=int, default=40)
    ap.add_argument(
        QRUN_PG_FLAG, dest="postgres", action="store_true", help="start a scratch Postgres (pipeline.json qrun_pg_start) and set its URL in the command's env"
    )
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args(argv)
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        print("qrun: no command", file=sys.stderr)
        return 2
    # pid reuse must not overwrite an older log a report points to; follows TMPDIR, so a test run's scratch dir collects the logs
    log = a.log or os.path.join(tempfile.gettempdir(), f"qrun-{os.getpid()}-{time.time_ns()}.log")
    if not a.log:
        _prune_old_logs(tempfile.gettempdir())
        _prune_dead_scratch(dict.fromkeys([QRUN_TMP_BASE, tempfile.gettempdir()]))  # both places _new_scratch uses
    recording = not os.environ.get(ENV_QRUN_NO_RECORD)
    cwd = os.getcwd()
    tree = _tree_before(cwd) if recording else None  # taken before the run: a test may write files
    cmd_argv = cmd
    # a mutation gate green on a clean tree tested no mutant: checked before the run, which may write files
    clean_tree = None
    if os.environ.get(ENV_GATE_KIND) == GATE_KIND_MUTATION:
        clean_tree = _clean_tree(_tested_folder(cmd_argv[0], cwd))
    cmd = _parallelize(cmd, cwd)
    level = "parallel" if cmd != cmd_argv else "serial"  # _parallelize swapped in ptest
    try:
        with contextlib.ExitStack() as stack:
            deadline = time.monotonic() + _timeout()  # one budget for the wait for workers, the start command and the run
            cmd, extra_env = stack.enter_context(_workers(cmd))
            started = time.monotonic()  # with its workers: the wait for them is not the run's own time
            if a.postgres:
                extra_env = {**extra_env, **stack.enter_context(_postgres(deadline))}
            lines, rc = _run(cmd, log, extra_env, deadline)
    except _PgError as e:
        print(e, file=sys.stderr)
        return 2
    if rc == 0:
        slow_suite.note_step_pass(cwd, time.monotonic() - started)
    if recording:
        _record_run(
            cwd,
            cmd_argv,
            _recorded_exit(rc, cmd_argv, lines),
            tree,
            secs=round(time.monotonic() - started, 3),
            level=level,
            kind=os.environ.get(ENV_GATE_KIND),
            env=_test_env_setting(),
        )
    sm = summary(lines)
    out, code = (_report_fail(lines, sm, rc, log, a.max_lines), rc) if rc else _report_ok(lines, sm, log, cmd_argv)
    if rc == 0 and clean_tree:
        out.insert(0, QRUN_NO_MUTANT_MSG.format(tree=clean_tree))
    print("\n".join(out[: a.max_lines]))
    return code


if __name__ == "__main__":
    sys.exit(main())
