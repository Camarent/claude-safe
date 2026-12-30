"""The main checkout's work branch: the dirty guard and the switch to the stage or feature branch."""

import itertools
import json
import logging
import os
import re
import shlex
import subprocess
import sys

from . import gitx, overload_wait, removed_defaults, worktree_base, worktree_marks
from .backlog_file import BacklogError, backlog_store, fit_text
from .configuration import (
    BACKLOG_NOTES_PATH,
    BACKLOG_PROBLEM_MAX,
    ENV_GATE_KIND,
    ENV_SCRIPT_TIMEOUT,
    GATE_KIND_MERGE,
    GATE_NOT_START_MARK,
    KNOWN_RED_BACKLOG_DONE,
    KNOWN_RED_BACKLOG_KIND,
    KNOWN_RED_BACKLOG_PROBLEM,
    KNOWN_RED_LINE,
    MISSING_BINARIES_KEY,
    MISSING_BINARY_MARK,
    ORCH_LOG,
    PREFLIGHT_DETAIL_LINES,
    PREFLIGHT_KEY,
    PREFLIGHT_MARKER,
    PREFLIGHT_MSG_MAX,
    PREFLIGHT_SOLO_IDS_MARK,
    PREFLIGHT_SOLO_KEY,
    QRUN_FAIL_HEAD_RE,
    RED_BASE_LAST_LINE,
    RED_BASE_MISSING_LINE,
    RED_BASE_TIMEOUT_LAST_LINE,
    SOLO_FAIL_LINE,
    SOLO_GREEN_LINE,
    TEST_TIMEOUT_EXIT,
    WORK_DIR,
    project,
    repo_dir,
    test_env,
)
from .configuration.languages import PYTEST
from .lang_failures import Failure, failures, ran_no_test
from .lang_tests import FILES_FIELD, fill_targets
from .util import limit_env

logger = logging.getLogger(__name__)


def dirty_block(a) -> str:
    """-> the 'blocked: ...' line when the main checkout holds uncommitted work and --allow-dirty is not given, else ''. Dry runs never block."""
    if getattr(a, "dry_run", False) or getattr(a, "allow_dirty", False):
        return ""
    return worktree_marks.dirty_report(a.dir, getattr(a, "stage", None))


def _read_marker(path):
    """-> the sha recorded in the preflight marker at PATH, '' when missing or unreadable."""
    try:
        with open(path, encoding="utf-8") as f:
            return str(json.load(f).get("head", ""))
    except (OSError, ValueError, AttributeError):
        return ""


def red_base_block(a) -> str:
    """-> the 'blocked: base is red: ...' text when a fresh start's base fails its gates, else ''. No override: the base is fixed first.
    Skipped: dry runs, the setting off, no gates, a resume (the work branch has work), and a HEAD whose gates already ran green (marker)."""
    if getattr(a, "dry_run", False):
        return ""
    from .graph_merge_fix import stage_name

    for line in removed_defaults.lines(a.dir):
        print(line, file=sys.stderr, flush=True)
    cfg = project(a.dir)
    if cfg.get(PREFLIGHT_KEY) is False:
        return ""
    repo = repo_dir(a.dir, cfg)
    root = stage_name(a).split("/phases/")[0]  # a phase stage (feature/phases/NN-x) keeps its work under the feature folder
    folder = os.path.join(a.dir, WORK_DIR, root)
    if any(ORCH_LOG in files for _, _, files in os.walk(folder)):
        return ""
    head = gitx.out(repo, "rev-parse", "HEAD", check=False)
    return _run_preflight(a, cfg, repo, folder, head)


def _run_preflight(a, cfg, repo, folder, head):
    """Run the gates (and `gates_merge`) on the base unless HEAD already ran green. -> the blocked text, '' when green."""
    from audit import final_check  # tools folder is on sys.path (pipeline is imported from there)

    cmds = final_check.commands(cfg, repo, merge=True)  # the base must pass what the merge gate will run (`gates_final` runs in the final test only)
    marker = os.path.join(folder, PREFLIGHT_MARKER)
    if not cmds or (head and _read_marker(marker) == head):
        return ""
    names = final_check.gate_names(cfg, merge=True)
    gate_list = ", ".join(names.get(c, c) for c in cmds)
    print(f"preflight: running {len(cmds)} gates on the base before planning: {gate_list}", file=sys.stderr, flush=True)
    env = {
        **limit_env(a.dir),
        **os.environ,
        **test_env(cfg, a.dir),
        ENV_GATE_KIND: GATE_KIND_MERGE,
    }  # the gates get the script time limit, not the agent-tool cap (qrun _timeout)
    results, _ = overload_wait.with_waits(
        lambda: final_check.run_all(cmds, repo, env, groups=final_check.gate_groups(cfg, repo, merge=True)),
        lambda rs: {r[1] for r in rs if r[1]} == {TEST_TIMEOUT_EXIT},
        overload_wait.host_of(a),
        a.dir,
    )
    bad = [r for r in results if r[1] != 0]
    if not bad:
        if head:
            os.makedirs(folder, exist_ok=True)
            with open(marker, "w", encoding="utf-8") as f:
                json.dump({"head": head}, f)
        return ""
    if final_check.not_started(results):  # a gate that did not start is a block of the pipeline, never a known red of the base
        return f"{GATE_NOT_START_MARK}: the base preflight did not run, fix the pipeline and relaunch\n" + final_check.report(results, names)
    ids = _known_red_ids(bad, getattr(a, "known_red", ()), names)
    if ids:
        _log_known_red(a, ids)
        return ""
    return _red_base_message(bad, names, cfg, _solo_rerun(cfg, repo, env, bad))


def _failed_tests(text) -> list[Failure]:
    """-> the failed tests that a gate output TEXT names in any runner's format, read from its full log when there is one."""
    from audit.gate_failures import full_text  # tools folder is on sys.path (pipeline is imported from there)

    return failures(re.sub(QRUN_FAIL_HEAD_RE, "", full_text(text) or text))


def _solo_cmd(template, failed) -> str:
    """-> the command that runs the FAILED tests alone: TEMPLATE with their ids or their files, packages or targets; "" when it wants files and the output
    does not name the file of each."""
    targets = list(dict.fromkeys(f.target for f in failed))
    if () in targets and FILES_FIELD in template:
        return ""
    ids = dict.fromkeys(f.id for f in failed)
    return fill_targets(template.replace(PREFLIGHT_SOLO_IDS_MARK, " ".join(shlex.quote(i) for i in ids)), targets)


def _solo_rerun(cfg, repo, env, bad):
    """-> {test id: passed alone} for the failed tests of BAD after one run of just those (their ids, or their files, packages or targets) through the
    `preflight_solo_rerun` command; None when no rerun: the template is empty, a gate timed out or could not run, a red gate named no failed test (a
    crash), or the rerun itself crashed or held no test."""
    from audit import final_check  # tools folder is on sys.path (pipeline is imported from there)

    template = cfg.get(PREFLIGHT_SOLO_KEY) or ""
    named = [_failed_tests(text) for _c, _rc, _secs, text in bad]
    if not template or not all(named) or any(rc in final_check.WARN_BAD_RC for _c, rc, _secs, _text in bad):
        return None
    failed = list(itertools.chain.from_iterable(named))
    cmd = _solo_cmd(template, failed)
    if not cmd:
        return None
    _c, rc, _secs, text = final_check.run_all([cmd], repo, env)[0]
    failing = {f.id for f in _failed_tests(text)}
    silent = not failing if rc else bool(ran_no_test(text))
    if silent or rc in final_check.WARN_BAD_RC:
        return None
    return {f.id: f.id not in failing for f in failed}


def _known_red_ids(bad, known, names):
    """-> (label, evidence) per failed gate in BAD when every gate is known: a gate whose name is in KNOWN passes by name when it printed no pytest id;
    otherwise every failed test must equal an id in KNOWN or start with one followed by "::" (a file path in KNOWN matches its tests). None otherwise (a
    crash, a timeout or an unknown id keeps the base red)."""
    from audit import final_check  # tools folder is on sys.path (pipeline is imported from there)

    if not known:
        return None
    out = []
    for c, rc, _secs, text in bad:
        if rc in final_check.WARN_BAD_RC:  # a timeout or a cannot-run gate is never known-red, even when it printed a FAILED line
            return None
        failed = _failed_tests(text)
        found = [f.id for f in failed]
        name = names.get(c, c)
        if not found or (name in known and not any(f.runner == PYTEST for f in failed)):
            if name not in known:
                return None
            out.append((name, f"gate {name}: FAILED"))
            continue
        if not all(any(i == k or i.startswith(k + "::") for k in known) for i in found):
            return None
        out.extend((i, f"FAILED {i}") for i in found)
    return out


def _log_known_red(a, ids):
    """Known-red run: one stderr line names the ids and the backlog-notes file, and one open entry of the backlog file holds the ids and the evidence. A second run on the same ids adds no second entry. IDS = (label, evidence) pairs. The preflight marker is not written by the caller. A store error is logged as a warning and the run goes on."""
    ids_text = ", ".join(label for label, _ in ids)
    print(KNOWN_RED_LINE.format(ids=ids_text, log=BACKLOG_NOTES_PATH), file=sys.stderr, flush=True)
    evidence = " | ".join(ev for _, ev in ids)
    problem = fit_text(KNOWN_RED_BACKLOG_PROBLEM.format(stage=getattr(a, "stage", ""), ids=ids_text, evidence=evidence), BACKLOG_PROBLEM_MAX)
    store = backlog_store(a.dir, os.environ)
    try:
        store.add_or_extend(KNOWN_RED_BACKLOG_KIND, problem, KNOWN_RED_BACKLOG_DONE)
    except (BacklogError, OSError) as err:
        logger.warning("known-red run %s: backlog entry not filed: %s", ids_text, err)


def _red_base_message(bad, names, cfg, solo=None):
    """-> the blocked text for the failed gates BAD: last lines per gate (TIMED OUT when rc is TEST_TIMEOUT_EXIT), then one line per SOLO id (its solo rerun verdict), the missing-binaries line and the fix hint (kept within PREFLIGHT_MSG_MAX). The last line names the first gate that failed, not timed out; only when every bad gate timed out it is the timeout line."""
    detail = []
    for c, rc, secs, text in bad:
        verdict = "TIMED OUT" if rc == TEST_TIMEOUT_EXIT else "FAILED"
        detail.append(f"gate {names.get(c, c)}: {verdict} ({secs}s)")
        detail.extend("  " + line for line in text.splitlines()[-PREFLIGHT_DETAIL_LINES:])
    tail = []
    missing = _missing_binaries("\n".join(r[3] for r in bad), cfg.get(MISSING_BINARIES_KEY, []))
    if missing:
        tail.append(RED_BASE_MISSING_LINE.format(names=", ".join(missing)))
    for test_id, passed in (solo or {}).items():
        tail.append((SOLO_GREEN_LINE if passed else SOLO_FAIL_LINE).format(id=test_id))
    failed = [r for r in bad if r[1] != TEST_TIMEOUT_EXIT]
    if failed:
        tail.append(RED_BASE_LAST_LINE.format(gate=names.get(failed[0][0], failed[0][0])))
    else:
        tail.append(RED_BASE_TIMEOUT_LAST_LINE.format(gate=names.get(bad[0][0], bad[0][0]), env=ENV_SCRIPT_TIMEOUT))
    tail_text = "\n".join(tail)
    head = "\n".join(detail)[: max(PREFLIGHT_MSG_MAX - len(tail_text) - 1, 0)]
    return f"{head}\n{tail_text}" if head else tail_text


def _missing_binaries(text, binaries):
    """-> the configured BINARIES named on a line of TEXT that carries MISSING_BINARY_MARK, in config order; [] when none."""
    named: set[str] = set()
    for line in text.splitlines():
        if MISSING_BINARY_MARK in line:
            named.update(w.strip(".,:;'\"()") for w in line.split())
    return [b for b in binaries if b in named]


def released(a, name) -> bool:
    """True when the stage's orch.jsonl holds a DONE `branch-cleanup` report: the stage branch is gone on purpose and must not be recreated."""
    from .util import read_jsonl

    log = os.path.join(a.dir, WORK_DIR, name, ORCH_LOG)
    return any(e.get("ev") == "report" and e.get("task") == "branch-cleanup" and e.get("verdict") == "DONE" for e in read_jsonl(log))


def ensure_work_branch(a, name) -> str:
    """Put the main checkout on the work branch of feature or stage `name`: create it from `branch_release` when missing (HEAD when that is missing too), switch to it, reuse it on resume. Nested git repos (worktree.nested_repos) get the same branch.
    -> '' when done or not applicable (dry run, no git repo), else a 'blocked: ...' line."""
    if getattr(a, "dry_run", False) or released(a, name):
        return ""
    from .configuration import project, release_branch, repo_dir, work_branch

    cfg = project(a.dir)
    repo = repo_dir(a.dir, cfg)

    want = work_branch(cfg, name)
    if not os.path.isdir(repo) or not _is_git(repo):
        return ""
    for r in [repo, *[os.path.join(repo, n) for n in worktree_base.nested_repos(repo)]]:
        if msg := _switch_work(r, release_branch(r, cfg), want):
            return msg if r == repo else msg.replace("blocked: ", f"blocked: nested repo {os.path.relpath(r, repo)}: ", 1)
    return ""


def _is_git(repo):
    return gitx.run(repo, "rev-parse", "--git-dir").returncode == 0


def _switch_work(repo, release, want):
    """Create `want` in one repo from `release` (HEAD when missing), switch to it. -> '' or a 'blocked: ...' line."""

    def git(*args) -> subprocess.CompletedProcess:
        return gitx.run(repo, *args)

    cur = git("symbolic-ref", "--short", "-q", "HEAD").stdout.strip()
    if cur == want:
        return ""
    if git("rev-parse", "--verify", "-q", f"refs/heads/{want}").returncode:
        start = release if git("rev-parse", "--verify", "-q", f"refs/heads/{release}").returncode == 0 else "HEAD"
        r = git("branch", want, start)
        if r.returncode:
            return f"blocked: cannot create work branch {want} from {start}: {r.stderr.strip()[:200]}"
    r = git("switch", want)
    if r.returncode:
        return f"blocked: cannot switch to work branch {want}: {r.stderr.strip()[:200]}"
    return ""
