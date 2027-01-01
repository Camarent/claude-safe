"""plan.py check: one stage's TASKS.md problems (check_stage) and the per-task checks it runs.

Fourth group split out of plan_check beside feature, publish and notes: the stage-level checks, which the task seam did not name. Pure move, no behaviour change."""

import os

from . import task_text
from .configuration import REPEAT_GAP_PREFIX, TASKS_FILE, project
from .configuration.planning_testcmd import WEBTEST_BUILD_KEY
from .no_line_cites import check_no_line_cites
from .plan_affected_set import check_affected_set
from .plan_allowed import check_session_commands
from .plan_bare_copy import bare_copy_problems
from .plan_chain_advice import chain_advice
from .plan_check_notes import carried_problems, limit_problems
from .plan_check_publish import (
    listings,
    overlap_problems,
    publish_problems,
    publish_recipe_problems,
    registry_problems,
    shared_warnings,
    stage_produced,
    ui_e2e_problems,
    ui_flag_problems,
    ux_flows_findings,
)
from .plan_check_refs import (
    check_refs as check_refs,
)
from .plan_check_repo import const_drift_problems, mode_644_problems, tracked_files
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
    check_new_rules as check_new_rules,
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
    lint as lint,
)
from .plan_check_task import (
    repo_root as repo_root,
)
from .plan_check_task import (
    workspace as workspace,
)
from .plan_collect import collect_problems
from .plan_delete_users import delete_split_problems, delete_test_problems
from .plan_depends import depends_line_problems
from .plan_docs_counts import check_docs_counts
from .plan_done_contract import done_contract_problems
from .plan_done_exist import check as check_done_exist
from .plan_done_generated import check as check_done_generated
from .plan_e2e import check_e2e
from .plan_edges import input_order_problems, needless_edge_problems
from .plan_entry_paths import check_affected_entries, digest_pin_problems, ignored_path_problems, report_path_problems
from .plan_files import read_entries, task_paths, tasks_path
from .plan_filing_paths import filing_path_problems
from .plan_gap_keys import consecutive_repeats
from .plan_gate_cmd import task_gate_problems
from .plan_gatemode import check_gate_modes
from .plan_hook_site import check_hook_site
from .plan_hub_chain import hub_chain_warnings
from .plan_kinds import check_kinds
from .plan_lint import shared_file_errors, test_env_errors, ux_vars_errors
from .plan_marker_select import check_browser_marker, check_empty_marker
from .plan_needs import check_needs
from .plan_no_stress import stress_problems
from .plan_nonrepo import check as check_nonrepo
from .plan_openapi_pin import check_openapi_pin
from .plan_outputs import check_worktree_paths
from .plan_ptest import ptest_selector_problems
from .plan_quotes import check_quotes
from .plan_regex_clause import check_regex_clause
from .plan_reply_stubs import reply_stubs_problems
from .plan_report import check_report_validator, check_type_inputs
from .plan_report_claims import report_claim_problems
from .plan_required_checks import check_required_checks
from .plan_research_hint import check_research_hint
from .plan_rules import (
    check_affected_tests,
    check_generated_paths,
    check_negative_tag,
    check_nested_repo_paths,
    check_new_test_run,
    check_open_edit,
    check_skip_gate,
    check_webtest_paths,
    check_webtest_type,
    dryrun_missing_problems,
    per_file_problems,
)
from .plan_rules_done import feat_title_problems, subprocess_guard_problems
from .plan_rules_gates import check_docs_target, check_docs_wave, check_gate_mentions, check_task_size, check_unlisted_prereq, git_state, protected_gates
from .plan_rules_scope import check_scope_boundary
from .plan_scan_tool import check_scan_tool
from .plan_shape_pins import shape_pin_warnings
from .plan_shell_syntax import shell_syntax_problem
from .plan_testcmd import (
    check_bare_test_runner,
    check_gate_usage,
    check_grep_case,
    check_isolated_pytest,
    check_qrun_glob,
    check_qrun_operator,
    check_test_ban,
    check_test_chain,
    check_test_comment,
    check_timing_guard,
)
from .plan_testroot import check_front_config, check_vitest_root
from .plan_testwrap import check_test_wrap
from .plan_toolblock import check_toolblock
from .plan_toolcmd import check_toolcmd
from .plan_wave_chain import cycle_problems, orphan_problems
from .plan_wiring import check_wiring
from .tasks import duplicate_problem, form_problem, parse_tasks, stray_problem, unread_problem
from .util import read_text


def _preflight_denied(d):
    v = project(workspace(d)).get("preflight_denied")
    return v if isinstance(v, list) else []


def _task_file_problems(d, e, ents, repo, gates, git, produced, rows=None):
    """Problems of one entry: its task file (lint, anchors) and its dependencies. ROWS (optional) are the parse_tasks rows: they carry the ops-N `manual` text the Inputs check reads."""
    probs: list[str] = []
    f = os.path.join(d, e["id"] + ".md")
    probs += (
        [f"{e['id']}: missing {f}"]
        if not os.path.exists(f)
        else [f"{e['id']}: {m}" for m in lint(read_text(f), repo, git)]
        + check_refs(d, e["id"], repo)
        + depends_line_problems(d, [e], ents, repo=repo)
        + check_test_refs(d, e["id"], repo)
        + check_test_globs(d, e["id"], repo)
        + check_toolcmd(d, e["id"], repo)
        + check_affected_entries(d, e["id"], repo, [p for x in ents for p in task_paths(d, x["id"])])
        + report_path_problems(d, e["id"], repo)
        + ignored_path_problems(d, e["id"], repo)
        + filing_path_problems(d, e["id"])
        + digest_pin_problems(d, e["id"])
        + check_affected_set(d, e["id"], repo)
        + check_affected_pins(d, e["id"], repo)
        + check_new_rules(d, e["id"], repo)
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
        + check_bare_test_runner(d, e["id"], workspace(d))
        + check_empty_marker(d, e["id"], workspace(d))
        + check_browser_marker(d, e["id"], workspace(d), project(workspace(d)).get(WEBTEST_BUILD_KEY))
        + check_test_ban(d, e["id"], workspace(d))
        + check_session_commands(d, e["id"], workspace(d))
        + check_openapi_pin(d, e, ents, workspace(d))
        + check_test_wrap(d, e["id"], workspace(d))
        + check_required_checks(d, e["id"], repo, workspace(d))
        + check_qrun_operator(d, e["id"])
        + check_test_chain(d, e["id"])
        + check_test_comment(d, e["id"])
        + check_timing_guard(d, e["id"], repo)
        + check_isolated_pytest(d, e["id"])
        + check_qrun_glob(d, e["id"])
        + check_grep_case(d, e["id"])
        + check_gate_usage(d, e["id"], workspace(d))
        + check_regex_clause(d, e["id"], repo)
        + check_vitest_root(d, e["id"], workspace(d))
        + check_front_config(d, e["id"], repo)
        + check_kinds(d, e, ents, repo)
        + check_hook_site(d, e["id"])
        + check_worktree_paths(d, e["id"], repo)
        + check_task_size(d, e["id"], repo)
        + check_nonrepo(d, e["id"])
        + check_done_generated(d, e["id"])
        + check_done_exist(d, e["id"], repo, ents)
        + check_type_inputs(d, e["id"], repo, workspace(d), ents if rows is None else rows)
        + check_report_validator(d, e["id"])
        + check_nested_repo_paths(d, e["id"], repo, project(workspace(d)).get("nested_repo_dir_prefix") or "")
        + check_negative_tag(d, e["id"])
        + check_skip_gate(d, e["id"])
        + check_scan_tool(d, e["id"])
        + check_webtest_type(d, e["id"])
        + check_webtest_paths(d, e["id"], repo)
        + check_generated_paths(d, e["id"], repo)
        + check_new_test_run(d, e["id"], repo)
        + check_affected_tests(d, e["id"], repo)
        + check_unlisted_prereq(d, e, ents)
        + check_scope_boundary(d, e["id"], repo)
        + check_docs_wave(d, e, ents)
        + check_docs_counts(d, e["id"])
        + check_no_line_cites(d, e["id"])
        + check_open_edit(d, e["id"], project(workspace(d)).get("nested_repo_dir_prefix") or "")
        + check_gate_mentions(d, e["id"], gates)
        + subprocess_guard_problems(d, e["id"])
        + per_file_problems(d, e["id"])
        + dryrun_missing_problems(d, e["id"])
        + test_env_errors(d, e["id"], repo)
    )
    known = {x["id"] for x in ents} | {t["id"] for t in rows or [] if "manual" in t}  # an ops-N row is a step of the plan too
    for dep in e["depends"]:
        if dep not in known:
            probs.append(f"{e['id']}: depends on missing {dep}")
    return probs


def task_problems(d, tid, repo) -> list[str]:
    """-> the problems of the task file of TID alone in stage D, read against the checkout REPO: its own rules and the syntax of its
    Test lines, not the rules that compare tasks."""
    ents, top = read_entries(d), workspace(d)
    own = [e for e in ents if e["id"] == tid]
    if not own:
        return [f"{tid}: no row in {tasks_path(d)}"]
    gates = protected_gates(top, project(top))
    git = git_state(repo, task_paths(d, tid))
    probs = _task_file_problems(d, own[0], ents, repo, gates, git, stage_produced(d, ents), parse_tasks(tasks_path(d)))
    return probs + check_needs(d, tid, repo) + _test_syntax_problems(d, own)


def _test_syntax_problems(d, ents) -> list[str]:
    """`shell-syntax:` errors: one per Test: command of each task in ENTS that bash -n or the shell-syntax rules reject."""
    out: list[str] = []
    for e in ents:
        for cmd in task_text.field(read_text(os.path.join(d, e["id"] + ".md")), "Test"):
            msg = shell_syntax_problem(cmd) if cmd else None
            if msg:
                out.append(f"shell-syntax: {e['id']}: {msg}")
    return out


def _repeat_gap_problems(d) -> list[str]:
    """-> one repeat-gap line per class key that the last two plan reviews of the folder both hold (plan_gap_keys.consecutive_repeats)."""
    return [f"{REPEAT_GAP_PREFIX} {key} gap in two consecutive plan reviews of {d}" for key in consecutive_repeats(d)]


def check_stage(d, repo=None) -> tuple[int, list[str]]:
    """-> (task count, problems)."""
    if not os.path.exists(tasks_path(d)):
        return 0, [f"{tasks_path(d)} missing"]
    probs, ents = [], read_entries(d)
    probs += limit_problems(d, ents)
    probs += _repeat_gap_problems(d)
    probs += check_docs_target(tasks_path(d), workspace(d))
    repo = repo or repo_root(d)
    probs += check_gate_modes(workspace(d), repo)
    probs += [p for check in (form_problem, unread_problem, duplicate_problem, stray_problem) if (p := check(tasks_path(d)))]
    rows = parse_tasks(tasks_path(d))
    parsed = {t["id"]: t for t in rows}
    ids = {e["id"] for e in ents}
    for t, row in parsed.items():
        if t not in ids and "manual" not in row:  # read_entries holds the tasks only; cs-plan manual-step writes the ops-N rows
            probs.append(f"{t}: {TASKS_FILE} entry not in plan.py format")
    gates = protected_gates(workspace(d), project(workspace(d)))
    git = git_state(repo, [p for e in ents for p in task_paths(d, e["id"])])
    produced = stage_produced(d, ents)
    for e in ents:
        probs += _task_file_problems(d, e, ents, repo, gates, git, produced, rows)
        probs += check_needs(d, e["id"], repo)
    probs += publish_recipe_problems(d)
    probs += stress_problems(d, ents)
    probs += report_claim_problems(d, ents)
    probs += done_contract_problems(d, ents, repo)
    probs += delete_split_problems(d, ents, repo) + delete_test_problems(d, ents) + bare_copy_problems(d, ents, repo)
    probs += _test_syntax_problems(d, ents)
    probs += task_gate_problems(d, ents, project(workspace(d)))
    probs += feat_title_problems(d, read_text(tasks_path(d)))
    probs += shape_pin_warnings(d, ents, workspace(d))
    tracked = tracked_files(repo)  # one git call for both repo rules
    probs += mode_644_problems(d, ents, repo, tracked) + const_drift_problems(d, ents, repo, tracked)
    probs += reply_stubs_problems(d, ents, repo, tracked)
    return len(ents), probs + overlap_problems(d, ents) + carried_problems(d, ents) + publish_problems(d, ents) + shared_warnings(
        d, ents
    ) + needless_edge_problems(d, ents, repo) + input_order_problems(d, ents, repo) + hub_chain_warnings(d, ents) + chain_advice(d, ents) + cycle_problems(
        ents
    ) + orphan_problems(d, ents) + shared_file_errors(listings(d, ents)) + ux_vars_errors(d, repo) + ux_flows_findings(d, ents, repo) + registry_problems(
        d, ents
    ) + check_research_hint(d, ents) + check_wiring(d, ents) + check_e2e(d, ents, repo) + check_toolblock(d, ents) + check_quotes(d, ents) + ui_e2e_problems(
        d, ents
    ) + ui_flag_problems(d, ents)
