"""ptest: run the pipeline unit tests one file per process, in parallel.

Usage: python3 -I ptest.py [--jobs N] [--dir TESTS_DIR] [--cov] [--cov-xml PATH] [--shuffle[=SEED]] [PATTERN ...]
       [--shard I/N] [--data-keep DIR | --combine DIR]
--shard I/N runs only shard I of N of the selected files (disjoint shards, the slowest spread).
--data-keep DIR measures into DIR and keeps the data (no floor); --combine DIR later combines it and applies the floor.
--shuffle[=SEED] runs the files in a random order: the given SEED, or a drawn one when no value is given; the seed is printed first. Same seed, same order.
--cov measures coverage per test file (data files in a scratch dir), combines them and prints the report with the pyproject floor (fail_under).
--cov-xml PATH also writes the combined coverage as XML to PATH (implies --cov); the XML is written before the scratch dir is removed.
PATTERN is a test file glob (default test_*.py). Prints the slowest files, then the failing ones with their last line.
Exit 0 when every file passes, 1 otherwise."""

import argparse
import fnmatch
import hashlib
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# Finding (C1): scripts/dev.sh sets root from its own location, and this file puts its own dir (HERE) first on sys.path,
# so a job worktree run imports the worktree's agent-pipeline/tools pipeline, not the main checkout's. Test: test_ptest_nomatch.py.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # -I drops the script dir
from pipeline import gitx
from pipeline.cmd_trap import CALL_PREVIEW, logged_calls, trapped_path, write_trap
from pipeline.configuration import (
    DB_FIXTURE_NOTICE_KEY,
    DEFAULT_WORKSPACE,
    ENV_IN_PTEST,
    HOME_GUARD_IGNORE_KEY,
    HOME_GUARD_PATHS_KEY,
    HOME_GUARD_RELINK_KEY,
    JOB_BRANCH_PREFIX,
    MERGE_ONLY_TESTS_KEY,
    project,
)
from pipeline.configuration.pipeline_src import LEGACY_PIPELINE_SRC_DIR, PIPELINE_SRC_DIR
from pipeline.gate_workers import jobs_default
from pipeline.head_guard import foreign_head_move
from pipeline.session_procs import kill_members, session_members
from ptest_cov import cov_rc, report_cov
from ptest_db import db_fixture_tests
from ptest_shard import parse_shard, shard_files

ENV_FAIL_ON_SKIP = "CI"  # set to 1: a skipped test fails the run (skips hide gaps; the container image has every tool)
TAIL_LINES = 30  # output lines shown under a FAIL line
DB_NOTICE_NAMES = 3  # db-fixture test names the notice line shows (the first ones)
ENV_LOG_DIR = "PTEST_LOG_DIR"  # env: folder for the last failing output of each failing file (point it at the session scratchpad)
SHUFFLE_DRAW = "draw"  # --shuffle given without a value: draw a seed
LOG_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".work", "ptest"
)  # default when the env is unset: inside the repo's ignored .work/
HERE = os.path.dirname(os.path.abspath(__file__))
UNIT_RUNNER = os.path.join(HERE, "ptest_unit.py")  # bound at import: a test that patches HERE to a temp repo still runs the real runner
# Test repos never need background housekeeping: each commit would otherwise start `git maintenance` (404 runs per suite).
QUIET_GIT = {
    "GIT_CONFIG_COUNT": "2",
    "GIT_CONFIG_KEY_0": "gc.auto",
    "GIT_CONFIG_VALUE_0": "0",
    "GIT_CONFIG_KEY_1": "maintenance.auto",
    "GIT_CONFIG_VALUE_1": "false",
}


def output_tail(p):
    """The last TAIL_LINES lines of a finished process's stdout and stderr, for the failure report."""
    lines = (p.stdout + p.stderr).strip().splitlines()
    return "\n".join(lines[-TAIL_LINES:])


def run_file(tests_dir, name, cov_dir=None):
    """(seconds, returncode, name, last stderr line, last TAIL_LINES lines of its output, whole output) of one test file run alone."""
    start = time.time()
    # Each file gets its own TMPDIR, removed afterwards: tests (and the tools they start) leak temp dirs otherwise, and a few suite runs fill a tmpfs /tmp (inodes).
    scratch = tempfile.mkdtemp(prefix="ptest-")
    try:
        # -X pycache_prefix: compile fresh into the scratch dir. A same-size edit made in the same second as the last compile keeps a stale .pyc valid (it checks size and whole-second mtime), so a mutated module could run green.
        cmd = [sys.executable, "-I", "-X", f"pycache_prefix={scratch}"]
        if cov_dir:
            cmd += ["-m", "coverage", "run", f"--rcfile={cov_dir}/rc"]
        # ptest_unit.py puts the tools folder (the tests dir's parent) on sys.path first, as pytest does, then runs unittest discovery
        tools_dir = os.path.dirname(os.path.abspath(tests_dir))
        cmd += [UNIT_RUNNER, tools_dir, "discover", "-s", ".", "-p", name]
        # ORCH_NO_INDEX: no detached background indexer may outlive the file and rewrite its removed temp dir
        env = {**QUIET_GIT, "ORCH_NO_INDEX": "1", **os.environ, "TMPDIR": scratch, ENV_IN_PTEST: "1"}
        # claude and gh are trapped: a real call from the file is logged, and the file fails (see pipeline/cmd_trap.py)
        trap_dir = os.path.join(scratch, "trap")
        os.mkdir(trap_dir)
        trap_log = write_trap(Path(trap_dir))
        env["PATH"] = trapped_path(Path(trap_dir), os.environ.get("PATH"))
        if cov_dir:
            # an inherited COVERAGE_FILE (qrun sets one per command) overrides the rc data_file: pin it to the cov dir
            env["COVERAGE_FILE"] = os.path.join(cov_dir, ".coverage")
        # its own session: a process the file started and left alive (even an orphan) stays in it and is found afterwards.
        # Output goes to files, not pipes: a leaked child holding a pipe would keep the read open until it ends.
        out_path, err_path = os.path.join(scratch, "stdout"), os.path.join(scratch, "stderr")
        with open(out_path, "wb") as out_f, open(err_path, "wb") as err_f:
            proc = subprocess.Popen(cmd, cwd=tests_dir, stdout=out_f, stderr=err_f, env=env, start_new_session=True)
            returncode = proc.wait()
        leaked = session_members(proc.pid)
        kill_members(leaked)
        out = Path(out_path).read_text(encoding="utf-8", errors="replace")
        err = Path(err_path).read_text(encoding="utf-8", errors="replace")
        if leaked:
            listing = "\n".join(f"  pid {pid}: {c[:120]}" for pid, c in leaked)
            err += f"\nleaked child processes after the file ended (killed):\n{listing}\n"
        trapped = logged_calls(trap_log)
        if trapped:
            listing = "\n".join(f"  {call[:CALL_PREVIEW]}" for call in trapped)
            err += f"\n{name}: claude or gh was called for real (a test must inject its own fake):\n{listing}\n"
        p = subprocess.CompletedProcess(cmd, returncode or (1 if leaked or trapped else 0), out, err)
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    tail = (p.stderr.strip().splitlines() or [""])[-1]
    return time.time() - start, p.returncode, name, tail, output_tail(p), p.stdout + p.stderr


def keep_failure_log(name, text):
    """Write the whole output of a failing file to <log dir>/<name>.log, replacing the previous one; -> its path."""
    log_dir = os.environ.get(ENV_LOG_DIR) or LOG_DIR
    path = os.path.join(log_dir, name + ".log")
    try:
        os.makedirs(log_dir, exist_ok=True)
        with open(path, "w", encoding="utf-8", errors="replace") as f:
            f.write(text)
    except OSError:  # read-only checkout (the release container mounts it :ro): the log is a bonus, never fail the run for it
        return "(not saved: log dir not writable)"
    return path


def merge_only_tests():
    """-> test file names only the merge gate runs (configuration merge_only_tests). A PATTERN that names one selects it."""
    return project(DEFAULT_WORKSPACE)[MERGE_ONLY_TESTS_KEY]


def shuffle_seed(value):
    """-> the --shuffle seed: None when off, a drawn seed for a bare --shuffle, else the given integer. Raises ValueError on a non-integer."""
    if value is None:
        return None
    if value == SHUFFLE_DRAW:
        return random.randrange(1, 2**31)  # noqa: S311  # test order only, not security  # nosec B311  # test order only, not security
    return int(value)


def _names_in_tests_dir(tests_dir, pat):
    """True when pat names files of tests_dir: a bare name, or a repo path ending in the tests-dir folder. A same-named file elsewhere does not count."""
    folder = Path(pat).parent.parts
    return not folder or Path(os.path.abspath(tests_dir)).parts[-len(folder) :] == folder


def select_files(tests_dir, patterns, merge_only=(), seed=None):
    """Test file names matching the patterns, largest first: they tend to be the slowest, so the longest job starts early instead of last.
    A merge-only file is left out unless a pattern names it exactly. A seed permutes that order (same seed, same order); the set does not change."""
    # A pattern given as a repo path (agent-pipeline/tools/tests/test_x.py) selects by its file name: the tests dir is flat.
    picked = [pat for pat in patterns if _names_in_tests_dir(tests_dir, pat)]
    named = {Path(pat).name for pat in picked}
    names = sorted({f.name for pat in picked for f in Path(tests_dir).glob(Path(pat).name) if f.name not in merge_only or f.name in named})
    names.sort(key=lambda n: -os.path.getsize(os.path.join(tests_dir, n)))
    if seed is not None:
        random.Random(seed).shuffle(names)  # noqa: S311  # test order only, not security  # nosec B311  # test order only, not security
    return names


def unmatched_patterns(tests_dir, patterns):
    """Patterns that match no file in tests_dir. A named test file that is missing must fail the run, not pass as one of several selected files."""
    return [pat for pat in patterns if not (_names_in_tests_dir(tests_dir, pat) and any(Path(tests_dir).glob(Path(pat).name)))]


def print_slowest(res):
    """Print the five slowest files."""
    for t, _, n, _, _, _ in res[:5]:
        print(f"{t:6.1f}s {n}")


def db_fixture_notice(tests_dir):
    """-> the notice line (configuration db_fixture_notice) naming the db-fixture tests of tests_dir that ptest does not run; "" when there are none."""
    found = db_fixture_tests(tests_dir)
    if not found:
        return ""
    files = dict.fromkeys(name.split("::")[0] for name in found)  # unique test files, in order
    template = project(DEFAULT_WORKSPACE)[DB_FIXTURE_NOTICE_KEY]
    return template.format(count=len(found), names=", ".join(found[:DB_NOTICE_NAMES]), files=" ".join(files))


def print_failures(bad):
    """Print each failing file with its last line and output tail, and where its full output was kept."""
    for _, _, n, tail, out, text in bad:
        print(f"FAIL {n}: {tail}")
        print(out)
        print(f"ptest: full output of {n} in {keep_failure_log(n, text)}")


def count_skipped(res):
    """Total of the skipped=N counts in the runs' last stderr lines."""
    return sum(int(m.group(1)) for r in res if (m := re.search(r"skipped=(\d+)", r[3])))


def main_checkout():
    """Directory of the main checkout (the one owning the shared .git, also when run from a worktree); "" when git is unavailable."""
    common = gitx.try_text(HERE, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()
    return os.path.dirname(common) if common else ""


def main_claude_status():
    """`git status --porcelain` lines under the pipeline source dirs (agent-pipeline/ and the legacy .claude/) in the main checkout (the one owning the shared .git, also when run from a worktree); empty set when git is unavailable."""
    main_dir = main_checkout()
    if not main_dir:  # no git (release container): nothing to compare, never fail the run
        return set()
    return set(gitx.try_text(main_dir, "status", "--porcelain", "--", PIPELINE_SRC_DIR, LEGACY_PIPELINE_SRC_DIR).splitlines())


def warn_new_claude_changes(before, after):
    """Warn (never fail) about main-checkout agent-pipeline/ or .claude/ changes that appeared during the run: a dev agent wrote outside its worktree. -> the new lines."""
    new = sorted(after - before)
    if new:
        print(
            "ptest: WARNING: uncommitted agent-pipeline/ or .claude/ changes appeared in the main checkout during this run (a dev wrote outside its worktree?):"
        )
        for line in new[:20]:
            print(f"  {line}")
    return new


def main_branch_state():
    """(current branch, sorted local branch names) of the main checkout (the one owning the shared .git, also when run from a worktree); job branches (JOB_BRANCH_PREFIX) are left out: a job worktree creates them mid-run by design. ("", []) when git is unavailable."""
    main_dir = main_checkout()
    if not main_dir:  # no git (release container): nothing to compare, never fail the run
        return "", []
    branch = gitx.try_text(main_dir, "symbolic-ref", "--short", "-q", "HEAD").strip()
    names = gitx.try_text(main_dir, "for-each-ref", "--format=%(refname:short)", "refs/heads").split()
    return branch, sorted(n for n in names if not n.startswith(JOB_BRANCH_PREFIX))


def main_head():
    """Short hash of the main checkout's HEAD ("" when git is unavailable): a test that commits moves it without changing the branch."""
    main_dir = main_checkout()
    if not main_dir:  # no git (release container): nothing to compare, never fail the run
        return ""
    return gitx.try_text(main_dir, "rev-parse", "--short", "-q", "HEAD").strip()


def warn_branch_changes(before, after, files=(), heads=("", "")):
    """Warn about a main-checkout branch switch or new branch during the run (a test left the checkout on another branch), or a head move on the same branch (`heads`: old and new HEAD short hash). `files`: the test files whose own run saw the change. -> True when the state changed or a file saw it."""
    old_head, new_head = heads
    head_moved = old_head != new_head
    if before == after and not files and not head_moved:
        return False
    (old_branch, old_names), (new_branch, new_names) = before, after
    new = sorted(set(new_names) - set(old_names))
    if head_moved and before == after:
        print(f"ptest: ERROR: main checkout head moved during this run: {old_head or '(none)'} -> {new_head or '(none)'} on {old_branch or '(none)'}")
    else:
        print(f"ptest: ERROR: main checkout branch changed during this run: {old_branch or '(none)'} -> {new_branch or '(none)'}")
    if files:
        print(f"  seen during test files: {', '.join(files)}")
    if new:
        print(f"  new branches: {', '.join(new)}")
    return True


ABSENT = "absent"  # the digest of a configured home path that does not exist
LINK_PREFIX = "link to "  # the digest prefix of a relinkable launcher that is a symlink: then the real target relative to home follows


def file_digest(path):
    """'<size> <sha256>' of one file's content; 'link <target>' for a symlink (dangling ones too: the link is what the home holds); 'unreadable <errno>' when the file cannot be read (vanished or no permission), so the run still names it instead of crashing."""
    if os.path.islink(path):
        return f"link {os.readlink(path)}"
    h = hashlib.sha256()
    try:
        with open(path, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 16), b""):
                h.update(chunk)
        size = os.path.getsize(path)
    except OSError as e:
        return f"unreadable {e.errno}"
    return f"{size} {h.hexdigest()}"


def home_link_digest(home, path):
    """-> the snapshot value of a symlink: LINK_PREFIX plus its real target relative to the real home (a symlinked home resolves too)."""
    return LINK_PREFIX + os.path.relpath(os.path.realpath(path), os.path.realpath(home))


def entry_digest(home, rel_path, path, relinks):
    """-> the snapshot value of one home file: a symlink whose rel_path is a relinkable launcher hashes as its target, any other file by content."""
    if rel_path in relinks and os.path.islink(path):
        return home_link_digest(home, path)
    return file_digest(path)


def home_snapshot(home, rels, ignore=(), relinks=None):
    """{path below home: digest} for each configured rel path: every file under a folder (file names, sizes, sha256), a file, or ABSENT. Paths are relative to home; a path matching an `ignore` glob is left out. A `relinks` key (rel path of a launcher) that is a symlink hashes as its target, see home_link_digest. Symlinked folders are followed (followlinks=True) with a realpath cycle guard, so a change inside one is hashed."""
    relinks = relinks or {}
    snap = {}
    for rel in rels:
        top = os.path.join(home, rel)
        if os.path.isdir(top):
            seen_dirs = set()
            for root, dirs, files in os.walk(top, followlinks=True):
                real = os.path.realpath(root)
                if real in seen_dirs:  # symlink cycle: do not descend again
                    dirs[:] = []
                    continue
                seen_dirs.add(real)
                dirs.sort()
                for name in sorted(files):
                    path = os.path.join(root, name)
                    rel_path = os.path.relpath(path, home)
                    if not any(fnmatch.fnmatch(rel_path, g) for g in ignore):
                        snap[rel_path] = entry_digest(home, rel_path, path, relinks)
        elif os.path.isfile(top):
            snap[rel] = entry_digest(home, rel, top, relinks)
        else:
            snap[rel] = ABSENT
    return snap


def relink_accepted(before, after, glob):
    """-> True when a relinkable launcher is a symlink before and after and its new target matches the glob (fnmatch, relative to home)."""
    is_link = isinstance(before, str) and before.startswith(LINK_PREFIX) and isinstance(after, str) and after.startswith(LINK_PREFIX)
    return glob is not None and is_link and fnmatch.fnmatch(after[len(LINK_PREFIX) :], glob)


def home_changed(before, after, relinks=None):
    """Sorted paths whose digest differs between two snapshots (a created, changed or removed file counts), except a relinkable launcher relinked to a target its `relinks` glob allows."""
    relinks = relinks or {}
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k) and not relink_accepted(before.get(k), after.get(k), relinks.get(k)))


def report_home_changes(changed):
    """Print each home path a run changed (an ERROR: the run fails, the user's config must not move under a test). -> True when any changed."""
    for path in changed:
        print(f"ptest: ERROR: a test run changed {path} under the home dir (tests must use a temp HOME)")
    return bool(changed)


def home_guard_paths():
    """-> the configured paths below $HOME that the run must not change (configuration home_guard_paths)."""
    return project(DEFAULT_WORKSPACE)[HOME_GUARD_PATHS_KEY]


def home_guard_ignore():
    """-> globs of home files the running session writes itself, left out of the home hash (configuration home_guard_ignore)."""
    return project(DEFAULT_WORKSPACE)[HOME_GUARD_IGNORE_KEY]


def home_guard_relink():
    """-> {launcher path below $HOME: glob of the link targets the updater may relink it to} (configuration home_guard_relink)."""
    return project(DEFAULT_WORKSPACE)[HOME_GUARD_RELINK_KEY]


def run_guarded(tests_dir, name, cov_dir=None):
    """run_file plus the main checkout branch state and HEAD before and after it -> (run_file result, name when the branch state or HEAD moved during it, else None)."""
    before, head_before = main_branch_state(), main_head()
    res = run_file(tests_dir, name, cov_dir)
    moved = before != main_branch_state() or foreign_head_move(main_checkout(), head_before, main_head())
    return res, (name if moved else None)


def run_all(tests_dir, names, cov_dir, jobs):
    """-> (results sorted, names whose run window saw a main checkout branch switch: parallel runs make every overlapping file one)."""
    with ThreadPoolExecutor(jobs) as pool:
        guarded = list(pool.map(lambda n: run_guarded(tests_dir, n, cov_dir), names))
    return sorted((r for r, _ in guarded), reverse=True), [n for _, n in guarded if n]


def summary_line(names, bad, skipped, elapsed):
    """The closing line: failing file names (if any), file count, failed count, skipped count, elapsed seconds."""
    failed_names = f"FAILED {', '.join(r[2] for r in bad)}: " if bad else ""
    return f"{failed_names}{len(names)} files, {len(bad)} failed, {skipped} tests skipped, {elapsed:.1f}s"


def new_cov_dir(enabled, keep=None):
    """Scratch dir for the per-file coverage data, rc file written; None when coverage is off. KEEP: that dir, kept by the caller (created if missing)."""
    if not enabled:
        return None
    if keep:
        os.makedirs(keep, exist_ok=True)
        cov_dir = keep
    else:
        cov_dir = tempfile.mkdtemp(prefix="ptest-cov-")
    cov_rc(cov_dir, HERE)
    return cov_dir


def skips_fail_run(skipped):
    """True when skipped tests fail the run: CI=1 in the env and any test skipped (the message says so)."""
    if not skipped or os.environ.get(ENV_FAIL_ON_SKIP) != "1":
        return False
    print(f"ptest: {skipped} skipped tests fail the run ({ENV_FAIL_ON_SKIP}=1)")
    return True


def build_parser():
    """-> the argument parser of the ptest command line."""
    ap = argparse.ArgumentParser()
    ap.add_argument("--jobs", type=int, default=jobs_default(os.environ, min(32, os.cpu_count() or 4)))
    ap.add_argument("--dir", default=os.path.join(HERE, "tests"))
    ap.add_argument("--cov", action="store_true", help="measure coverage (parallel data files, combined, reported against pyproject fail_under)")
    ap.add_argument("--cov-xml", metavar="PATH", help="also write the combined coverage as XML to PATH (implies --cov)")
    ap.add_argument(
        "--shuffle",
        nargs="?",
        const=SHUFFLE_DRAW,
        default=None,
        metavar="SEED",
        help="run the files in a random order: SEED, or a drawn seed when none is given (printed first)",
    )
    ap.add_argument(
        "--shard",
        metavar="I/N",
        help="run only shard I of N of the selected files (disjoint shards; the slowest files are spread over them); with --cov, pair with --data-keep",
    )
    kept = ap.add_mutually_exclusive_group()
    kept.add_argument(
        "--data-keep", metavar="DIR", help="measure coverage into DIR and keep the data there (no report, no floor): a shard's share for --combine"
    )
    kept.add_argument("--combine", metavar="DIR", help="combine the coverage data kept in DIR, report it against the pyproject fail_under (and --cov-xml)")
    ap.add_argument("patterns", nargs="*")
    return ap


def parse_seed(ap, value):
    """-> the --shuffle seed for value (see shuffle_seed); a non-integer exits through ap.error."""
    try:
        return shuffle_seed(value)
    except ValueError as err:
        ap.error(f"--shuffle needs an integer seed, got {value!r}: {err}")


def parse_shard_arg(ap, value):
    """-> (index, count) for the --shard value (see parse_shard); a bad value exits through ap.error."""
    try:
        return parse_shard(value)
    except ValueError as err:
        ap.error(str(err))


def check_args(ap, a):
    """-> the parsed args a; --data-keep with --cov-xml exits through ap.error (--combine writes the XML)."""
    if a.data_keep and a.cov_xml:
        ap.error("--data-keep applies no floor and writes no XML: give --cov-xml to --combine")
    return a


def chosen_files(a, seed, shard):
    """-> the test files this run takes: the pattern matches, then the --shard share; None after printing why there are none."""
    patterns = a.patterns or ["test_*.py"]
    names = select_files(a.dir, patterns, merge_only_tests(), seed)
    missing = unmatched_patterns(a.dir, patterns)
    if missing or not names:
        print(f"ptest: no test files match: {' '.join(missing or a.patterns)}")
        return None
    if shard:
        names = shard_files(names, {n: os.path.getsize(os.path.join(a.dir, n)) for n in names}, *shard)
        if not names:
            print(f"ptest: shard {a.shard} has no test files")
            return None
    return names


def heads_after(head_before):
    """-> (before, after) main head for warn_branch_changes; the pipeline's own merges are not a move."""
    head_after = main_head()
    return (head_before, head_after if foreign_head_move(main_checkout(), head_before, head_after) else head_before)


def main(argv=None):
    ap = build_parser()
    a = check_args(ap, ap.parse_args(argv))
    if a.combine:
        return report_cov(a.combine, HERE, a.cov_xml, owns_dir=False)
    seed = parse_seed(ap, a.shuffle)
    shard = parse_shard_arg(ap, a.shard) if a.shard else None
    if seed is not None:
        print(f"ptest: shuffle seed {seed}")
    names = chosen_files(a, seed, shard)
    if names is None:
        return 1
    start = time.time()
    claude_before = main_claude_status()
    branch_before, head_before = main_branch_state(), main_head()
    home = os.path.expanduser("~")
    relinks = home_guard_relink()
    home_before = home_snapshot(home, home_guard_paths(), home_guard_ignore(), relinks)
    cov_dir = new_cov_dir(a.cov or bool(a.cov_xml) or bool(a.data_keep), a.data_keep)
    res, switched = run_all(a.dir, names, cov_dir, a.jobs)
    print_slowest(res)
    bad = [r for r in res if r[1]]
    print_failures(bad)
    skipped = count_skipped(res)
    print(summary_line(names, bad, skipped, time.time() - start))
    notice = db_fixture_notice(a.dir)  # a notice only: never changes the exit code
    if notice:
        print(notice)
    warn_new_claude_changes(claude_before, main_claude_status())  # warning only: never changes the exit code
    heads = heads_after(head_before)
    branch_moved = warn_branch_changes(branch_before, main_branch_state(), switched, heads)  # a switched branch or moved head fails the run: it blocks merge-w3
    home_moved = report_home_changes(home_changed(home_before, home_snapshot(home, home_guard_paths(), home_guard_ignore(), relinks), relinks))
    skip_failed = skips_fail_run(skipped)
    cov_rc_failed = report_cov(cov_dir, HERE, a.cov_xml) if cov_dir and not a.data_keep else 0  # data kept for --combine: no report
    return int(any((bad, skip_failed, cov_rc_failed, branch_moved, home_moved)))


if __name__ == "__main__":
    sys.exit(main())
