"""plan.py check: one line per problem across Plan.md, TASKS.md, the task files and the Graph."""

import fnmatch as fnmatch  # re-exported: pre-split name of pipeline.plan_check
import glob as glob  # re-exported: pre-split name of pipeline.plan_check
import os
import re
import shutil as shutil  # re-exported: pre-split name of pipeline.plan_check
import subprocess
import sys as sys  # re-exported: pre-split name of pipeline.plan_check
from pathlib import Path

from . import gitx as gitx  # re-exported: pre-split name of pipeline.plan_check
from .ci_drift import drift
from .cite_check import _cite_msg as _cite_msg  # re-exported: pre-split name of pipeline.plan_check
from .cite_check import _resolve_bare as _resolve_bare  # re-exported: pre-split name of pipeline.plan_check
from .cite_check import cites as cites  # re-exported: pre-split name of pipeline.plan_check
from .configuration import (
    AFFECTED_WARN_PREFIX as AFFECTED_WARN_PREFIX,
)
from .configuration import (
    CARRIED_NOT_NEEDED,
    CARRIED_SECTION,
    E2E_PREFIX,
    FINAL_GATES_KEY,
    GATE_LABELS,
    GATES_KEY,
    LATER_NOTES_PATH,
    MERGE_GATES_KEY,
    PHASES_DIR,
    PLAN_FILE,
    PUBLISH_BUILD,
    PUBLISH_CWD,
    PUBLISH_FILES,
    PUBLISH_LINE_RE,
    PUBLISH_OUT,
    PUBLISH_PAGE,
    PUBLISH_RE,
    REQUEST_FILE,
    SHARED_MIN,
    SHARED_WAVE_MIN,
    TASKS_FILE,
    UI_FLAG_PREFIX,
    ConfigError,
    is_ui_path,
    project,
    publish_entries,
    registry_files_of,
    repo_dir,
)
from .configuration import (
    CITE_BACKTICK_FILE_RE as CITE_BACKTICK_FILE_RE,
)
from .configuration import (
    GENERATED_WARN_PREFIX as GENERATED_WARN_PREFIX,
)
from .configuration import (
    NEG_WARN_PREFIX as NEG_WARN_PREFIX,
)
from .configuration import (
    PREREQ_WARN_PREFIX as PREREQ_WARN_PREFIX,
)
from .configuration import (
    SCOPE_TEST_RE as SCOPE_TEST_RE,
)
from .configuration import (
    SKIP_GATE_WARN_PREFIX as SKIP_GATE_WARN_PREFIX,
)
from .configuration import (
    TESTCMD_WARN_PREFIX as TESTCMD_WARN_PREFIX,
)
from .configuration import (
    WEBTEST_WARN_PREFIX as WEBTEST_WARN_PREFIX,
)
from .configuration import (
    WORK_DIR as WORK_DIR,
)
from .configuration import (
    ui_paths as ui_paths,  # re-exported: pre-split name of pipeline.plan_check
)
from .configuration.release import release_enabled
from .no_line_cites import check_no_line_cites
from .plan_check_task import (
    _CODE_SPAN as _CODE_SPAN,
)
from .plan_check_task import (  # re-exported: callers and tests import the per-task checks from pipeline.plan_check
    ANCHOR_RE as ANCHOR_RE,
)
from .plan_check_task import (
    CITE_LINE_FIELDS as CITE_LINE_FIELDS,
)
from .plan_check_task import (
    CREATE_RE as CREATE_RE,
)
from .plan_check_task import (
    LEAD_MARK as LEAD_MARK,
)
from .plan_check_task import (
    MAX_WARNINGS as MAX_WARNINGS,
)
from .plan_check_task import (
    PATH_FIELD_RE as PATH_FIELD_RE,
)
from .plan_check_task import (
    RELATIVE_WORK_RE as RELATIVE_WORK_RE,
)
from .plan_check_task import (
    SKIP_DIRS as SKIP_DIRS,
)
from .plan_check_task import (
    SYMBOL_RE as SYMBOL_RE,
)
from .plan_check_task import (
    TEST_FILE_RE as TEST_FILE_RE,
)
from .plan_check_task import (
    WARN_COUNT_RE as WARN_COUNT_RE,
)
from .plan_check_task import (
    WORK_OUTPUT_RE as WORK_OUTPUT_RE,
)
from .plan_check_task import (
    _created_names as _created_names,
)
from .plan_check_task import (
    _exists_hit as _exists_hit,
)
from .plan_check_task import (
    _in_tree as _in_tree,
)
from .plan_check_task import (
    _in_work_root as _in_work_root,
)
from .plan_check_task import (
    _lint as _lint,
)
from .plan_check_task import (
    _repo_prefixed as _repo_prefixed,
)
from .plan_check_task import (
    _repo_root as _repo_root,
)
from .plan_check_task import (
    _resolve_short as _resolve_short,
)
from .plan_check_task import (
    _suffix_matches as _suffix_matches,
)
from .plan_check_task import (
    _task_symbols as _task_symbols,
)
from .plan_check_task import (
    _unplanned_test_files as _unplanned_test_files,
)
from .plan_check_task import (
    _work_root as _work_root,
)
from .plan_check_task import (
    _workspace as _workspace,
)
from .plan_check_task import (
    check_affected_missing as check_affected_missing,
)
from .plan_check_task import (
    check_affected_pins as check_affected_pins,
)
from .plan_check_task import (
    check_cite_exists as check_cite_exists,
)
from .plan_check_task import (
    check_denied_commands as check_denied_commands,
)
from .plan_check_task import (
    check_exists as check_exists,
)
from .plan_check_task import (
    check_git_paths as check_git_paths,
)
from .plan_check_task import (
    check_refs as check_refs,
)
from .plan_check_task import (
    check_repo_prefix as check_repo_prefix,
)
from .plan_check_task import (
    check_test_commands as check_test_commands,
)
from .plan_check_task import (
    check_test_globs as check_test_globs,
)
from .plan_check_task import (
    check_test_quoting as check_test_quoting,
)
from .plan_check_task import (
    check_test_refs as check_test_refs,
)
from .plan_check_task import (
    check_warning_count as check_warning_count,
)
from .plan_check_task import (
    check_work_paths as check_work_paths,
)
from .plan_check_task import (
    is_lead_verified as is_lead_verified,
)
from .plan_check_task import (
    lead_verified_lines as lead_verified_lines,
)
from .plan_check_task import (
    repo_of as repo_of,
)
from .plan_collect import collect_problems
from .plan_commands import command_findings
from .plan_depends import depends_line_problems
from .plan_docs_counts import check_docs_counts
from .plan_files import (
    PATH_DIRS as PATH_DIRS,  # re-exported: pre-split name of pipeline.plan_check
)
from .plan_files import (
    PATH_NAME as PATH_NAME,  # re-exported: pre-split name of pipeline.plan_check
)
from .plan_files import (
    checklist_items,
    declared_ui,
    is_later_phase,
    is_mid_phase,
    overlap,
    phases_ordered,
    plan_path,
    read_entries,
    read_phases,
    started_tasks,
    task_path_modes,
    task_paths,
    tasks_path,
    wave_conflict,
)
from .plan_files import (
    paths_in as paths_in,  # re-exported: pre-split name of pipeline.plan_check
)
from .plan_gatemode import check_gate_modes
from .plan_kinds import check_kinds
from .plan_lint import (
    classify_shared,
    shared_file_errors,
    test_env_errors,
    ux_vars_errors,
)
from .plan_marker_select import check_empty_marker
from .plan_needs import check_needs
from .plan_openapi_pin import check_openapi_pin
from .plan_outputs import check_worktree_paths
from .plan_parallel import PARALLEL_WARN_PREFIX as PARALLEL_WARN_PREFIX
from .plan_parallel import parallel_candidates
from .plan_problem import ERROR, Problem
from .plan_ptest import ptest_selector_problems
from .plan_quotes import check_quotes
from .plan_regex_clause import check_regex_clause
from .plan_report import check_report_validator, check_type_inputs
from .plan_required_checks import check_required_checks
from .plan_research_hint import check_research_hint
from .plan_rules import (
    _same,
    acceptance_problems,
    check_affected_tests,
    check_docs_target,
    check_docs_wave,
    check_gate_mentions,
    check_generated_paths,
    check_negative_tag,
    check_nested_repo_paths,
    check_new_test_run,
    check_open_edit,
    check_skip_gate,
    check_task_size,
    check_unlisted_prereq,
    check_webtest_paths,
    check_webtest_type,
    done_when_problems,
    dryrun_missing_problems,
    git_state,
    manual_tag,
    per_file_problems,
    protected_gates,
    reads_as_prose,
    release_flag_problems,
)
from .plan_rules import (
    _transitive_deps as _transitive_deps,  # re-exported: pre-split name of pipeline.plan_check
)
from .plan_rules import (
    nested_repo as nested_repo,  # re-exported: pre-split name of pipeline.plan_check
)
from .plan_testcmd import (
    check_bare_test_runner,
    check_cov_test,
    check_gate_usage,
    check_grep_case,
    check_qrun_operator,
    check_test_ban,
    check_test_chain,
    check_timing_guard,
    check_unittest_path,
)
from .plan_testroot import check_vitest_root
from .plan_testwrap import check_test_wrap
from .plan_toolblock import check_toolblock
from .plan_toolcmd import check_toolcmd
from .plan_wiring import check_wiring
from .shellwords import split_commands as split_commands  # re-exported: pre-split name of pipeline.plan_check
from .stagedir import workspace_of as workspace_of  # re-exported: pre-split name of pipeline.plan_check
from .task_text import has_e2e_task
from .tasks import parse_flags, parse_tasks
from .util import TOOLS as TOOLS  # re-exported: pre-split name of pipeline.plan_check
from .util import read_text
from .ux_flows import covering, flows_file, flows_rel, path_problem, variables
from .ux_flows import read as read_flows
from .worktree import nested_repos as nested_repos  # re-exported: pre-split name of pipeline.plan_check


def _preflight_denied(d):
    v = project(_workspace(d)).get("preflight_denied")
    return v if isinstance(v, list) else []


def _task_file_problems(d, e, ents, repo, gates, git, produced, rows=None):
    """Problems of one entry: its task file (lint, anchors) and its dependencies. ROWS (optional) are the parse_tasks rows: they carry the ops-N `manual` text the Inputs check reads."""
    probs: list[str] = []
    f = os.path.join(d, e["id"] + ".md")
    probs += (
        [f"{e['id']}: missing {f}"]
        if not os.path.exists(f)
        else [f"{e['id']}: {m}" for m in _lint(read_text(f), repo, git)]
        + check_refs(d, e["id"], repo)
        + depends_line_problems(d, [e], ents)
        + check_test_refs(d, e["id"], repo)
        + check_test_globs(d, e["id"], repo)
        + check_toolcmd(d, e["id"], repo)
        + check_affected_missing(d, e["id"], repo)
        + check_affected_pins(d, e["id"], repo)
        + check_exists(d, e["id"], repo)
        + check_cite_exists(d, e["id"], repo, ents)
        + ptest_selector_problems(d, e["id"], repo)
        + collect_problems(d, e["id"], repo)
        + check_test_quoting(d, e["id"])
        + check_test_commands(d, e["id"], repo, produced)
        + check_git_paths(d, e["id"], repo)
        + check_repo_prefix(d, e["id"], repo)
        + check_warning_count(d, e["id"])
        + check_denied_commands(d, e["id"], _preflight_denied(d))
        + check_bare_test_runner(d, e["id"], _workspace(d))
        + check_empty_marker(d, e["id"], _workspace(d))
        + check_test_ban(d, e["id"], _workspace(d))
        + check_openapi_pin(d, e, ents, _workspace(d))
        + check_test_wrap(d, e["id"], _workspace(d))
        + check_required_checks(d, e["id"], repo, _workspace(d))
        + check_qrun_operator(d, e["id"])
        + check_test_chain(d, e["id"])
        + check_unittest_path(d, e["id"])
        + check_cov_test(d, e["id"])
        + check_timing_guard(d, e["id"], repo)
        + check_grep_case(d, e["id"])
        + check_gate_usage(d, e["id"], _workspace(d))
        + check_regex_clause(d, e["id"], repo)
        + check_vitest_root(d, e["id"], _workspace(d))
        + check_kinds(d, e, ents, repo)
        + check_worktree_paths(d, e["id"], repo)
        + check_task_size(d, e["id"])
        + check_type_inputs(d, e["id"], repo, _workspace(d), ents if rows is None else rows)
        + check_report_validator(d, e["id"])
        + check_nested_repo_paths(d, e["id"], repo, project(_workspace(d)).get("nested_repo_dir_prefix") or "")
        + check_negative_tag(d, e["id"])
        + check_skip_gate(d, e["id"])
        + check_webtest_type(d, e["id"])
        + check_webtest_paths(d, e["id"], repo)
        + check_generated_paths(d, e["id"], repo)
        + check_new_test_run(d, e["id"], repo)
        + check_affected_tests(d, e["id"], repo)
        + check_unlisted_prereq(d, e, ents)
        + check_docs_wave(d, e, ents)
        + check_docs_counts(d, e["id"])
        + check_no_line_cites(d, e["id"])
        + check_open_edit(d, e["id"], project(_workspace(d)).get("nested_repo_dir_prefix") or "")
        + check_gate_mentions(d, e["id"], gates)
        + per_file_problems(d, e["id"])
        + dryrun_missing_problems(d, e["id"])
        + test_env_errors(d, e["id"], repo)
    )
    for dep in e["depends"]:
        dw = next((x["wave"] for x in ents if x["id"] == dep), None)
        if dw is None:
            probs.append(f"{e['id']}: depends on missing {dep}")
        elif dw >= e["wave"]:
            probs.append(f"{e['id']}: depends on {dep} (wave {dw}) but runs in wave {e['wave']} (cycle or bad order)")
    return probs


def _overlap_problems(d, ents):
    """One problem per pair of same-wave tasks whose Predicted paths conflict (plan_files.wave_conflict). Each task file is read once; only tasks of one wave are compared."""
    modes = {e["id"]: task_path_modes(d, e["id"]) for e in ents}
    waves: dict = {}
    for e in ents:
        waves.setdefault(e["wave"], []).append(e)
    probs = []
    for x in ents:
        peers = waves[x["wave"]]
        for y in peers[peers.index(x) + 1 :]:
            ov = wave_conflict(modes[x["id"]], modes[y["id"]])
            if ov:
                probs.append(
                    f"{x['id']} and {y['id']} share paths in wave {x['wave']}: {ov[0]} / {ov[1]} (same-file tasks never share a wave unless the file is .jsonl/.tsv/.csv/.ndjson and both list it as `(rows)`; a `(mass)` or unannotated entry never shares: make one depend on the other, `plan.py task --depends N`, so it runs in a later wave)"
                )
    return probs


def _listings(d, ents):
    """-> {path: [(task id, mode)]} over the Predicted paths of the stage's tasks."""
    users: dict[str, list[tuple[str, str]]] = {}
    for e in ents:
        for f, mode in dict.fromkeys(task_path_modes(d, e["id"])):
            users.setdefault(f, []).append((e["id"], mode))
    return users


def shared_warnings(d, ents) -> list[str]:
    """`shared:` warning (never fails a check), once per file and wave where SHARED_WAVE_MIN or more tasks of that one wave list it: those tasks must run in one wave, so they chain or collide. Tasks of different waves never share a wave, so they give no warning. A file listed by SHARED_MIN or more tasks that is a `shared-file:` error is left to that error. Silent for a line-based file all its tasks of the wave list as `(rows)`, and for a directory or glob entry (plan_lint.classify_shared)."""
    waves = {e["id"]: e["wave"] for e in ents}
    out = []
    for f, es in _listings(d, ents).items():
        if len(es) >= SHARED_MIN and classify_shared(f, [m for _, m in es]) == "error":
            continue
        for wave in sorted({waves[t] for t, _ in es}):
            same = [(t, m) for t, m in es if waves[t] == wave]
            if not classify_shared(f, [m for _, m in same], SHARED_WAVE_MIN):
                continue
            ids = ", ".join(t for t, _ in same)
            out.append(
                f"shared: {f} is listed by {ids} ({len(same)} tasks in wave {wave}): give it one owner task or per-feature files so they can share a wave; for a data file, splitting it into per-topic files as its own mass task first lets the rest run in parallel (planning.md: shared registry files)"
            )
    return out


def registry_problems(d, ents) -> list[str]:
    """-> a problem for each task whose text matches a pipeline.json `registry_files` rule but whose Predicted paths lack the registry file: two such tasks in one wave would both edit it (one lists it, the other does not, so the overlap rule never saw them) and conflict at the merge. Listing it makes the overlap rule give them separate waves."""
    try:
        rules = registry_files_of(project(_workspace(d)))
    except ConfigError:
        return []
    out = []
    for e in ents:
        text = read_text(os.path.join(d, f"{e['id']}.md"))
        listed = task_paths(d, e["id"])
        out += [
            f"{e['id']}: its text matches the `registry_files` rule `{r['when']}` but Predicted paths does not list {r['path']}: list it (tasks that edit it never share a wave)"
            for r in rules
            if re.search(r["when"], text, re.I) and not any(_same(p, r["path"]) for p in listed)
        ]
    return out


def _stage_produced(d, ents):
    """-> every Predicted path of the stage's tasks: the paths a command of the stage may name because the plan makes them."""
    return [p for e in ents for p in task_paths(d, e["id"])]


PUBLISH_PROBLEM_PREFIX = "publish: "
PUBLISH_RECIPE_PREFIX = "publish-recipe: "


def _publish_scope(entry):
    """-> the paths whose change republishes ENTRY: its cwd dir, the path arguments of its build command (the course or app folder it builds, a build script), its page and its published files. A build argument may sit below the cwd, so the cwd alone misses a nested-repo folder."""
    scope = [entry[PUBLISH_PAGE], *entry[PUBLISH_FILES].values()]
    cwd = entry[PUBLISH_CWD].strip("./")
    if cwd:
        scope = [cwd]
    for word in entry[PUBLISH_BUILD].split():
        path = word.removeprefix("./").rstrip("/")
        if "/" in path and not word.startswith(("-", "/")) and PUBLISH_OUT not in word:  # a bare word (`./tool`) is a script the cwd covers
            scope.append(path)
    return scope


def _feature_paths(d, ents):
    """-> the Predicted paths of this stage, and of every phase of its feature (a PUBLISH line sits in the last phase, the paths of the course may be in an earlier one)."""
    paths = _stage_produced(d, ents)
    root = feature_root(d)
    for t in tasks_files(root)[1:]:
        pd = os.path.dirname(t)
        if os.path.abspath(pd) != os.path.abspath(d):
            paths += [p for e in read_entries(pd) for p in task_paths(pd, e["id"])]
    return paths


def publish_problems(d, ents) -> list[str]:
    """-> [`publish:` problem] when the stage (not a mid phase) or its feature changes paths of a `publish` entry of pipeline.json and no TASKS.md of the feature carries a `PUBLISH:` line or the flag `no-publish`: the republish step would not run and the artifact stays stale. A bad publish config yields none."""
    try:
        entries = publish_entries(project(_workspace(d)))
    except ConfigError:
        return []
    if is_mid_phase(tasks_path(d)):
        return []  # the last phase republishes; its check sees every phase's paths
    files = tasks_files(feature_root(d))
    if any(publish_urls(read_text(t)) or not parse_flags(t)["publish"] for t in files):
        return []
    paths = _feature_paths(d, ents)
    hit = sorted(u for u, e in entries.items() if any(_same(p, s) for p in paths for s in _publish_scope(e)))
    if not hit:
        return []
    return [
        f"{PUBLISH_PROBLEM_PREFIX}the plan changes paths of the `publish` entry {', '.join(hit)} but no TASKS.md has a `PUBLISH: <url>` line: add it so the artifact is republished, or set `flags: no-publish` when the artifact must stay as it is"
    ]


def publish_recipe_problems(d) -> list[str]:
    """-> [`publish-recipe:` problem] for each URL of a `PUBLISH:` line in the stage TASKS.md that has no `publish` recipe in pipeline.json (the republish step cannot build it). A bad publish config yields none."""
    try:
        entries = publish_entries(project(_workspace(d)))
    except ConfigError:
        return []
    missing = sorted(publish_urls(read_text(tasks_path(d))) - set(entries))
    if not missing:
        return []
    return [f"{PUBLISH_RECIPE_PREFIX}PUBLISH: {', '.join(missing)} has no `publish` recipe in pipeline.json: add the entry, or drop the line"]


UX_FLOWS_WARN_PREFIX = "ux-flows: "  # a warning line: never fails a check (errors_of)


def ux_flows_findings(d, ents, repo) -> list[str]:
    """-> problems for the configured `ux_flows` file (missing and not made by the plan, or invalid) and a `ux-flows:` warning naming the UI files of the plan that no flow covers. [] when none is configured."""
    cfg = project(_workspace(d))
    v = variables(read_text(tasks_path(d)))
    path, rel = flows_file(repo, cfg, v), flows_rel(cfg, v)
    if not path or "<" in rel:
        return []  # none configured, or a `<name>` placeholder the stage does not fill (UX-VARS): nothing to check yet
    if path_problem(rel):
        return [f"ux_flows: {path_problem(rel)}"]
    produced = _stage_produced(d, ents)
    if not os.path.exists(path):
        return [] if any(_same(p, rel) for p in produced) else [f"ux_flows: {rel} is missing in the repo and no task creates it"]
    flows, probs = read_flows(path)
    if probs:
        return [f"ux_flows: {p}" for p in probs]
    return _uncovered_ui_warning(cfg, rel, produced, flows)


def _uncovered_ui_warning(cfg, rel, produced, flows) -> list[str]:
    """-> the `ux-flows:` warning naming the UI files of the plan that no flow covers, [] when all are covered."""
    changed = [p for p in produced if is_ui_path(p, cfg) and not _same(p, rel)]
    _, loose = covering(flows, changed)
    if not loose:
        return []
    return [
        f"{UX_FLOWS_WARN_PREFIX}UI files of the plan that no flow of {rel} covers: {', '.join(sorted(set(loose))[:5])}: add a flow (or a `covers` glob) in the same task, or the audit reports them UNVERIFIED"
    ]


def ui_e2e_problems(d, ents) -> list[str]:
    """-> the `e2e:` error when TASKS.md has the `ui` flag and no task of the last wave has a Done line naming an end-to-end flow against a real server or browser (E2E_DONE_RE). [] for a stage without the ui flag or without tasks."""
    if not ents or not parse_flags(tasks_path(d))["ui"]:
        return []
    if has_e2e_task(d, ents, last_wave_only=True):
        return []
    last = max(e["wave"] for e in ents)
    return [
        f"{E2E_PREFIX} ui stage: no task in its last wave (W{last}) has a Done line naming an end-to-end flow against a real server or browser: add a final e2e task"
    ]


def ui_flag_problems(d, ents) -> list[str]:
    """-> one `ui-flag:` error per task whose `UI:` line disagrees with its Predicted paths or its title: `UI: no` while a Predicted path passes is_ui_path, or a title with `UI: yes` while the task file says `UI: no`. A task with no `UI:` line is not checked."""
    cfg = project(_workspace(d))
    probs = []
    for e in ents:
        declared = declared_ui(read_text(os.path.join(d, e["id"] + ".md")))
        ui_files = [p for p in task_paths(d, e["id"]) if is_ui_path(p, cfg)]
        if declared == "no" and ui_files:
            probs.append(f"{UI_FLAG_PREFIX} {e['id']}: UI: no but a Predicted path is a UI file ({', '.join(ui_files)}): set UI: yes")
        if declared == "no" and re.search(r"\bUI\s*:\s*yes\b", e["title"], re.I):
            probs.append(f"{UI_FLAG_PREFIX} {e['id']}: the title says UI: yes but the task file does not: set UI: yes in the task file")
    return probs


def _limit_problems(d, ents):
    """-> [max_tasks problem, phase-size problem] when more tasks than a limit have not started (started tasks do not count: a running phase can take a fix task). A stage outside a phases/ folder is also held to `phase_size`. Counts what the runner counts (`parse_tasks`: also table rows and `ops-N` steps), not only the plan.py bullets ENTS."""
    cfg = project(_workspace(d))
    limit, size = int(cfg.get("max_tasks") or 0), int(cfg.get("phase_size") or 0)
    if not limit and not size:
        return []
    began = started_tasks(d)
    waiting = [t for t in parse_tasks(tasks_path(d)) if t["id"] not in began] or [e for e in ents if e["id"] not in began]
    probs = []
    msg = limit_problem(d, len(waiting))
    if msg:
        probs.append(msg)
    if size and len(waiting) > size and os.path.basename(os.path.dirname(os.path.normpath(d))) != PHASES_DIR:
        probs.append(
            f"phase-size: {len(waiting)} tasks not yet started in a stage outside phases/, the phase_size is {size}: split the work into phases (Plan.md) or keep the stage at {size} tasks"
        )
    return probs


def limit_problem(d, waiting_count) -> str:
    """-> the max_tasks message when WAITING_COUNT tasks not yet started would exceed the limit, "" when within it (or no limit set)."""
    limit = int(project(_workspace(d)).get("max_tasks") or 0)
    if not limit or waiting_count <= limit:
        return ""
    return f"{waiting_count} tasks not yet started in one stage, the limit is {limit} (max_tasks): merge tasks, or split the work into phases (Plan.md) or two stages"


def check_stage(d, repo=None) -> tuple[int, list[str]]:
    """-> (task count, problems)."""
    if not os.path.exists(tasks_path(d)):
        return 0, [f"{tasks_path(d)} missing"]
    probs, ents = [], read_entries(d)
    probs += _limit_problems(d, ents)
    probs += check_docs_target(tasks_path(d), _workspace(d))
    repo = repo or _repo_root(d)
    probs += check_gate_modes(_workspace(d), repo)
    rows = parse_tasks(tasks_path(d))
    parsed = {t["id"]: t for t in rows}
    ids = {e["id"] for e in ents}
    for e in ents:
        if parsed.get(e["id"], {}).get("wave") != e["wave"]:
            probs.append(f"{e['id']}: Graph wave does not match wave W{e['wave']}")
    for t in parsed:
        if t not in ids:
            probs.append(f"{t}: TASKS.md entry not in plan.py format")
    gates = protected_gates(_workspace(d), project(_workspace(d)))
    git = git_state(repo, [p for e in ents for p in task_paths(d, e["id"])])
    produced = _stage_produced(d, ents)
    for e in ents:
        probs += _task_file_problems(d, e, ents, repo, gates, git, produced, rows)
        probs += check_needs(d, e["id"], repo)
    probs += publish_recipe_problems(d)
    return len(ents), probs + _overlap_problems(d, ents) + _carried_problems(d, ents) + publish_problems(d, ents) + shared_warnings(
        d, ents
    ) + parallel_candidates(d, ents) + shared_file_errors(_listings(d, ents)) + ux_vars_errors(d, repo) + ux_flows_findings(d, ents, repo) + registry_problems(
        d, ents
    ) + check_research_hint(d, ents) + check_wiring(d, ents) + check_toolblock(d, ents) + check_quotes(d, ents) + ui_e2e_problems(d, ents) + ui_flag_problems(
        d, ents
    )


def _carried_problems(d, ents):
    """A phase after the first: TASKS.md needs a `## Carried from earlier phases` section; each bullet in it names a task of this stage or says `not needed: reason`.
    The later-notes file (workspace root) adds: each of its bullets naming a path of this stage needs such a bullet too (`carried-notes:`)."""
    if not is_later_phase(tasks_path(d)):
        return []
    heading = f"## {CARRIED_SECTION}"
    lines = Path(tasks_path(d)).read_text(encoding="utf-8", errors="replace").splitlines()
    if heading not in lines:
        missing = f"{heading} section missing: list each item carried from earlier phases as a task or `{CARRIED_NOT_NEEDED} reason`"
        return [missing, *_later_notes_problems(d, ents, [])]
    body = []
    for x in lines[lines.index(heading) + 1 :]:
        if x.startswith("## "):
            break
        if x.startswith("- "):
            body.append(x)
    if not body:
        empty = f"{heading} section has no items: write one `- task-N ...` or `- {CARRIED_NOT_NEEDED} reason` line per carried item"
        return [empty, *_later_notes_problems(d, ents, [])]
    ids = {e["id"] for e in ents}
    probs = [f"{heading}: `{x[2:]}` is neither a task of this stage nor `{CARRIED_NOT_NEEDED} reason`" for x in body if not _carried_ok(x, ids)]
    return probs + _later_notes_problems(d, ents, [x for x in body if _carried_ok(x, ids)])


def _carried_ok(x, ids) -> bool:
    """True when a Carried bullet X names a task of the stage (IDS) or says `not needed: reason`."""
    if CARRIED_NOT_NEEDED in x and x.split(CARRIED_NOT_NEEDED, 1)[1].strip():
        return True
    return any(t in ids for t in re.findall(r"task-\d+", x))


def _later_notes_problems(d, ents, ok_bullets) -> list[str]:
    """Each bullet of the later-notes file that names a path (or its file name) of this stage's tasks needs one valid Carried bullet (OK_BULLETS); the file absent gives none.
    The match is count-based: Carried bullets name no path, so N valid bullets cover N notes items and the rest are flagged."""
    path = os.path.join(_workspace(d), LATER_NOTES_PATH)
    if not os.path.isfile(path):
        return []
    items = [x for x in Path(path).read_text(encoding="utf-8", errors="replace").splitlines() if x.startswith("- ")]
    named = _notes_naming_paths(d, ents, items)
    return [
        f"carried-notes: `{x[2:]}` names a path of this stage: add a `- task-N ...` or `- {CARRIED_NOT_NEEDED} reason` line to `## {CARRIED_SECTION}`"
        for x in named[len(ok_bullets) :]
    ]


def _notes_naming_paths(d, ents, items) -> list[str]:
    """-> the later-notes bullets that name a path (or its file name) of this stage's tasks, in file order."""
    paths = {p for e in ents for p in task_paths(d, e["id"]) if p}
    # whole-token match of the path or its file name, never a substring (`a` must not match `data`)
    names = {n for p in paths for n in (p, os.path.basename(p)) if n}
    return [x for x in items if any(re.search(rf"(?<![\w.-]){re.escape(n)}(?![\w-])", x) for n in names)]


GATE_RE = re.compile(r"^gate:\s*(uncertainty gate|owner step or real-data run|separate repo|30-task cap)\b", re.I)
MIN_PHASE, MAX_COMBINED = 10, 25


def errors_of(probs) -> list[str]:
    """PROBS whose kind is an error in plan_problem.KIND_LEVELS: the warning kinds (`combine:`, `size:`, `neg:`, `tests-use:`, ...) never fail a check; an unknown kind is an error."""
    return [p for p in probs if Problem.parse(p).level == ERROR]


def ci_drift_warnings(d) -> list[str]:
    """-> [`ci-drift:` problem, an error in cs-plan check] for the project that owns .work folder D (see ci_drift.drift; a bad config yields none)."""
    ws = _workspace(d)
    try:
        cfg = project(ws)
        repo = repo_dir(ws, cfg)
        return [f"ci-drift: {w}" for w in drift(repo, cfg)]
    except ValueError:
        return []


def phase_size_problems(phases) -> list[str]:
    """Mechanical plan-size rules over Plan.md: one phase = a stage (error); an estimate < 10 needs a valid `gate:` line (error); adjacent ungated phases whose estimates sum <= 25 (`combine:` warning)."""
    probs = ["Plan.md has one phase: this should be a stage, use stage-init"] if len(phases) == 1 else []
    gated = [bool(GATE_RE.match(p["goal"])) for p in phases]
    for p, g in zip(phases, gated, strict=True):
        if 0 < p["tasks"] < MIN_PHASE and not g:
            probs.append(
                f"{p['dir']}: estimate {p['tasks']} tasks (< {MIN_PHASE}) and the goal has no valid `gate: <reason>` line (uncertainty gate | owner step or real-data run | separate repo | 30-task cap)"
            )
    for i in range(1, len(phases)):
        x, y = phases[i - 1], phases[i]
        if x["tasks"] and y["tasks"] and not gated[i - 1] and not gated[i] and x["tasks"] + y["tasks"] <= MAX_COMBINED:
            probs.append(
                f"combine: {x['dir']} and {y['dir']} have no gate and {x['tasks'] + y['tasks']} estimated tasks together (<= {MAX_COMBINED}): make them one phase"
            )
    return probs


def is_shell(cmd) -> bool:
    """True when CMD parses as a shell command (`sh -n`); a sentence with `;` or `(` does not."""
    return subprocess.run(["sh", "-n", "-c", cmd], capture_output=True, check=False).returncode == 0


def _done_when_files(a, p, d):
    """Problems for the `done_when` files of phase P (folder D): see plan_rules.done_when_problems."""
    if not p["done_when"]:
        return []
    produced, lead = [], ""
    if os.path.exists(tasks_path(d)):
        lead = "\n".join(line for line in read_text(tasks_path(d)).splitlines() if re.search(r"\bops-\d+", line))
        produced = [x for e in read_entries(d) for x in task_paths(d, e["id"])]
    return done_when_problems(p, repo_dir(a.dir, project(a.dir)), produced, lead)


BUMP_PHASE = re.compile(r"(?i)\bbump\b[^|]*(\d+\.\d+\.\d+|version|changelog)|\bversion bump\b|\brelease v?\d+\.\d|\btag v\d")


def _done_when_commands(a, p, d):
    """Problems and `cmd:` warnings for the command of the done_when cell of phase P (a shell command only): its executable and path arguments must exist or be made by the plan."""
    if not p["done_when"] or not is_shell(p["done_when"]):
        return []
    produced = list(p["paths"])
    if os.path.exists(tasks_path(d)):
        produced += [x for e in read_entries(d) for x in task_paths(d, e["id"])]
    return command_findings(f"{p['dir']} done_when", p["done_when"], repo_dir(a.dir, project(a.dir)), produced)


def _gate_command_problems(a):
    """Problems for the pipeline.json gate commands: each `cmd` runs in the repo, so its executable and path arguments must exist."""
    cfg = project(a.dir)
    repo = repo_dir(a.dir, cfg)
    return [
        m
        for key in (GATES_KEY, MERGE_GATES_KEY, FINAL_GATES_KEY)
        for g in cfg.get(key) or []
        for m in command_findings(f"pipeline.json {GATE_LABELS[key]} `{g['name']}`", g["cmd"], repo)
    ]


def _bump_phase_problems(a, phases):
    if not release_enabled(project(a.dir)):
        return []
    return [
        f"{p['dir']}: plans a version bump or release, but pipeline.json has release_script: the finish phase bumps (target = the vX.Y.Z in the Plan.md goal) and tags itself; drop this phase"
        for p in phases
        if BUMP_PHASE.search(p["dir"] + " " + p["goal"])
    ]


def _done_when_shape_problems(a, p):
    """Problems for the done_when cell of phase P: empty, not a shell command, a sentence, or a leading cd into the repo. `MANUAL: <check>` is accepted as a manual check."""
    if not p["done_when"]:
        return [f"{p['dir']}: no done_when"]
    rest = manual_tag(p["done_when"])
    if rest is not None:
        return [] if rest else [f"{p['dir']}: done_when `MANUAL:` needs the check text after the colon"]
    probs = []
    if not is_shell(p["done_when"]):
        probs.append(f"{p['dir']}: done_when is not a shell command (`sh -n` fails): write one command, not a sentence")
    elif reads_as_prose(p["done_when"]):
        probs.append(f"{p['dir']}: done_when reads as a sentence, not a command: write the command that proves it, or `MANUAL: <what to check>`")
    repo = project(a.dir).get("repo") or ""
    if repo and re.match(rf"\s*cd\s+{re.escape(repo)}\b", p["done_when"]):
        probs.append(f"{p['dir']}: done_when starts with `cd {repo}` but the driver already runs it in {repo}: drop the cd")
    return probs


def _phase_link_problems(p, earlier):
    """Problems for phase P against the phases listed before it: shared paths, unknown or later depends."""
    probs = []
    for q in earlier:
        ov = overlap(p["paths"], q["paths"])
        if ov and not phases_ordered([*earlier, p], p["dir"], q["dir"]):
            probs.append(f"{p['dir']} and {q['dir']} share paths: {ov[0]} / {ov[1]}")
    for dep in p["depends"]:
        if not any(dep in (q["dir"], q["dir"][3:]) for q in earlier):
            probs.append(f"{p['dir']}: depends on unknown or later phase {dep}")
    return probs


def _phase_problems(a, p, d, earlier):
    """-> (task count, problems) for phase P in folder D."""
    probs = _done_when_shape_problems(a, p)
    if manual_tag(p["done_when"]) is None:
        probs += _done_when_files(a, p, d) + _done_when_commands(a, p, d)
    if not os.path.isdir(d):
        probs.append(f"{p['dir']}: folder {d} missing")
    probs += _phase_link_problems(p, earlier)
    if not os.path.exists(tasks_path(d)):
        return 0, probs
    k, pr = check_stage(d)
    return k, probs + [f"{p['dir']}/{m}" for m in pr]


def _plan_head_problems(a, phases):
    """Problems for Plan.md itself: phase sizes, the acceptance checklist."""
    probs = phase_size_problems(phases)
    if not checklist_items(read_text(plan_path(a))):
        probs.append("Plan.md: `## Acceptance checklist` is missing or empty: one `- cmd:` or `- eyes:` line per checkable end-state item")
    return probs + acceptance_problems(read_text(plan_path(a)), repo_dir(a.dir, project(a.dir))) + _gate_command_problems(a)


def check_feature(a, fdir) -> tuple[int, list[str]]:
    """-> (task count, problems) for Plan.md and every phase folder with a TASKS.md."""
    phases = read_phases(a)
    if not phases and not os.path.exists(os.path.join(fdir, PLAN_FILE)):
        return 0, [f"{fdir}/Plan.md missing"]
    probs, n = _plan_head_problems(a, phases), 0
    for i, p in enumerate(phases):
        k, pr = _phase_problems(a, p, os.path.join(fdir, "phases", p["dir"]), phases[:i])
        n += k
        probs += pr
    probs += _bump_phase_problems(a, phases)
    mds = [t for t in (tasks_path(os.path.join(fdir, "phases", p["dir"])) for p in phases) if os.path.exists(t)]
    return n, probs + release_flag_problems(mds)


def publish_urls(text) -> set[str]:
    """-> the set of whole URLs on every `PUBLISH:` line of text."""
    return {u for line in re.findall(PUBLISH_LINE_RE, text, re.I | re.M) for u in re.split(r"[\s,;]+", line) if u}


def feature_root(d) -> str:
    """-> the feature folder of D: D itself, or the folder above `phases/` for a phase stage."""
    parent = os.path.dirname(d)
    return os.path.dirname(parent) if os.path.basename(parent) == "phases" else d


def tasks_files(root) -> list[str]:
    """-> the TASKS.md paths of the feature folder ROOT: its own, then one per phase."""
    out = [os.path.join(root, TASKS_FILE)]
    phases = os.path.join(root, "phases")
    if os.path.isdir(phases):
        out += [os.path.join(phases, p, TASKS_FILE) for p in sorted(os.listdir(phases))]
    return out


def publish_problems_in(root, goal) -> list[str]:
    """-> problem when the request GOAL has a `PUBLISH:` line that no TASKS.md under ROOT carries (the driver's republish step reads only TASKS.md)."""
    if not re.search(PUBLISH_RE, goal, re.I | re.M):
        return []
    have = set().union(*(publish_urls(read_text(t)) for t in tasks_files(root)))
    missing = sorted(publish_urls(goal) - have)
    if not missing:
        return []
    return [
        f"{TASKS_FILE}: the request's `PUBLISH:` line names {', '.join(missing)}; copy it verbatim into {TASKS_FILE} (the republish step reads only that file)"
    ]


def request_problems(d) -> list[str]:
    """-> the PUBLISH problems of folder D against the request copy (`request.md`) in its feature folder; [] when there is none."""
    root = feature_root(d)
    return publish_problems_in(root, read_text(os.path.join(root, REQUEST_FILE)))
