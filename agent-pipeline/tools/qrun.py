#!/usr/bin/env python3
"""qrun: run a command, log full output, print a tiny summary or failure excerpts.

cs-qrun [--cwd DIR] [--log FILE] [--max-lines N] -- COMMAND"""

import argparse
import contextlib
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
    AGENT_CAP_NAME,
    ENV_ACCEPT_ROOT,
    ENV_GATE_KIND,
    ENV_GATE_RUN,
    ENV_QRUN_NO_RECORD,
    ENV_REVIEW_DIR,
    ENV_SCRATCH_DIR,
    ENV_SLOW_LOG,
    ENV_TEST_WORKERS,
    GATE_KIND_FULL,
    GATE_KIND_MERGE,
    GATE_KIND_MUTATION,
    GATE_TIMEOUT_S,
    JOB_WT_PATH_PARTS,
    MEMORY_STOP_EXIT,
    QRUN_ENV,
    QRUN_LOG_MAX_AGE_S,
    QRUN_LOG_MAX_COUNT,
    QRUN_LOG_MIN_KEEP,
    QRUN_MIN_LINES,
    QRUN_NO_MUTANT_MSG,
    QRUN_TMP_BASE,
    QRUN_TMP_MAX_PATH,
    QRUN_TMP_PREFIX,
    TEST_ENV_KEY,
    TEST_RUNNERS,
    ConfigError,
    env_value,
    setting_key,
    test_runners,
    tool_setting,
)
from pipeline.configuration.project_file import read_internal
from pipeline.scratch import dead_owner_dirs, new_scratch_dir
from pipeline.util import command_timeout, script_limit_name, script_timeout, write_text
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
    """-> (dir, cfg) of the nearest pipeline.json above the cwd; (None, {}) when there is none or it is not a JSON object. ConfigError for a file
    that is not valid JSON or has a wrong key or value: without the test variables of the file a run could be green and prove nothing."""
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
            cfg = read_internal(f.read())
    except ConfigError:
        raise
    except OSError:
        return None, {}
    except ValueError as e:
        raise ConfigError(f"{path}: not valid JSON ({e})") from e
    return (d, cfg) if isinstance(cfg, dict) else (None, {})


def _job_worktree_end(parts, base, repo_name):
    """-> count of the leading `parts` (cwd relative to `base`, `.wt` first) that make the job worktree root. A stage may hold slashes,
    so: the first folder from the task level on that holds a `.git` entry (a job worktree has a `.git` file); else the first repo-named
    part from the repo level on; else the job worktree's own repo folder at the minimum depth."""
    task_level = JOB_WT_PATH_PARTS - 2  # `.wt/<stage>/<task>`: the task folder index
    for i in range(task_level, len(parts)):
        if os.path.exists(os.path.join(base, *parts[: i + 1], ".git")):
            return i + 1
    for i in range(JOB_WT_PATH_PARTS - 1, len(parts)):
        if parts[i] == repo_name:
            return i + 1
    return JOB_WT_PATH_PARTS


def _test_env():
    """`env` of the nearest pipeline.json above the cwd, its paths made absolute against its folder (env_value); vars already set win; inside a job worktree the worktree is the root.
    Lets a Test line drop the `VAR=. cmd` prefix that the agents' sandbox denies."""
    d, cfg = _nearest_pipeline()
    if d is None:
        return {}
    try:
        root = d
        parts = os.path.relpath(os.getcwd(), d).split(os.sep)
        repo_name = os.path.basename(os.path.abspath(root))
        if os.environ.get(ENV_ACCEPT_ROOT):  # acceptance check: its fresh worktree is the root, as a job worktree is for a gate
            root = os.environ[ENV_ACCEPT_ROOT]
        # inside a job worktree `.wt/<stage>/<task>/<repo>`: that copy is the root, not the main checkout
        elif parts[0] == ".wt" and len(parts) >= JOB_WT_PATH_PARTS:
            root = os.path.join(d, *parts[: _job_worktree_end(parts, d, repo_name)])
        return {k: env_value(v, root) for k, v in (cfg.get("test_env") or {}).items() if k not in os.environ}
    except (ValueError, AttributeError):
        return {}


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
    """Hold the share of the host's test workers (worker_pool.held) of a CMD that is a test run by TEST_RUNNERS or MORE_TEST_RUNNERS;
    any other command holds none. -> (the command to run, its env values); the worker count reaches the command through worker_limits."""
    patterns = tuple(p for p in test_runners() if p != TEST_RUNNERS[0])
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
    """Seconds one run may take: env ORCH_SCRIPT_TIMEOUT (same name as the pipeline script steps), default SCRIPT_TIMEOUT_S. Outside a driver run (ENV_DRIVER_RUN) and a merge or full gate (ENV_GATE_KIND) it is never above GATE_TIMEOUT_S (below the agent tool timeout); a reviewer mutation check (ENV_GATE_KIND) is never above the MUTATION_GATE_TIMEOUT_S tool setting either."""
    return _limit()[0]


def _limit():
    """-> (the seconds of _timeout, the name of the limit that gives them)."""
    kind = os.environ.get(ENV_GATE_KIND)
    limits = [(script_timeout(), script_limit_name())]
    if kind == GATE_KIND_MUTATION:
        limits.append((tool_setting("MUTATION_GATE_TIMEOUT_S"), setting_key("MUTATION_GATE_TIMEOUT_S")))
    if kind not in (GATE_KIND_MERGE, GATE_KIND_FULL):  # merge_wave and final_check set the kind: no agent tool call waits on them
        limits.append((command_timeout(GATE_TIMEOUT_S), AGENT_CAP_NAME))
    return min(limits, key=lambda row: row[0])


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
    """The run of _run, with SCRATCH as the command's TMPDIR (a TMPDIR in `env` of pipeline.json still wins) and at most WAIT seconds."""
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
                ENV_GATE_RUN: "",  # only the whole check is a pass of the gate, not a command inside it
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
            raw, rc = _kill_tree(p) + f"qrun: timeout after {_timeout():g} s ({_limit()[1]})\n".encode(), 124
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


def _report_ok(lines, sm, log):
    """Output lines and exit code for a command that exited 0."""
    if sm and (sm[1] == 0 or sm[2] > 0):
        why = "zero tests detected" if sm[1] == 0 else f"{sm[2]} skipped"
        return [f"SKIPPED/EMPTY: {why} ({sm[0]})", f"(log: {log})"], 3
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
    """`env` of the nearest pipeline.json, unresolved: the gate-run record keys on it; {} when there is none."""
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
    """-> the exit code of the command, 2 when nothing was run: no command, a wrong settings file, no scratch Postgres."""
    try:
        return _main(argv)
    except ConfigError as e:
        print(f"qrun: nothing was run: {e}", file=sys.stderr)
    return 2


def _log_dir():
    """-> the folder of the run logs: the stage scratch folder of an agent session, which the session may read; else the temp folder. The `env` of a project
    may set TMPDIR to a folder that no session may read, so the temp folder is not enough there."""
    scratch = os.environ.get(ENV_SCRATCH_DIR, "")
    return scratch if os.path.isdir(scratch) and os.access(scratch, os.W_OK) else tempfile.gettempdir()


def _folder_fault(folder):
    """-> why a run may not start in FOLDER (--cwd), "" when it may. A reviewer changes code in one worktree: a run elsewhere would test other code."""
    if not os.path.isdir(folder):
        return f"--cwd {folder} is no folder"
    root = os.environ.get(ENV_REVIEW_DIR, "")
    real, top = os.path.realpath(folder), os.path.realpath(root)
    if os.path.isdir(root) and os.path.commonpath([real, top]) != top:
        return f"--cwd {folder} is outside the worktree under review: use --cwd {root}"
    return ""


def _line_count(text):
    """-> the value of --max-lines; argparse reports a ValueError and a smaller value than QRUN_MIN_LINES, which would hide the verdict."""
    count = int(text)
    if count < QRUN_MIN_LINES:
        raise argparse.ArgumentTypeError(f"{text} lines cannot show the result: give {QRUN_MIN_LINES} or more")
    return count


def build_parser() -> argparse.ArgumentParser:
    """The options of cs-qrun, each spelled in full: the command guards read them (QRUN_VALUE_OPTS)."""
    ap = argparse.ArgumentParser(prog="qrun", allow_abbrev=False)
    ap.add_argument("--log")
    ap.add_argument("--cwd", default="", metavar="DIR", help="run the command in DIR (default: the current folder); no `cd` is needed")
    ap.add_argument("--max-lines", type=_line_count, default=40, help=f"lines of the short result, {QRUN_MIN_LINES} or more")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    return ap


def _main(argv):
    a = build_parser().parse_args(argv)
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        print("qrun: no command", file=sys.stderr)
        return 2
    if not a.cwd:
        return _run_command(cmd, a.log, a.max_lines)
    if fault := _folder_fault(a.cwd):
        print(f"qrun: nothing was run: {fault}", file=sys.stderr)
        return 2
    log = os.path.abspath(a.log) if a.log else None  # a relative path is one of the caller's folder
    with contextlib.chdir(a.cwd):
        return _run_command(cmd, log, a.max_lines)


def _run_command(cmd, log, max_lines):
    """Run CMD in the current folder and print its short result of at most MAX_LINES lines; LOG: the file of the full output, None for one in _log_dir().
    -> the exit code for the caller."""
    env_setting = _test_env_setting()  # before anything starts: a wrong settings file runs no command
    if not log:
        folder = _log_dir()
        log = os.path.join(folder, f"qrun-{os.getpid()}-{time.time_ns()}.log")  # pid reuse must not overwrite an older log a report points to
        _prune_old_logs(folder)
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
    with contextlib.ExitStack() as stack:
        deadline = time.monotonic() + _timeout()  # one budget for the wait for workers and the run
        cmd, extra_env = stack.enter_context(_workers(cmd))
        started = time.monotonic()  # with its workers: the wait for them is not the run's own time
        lines, rc = _run(cmd, log, extra_env, deadline)
        seconds = time.monotonic() - started
    if rc == 0:
        slow_suite.note_step_pass(cwd, seconds)
    sm = summary(lines)
    if rc == 0:
        out, code = _report_ok(lines, sm, log)
    else:
        out, code = _report_fail(lines, sm, rc, log, max_lines), rc
    if recording:  # CODE, not RC: a run with skipped or no tests is not green for the caller, so it is none for a later gate
        _record_run(cwd, cmd_argv, code, tree, secs=round(seconds, 3), level=level, kind=os.environ.get(ENV_GATE_KIND), env=env_setting)
    if rc == 0 and clean_tree:
        out.insert(0, QRUN_NO_MUTANT_MSG.format(tree=clean_tree))
    print("\n".join(out[: max(max_lines, QRUN_MIN_LINES)]))
    return code


if __name__ == "__main__":
    sys.exit(main())
