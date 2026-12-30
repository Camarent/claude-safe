"""Plan check problems: a str per problem line that also carries its kind (the leading `kind:` token) and its level (error or warn).

A Problem equals its text, so every list of problem strings stays valid; plan_check.errors_of reads the level from KIND_LEVELS.
"""

import re

ERROR = "error"  # a problem: `cs-plan check` fails
WARN = "warn"  # a warning line: never fails a check

# kind -> level. A kind missing here is an error (plan_check.errors_of never drops an unknown line).
KIND_LEVELS = {
    # warnings: the prefixes errors_of used to filter out
    "combine": WARN,
    "entry-split": WARN,  # tasks of one entry that can run side by side while a dev may go on in the session of its entry (plan_entries)
    "required-checks": WARN,
    "size": WARN,
    "shared": WARN,
    "gate": WARN,
    "release": WARN,
    "done": WARN,
    "cmd": WARN,
    "open-edit": WARN,
    "repos": WARN,
    "ux-flows": WARN,
    "ux-flows-ui": ERROR,  # a UI file of a `ui` stage that no flow covers (plan_check_publish)
    "parallel": WARN,
    "hub-chain": WARN,  # a chain of tasks linked only by one shared hub file (plan_hub_chain)
    "chain-merge": WARN,  # a straight depends chain of small tasks sharing code files: name it as one mergeable task (plan_chain_advice)
    "chain-docs": WARN,  # a depends link whose two tasks share only docs or test files: the link can be dropped (plan_chain_advice)
    "hook-site": WARN,  # a Goal, Done or Scope line claims a symbol is hooked in a pipeline file that never calls it (plan_hook_site)
    "done-symbol": WARN,  # a Done line removes, renames or keeps a text that no listed file holds (plan_done_exist)
    "tests-use": WARN,
    "neg": WARN,
    "skip-gate": WARN,
    "scan-tool": ERROR,  # a task's Goal, Test or Done line runs a scan tool the dev sandbox lacks (plan_scan_tool.check_scan_tool)
    "prereq": WARN,
    "scope-boundary": WARN,  # a code task names a nearby shared module as Pattern, outside its Predicted paths, with no Scope line (plan_rules_scope)
    "webtest": WARN,
    "generated": WARN,
    "db-env": WARN,  # a DB test (Test: line matches DB_TEST_RE) whose task has no DB env field (plan_done_exist)
    "research-hint": WARN,  # planned: plan warning from task-10
    "reach": WARN,  # a Mounts: header whose Done names no entry proof (plan_wiring)
    "e2e-mock": WARN,  # an end-to-end task says mock with no Mock of: line naming a reachable consumer (plan_e2e)
    "e2e-harness": WARN,  # an end-to-end task has no e2e_harness file in the tree or predicted by it or a dependency (plan_e2e)
    "subprocess-env": ERROR,  # a task adds a subprocess test and its Done does not name the env-HOME guard (plan_rules_done.subprocess_guard_problems)
    "stress": ERROR,  # a task's Done asks for a run under artificial CPU stress (plan_no_stress.stress_problems)
    "report-prose": WARN,  # a Done criterion that only the dev report can satisfy (plan_report_claims.report_claim_problems)
    "unverified-claim": WARN,  # a Done line that states a test fails before the fix, unverified (plan_report_claims.report_claim_problems)
    "dep-contract": WARN,  # a Done cites a file a dependency predicts, and a symbol that dependency never names (plan_done_contract.dep_contract_problems)
    "lead-claim": WARN,  # a Done line claims a step only the lead can make, with no lead-verified mark (plan_done_contract.lead_claim_problems)
    "report-fix-size": WARN,  # a code task's Done names more screenshot files or Major rows than the limits (plan_done_contract.report_fix_size_problems)
    "shape-pin": WARN,  # a Predicted path matches a shape_pins source and its test is in neither Predicted paths nor Affected tests (plan_shape_pins)
    "config-doc": WARN,  # a Predicted path matches a config_reference source and its doc is predicted by no task that this one leads to (plan_shape_pins)
    "host-key": WARN,  # a Predicted path matches the release host_template glob and the task has no Deploy line (plan_shape_pins)
    "marker-browser": ERROR,  # a browser test file on a Test: line: no -m browser, or no webtest_build command (plan_marker_select.check_browser_marker)
    "e2e": ERROR,  # a ui stage where no task in any wave has an end-to-end Done against a real server or browser (plan_check_publish.ui_e2e_problems)
    "e2e-advisory": WARN,  # the same missing e2e task on a finish phase or a stage of fix tasks: a warning only (plan_check_publish.ui_e2e_problems)
    "affected-set": WARN,  # a task's Affected tests: line lacks an importer of its Predicted paths (plan_affected_set)
    "affected-pin": WARN,  # a test file pins an Outputs path or a new name that no Test/Affected line runs (plan_check_task)
    "toolcmd": WARN,  # a task changes a tool_cmd pipeline module with no test of its own that runs it (plan_toolcmd)
    "bare-copy": WARN,  # advisory: a new test reads repo files and does not list the foreign-repo test (plan_bare_copy)
    "agent-cap": WARN,  # advisory: a new agent prompt does not list the agent caps test (plan_bare_copy)
    "exit-clause": WARN,  # a Done clause asks exit 0 of every step and the task names one that exits 1 by design (plan_check_scope.check_exit_clause)
    # errors
    "delete-split": ERROR,  # a task deletes a file that a later-wave test or docs file still names (plan_delete_users)
    "delete-test": ERROR,  # a task deletes a test file that another task's Test line runs (plan_delete_users)
    "mode-644": ERROR,  # a Predicted script tracked as 100644 with no Mode line for it (plan_check_repo.mode_644_problems)
    "reply-stubs": WARN,  # a Goal or Done names a reply format change and a marker a tracked test file holds, unpredicted and unlisted (plan_reply_stubs)
    "const-drift": ERROR,  # a Done sets an UPPER_NAME a tracked .py file assigns a different string to, unquoted (plan_check_repo.const_drift_problems)
    "shell-syntax": ERROR,  # a Test:, phase done_when or checklist cmd that bash -n rejects (plan_shell_syntax)
    "full-gate": ERROR,  # a done_when or checklist line that runs a full project gate (plan_gate_cmd)
    "nonrepo": ERROR,  # a code task whose Predicted paths name no repo path (plan_nonrepo.check)
    "publish": ERROR,
    "webtest-path": ERROR,  # a Type: webtest task names a Predicted path missing from the repo (plan_rules.check_webtest_paths)
    "publish-recipe": ERROR,
    "ci-drift": ERROR,
    "inputs-ignored": ERROR,  # an Inputs path git does not share (plan_report._share_problem)
    "done-missing": ERROR,  # a Done or Test path neither in the repo nor a visible Predicted path (plan_done_exist)
    "phase-size": ERROR,  # a stage outside phases/ plans more not-yet-started tasks than phase_size
    "shared-file": ERROR,
    "orphan-task": ERROR,  # a task-N.md file in the stage folder that TASKS.md does not list (plan_wave_chain)
    "test-env": ERROR,
    "ux-vars": ERROR,
    "dryrun": ERROR,
    "testrun": ERROR,
    "flags": ERROR,
    "plan-review": ERROR,
    "docs-wave": ERROR,
    "docs-count": ERROR,
    "testban": ERROR,
    "openapi-pin": ERROR,  # a route task runs the openapi pin before the task that regenerates the spec (plan_openapi_pin)
    "qrun-op": ERROR,
    "qrun-glob": ERROR,  # a Test: line passes a glob or a bare test path to cs-qrun, which runs no shell (plan_testcmd.check_qrun_glob)
    "test-chain": ERROR,  # a Test: line chains commands with && || ; and a part is neither cs-qrun nor read-only (plan_testcmd)
    "unittest-path": ERROR,  # a Test: line runs python3 -m unittest on a file, outside the project runner (plan_testcmd)
    "cov-test": ERROR,  # the task asks for --cov but no Test: line runs scripts/dev.sh pytest (plan_testcmd)
    "timing-guard": ERROR,  # a Test: line names a test file whose timing tests skip unless TIMING_TESTS is set (plan_testcmd)
    "isolated-pytest": ERROR,  # a Test: line runs python -I -m pytest: -I drops PYTHONPATH and the venv (plan_testcmd)
    "grep-case": WARN,  # a Test: grep -q without -i on one of the task's own Outputs files (plan_testcmd)
    "regex-anchor": ERROR,  # a Test/Done grep regex over many paths with no anchor and no -F (plan_regex_clause)
    "testroot": ERROR,  # a Test: path repeats the root of its test runner (plan_testroot)
    "test-config": ERROR,  # a front-end Test: line runs where its runner finds no config and a folder above the test file holds one (plan_testroot)
    "outputs": ERROR,
    "outputs-abs": ERROR,  # a report or research task's Outputs:/Test: names an absolute main-checkout path (plan_outputs.check_abs_main_paths)
    "research": ERROR,
    "pins": ERROR,
    "testcmd": ERROR,  # a bare pytest Test line where the project names its test command (was a warning)
    "testrunner": ERROR,  # a bare pytest Test line with no `uv run` and no test command named (any probe result)
    "ignored-done": ERROR,  # planned: task-5
    "cite-short": ERROR,  # planned: task-7
    "docs-link": ERROR,  # plan_check_doc_links
    "done-counts": ERROR,  # a Done line asks for the same test count as before with no number or commit hash (plan_done_counts.check_done_counts)
    "done-commits": ERROR,  # a Done line asks for one or N commits and does not name the stage branch (plan_done_counts.check_done_counts)
    "test-scope": ERROR,  # a Done line bans touching tests while a Goal or Done line asks to change them (plan_check_scope)
    "cleanup-test": ERROR,  # a cleanup task's Test lines lack the docs link check or a lead-verified dead-code scan (plan_check_scope)
    "test-line": ERROR,  # plan_check_test_lines
    "carried-notes": ERROR,
    "wiring": ERROR,  # a new module under a wiring dir with no mount (plan_wiring)
    "tool-block": ERROR,  # a Test/Done names a JS tool whose smoke probe fails (plan_toolblock)
    "knip-prod": ERROR,  # a Test/Done runs knip --production with no knip entry key (plan_toolblock)
    "quote-missing": ERROR,  # a Done quotes a message no tracked file has and the task does not create (plan_quotes)
    "affected-entry": ERROR,  # an Affected tests: entry is not one test file path that exists or is a stage Predicted path (plan_entry_paths)
    "repeat-gap": ERROR,  # a gap class that the last two plan reviews both hold (plan_check_stage._repeat_gap_problems)
    "report-path": ERROR,  # a report task's Test line names its work-folder or git-ignored Outputs path by a relative path (plan_entry_paths)
    "ignored-path": ERROR,  # a non-report task Predicted path is git-ignored or outside the job worktree (plan_entry_paths.ignored_path_problems)
    "digest-pin": ERROR,  # a Goal or Done pins a container registry digest: move it to an ops step (plan_entry_paths.digest_pin_problems)
    "filing-paths": ERROR,  # a Done says the task edits no tracked file and a Predicted path is tracked (plan_filing_paths.filing_path_problems)
}

KIND_RE = re.compile(r"([a-z][a-z0-9-]*):")  # a problem line starts with this token (digits allowed: kind `e2e`)

# level -> the word `cs-plan check` prints beside a finding: errors block, warnings are advisory
LEVEL_MARKS = {ERROR: "error", WARN: "advisory"}


def level_mark(problem: "Problem") -> str:
    """-> the word for PROBLEM's level: `error` or `advisory`, read from KIND_LEVELS (the single source of levels)."""
    return LEVEL_MARKS[KIND_LEVELS.get(problem.kind, ERROR)]


class Problem(str):
    """A problem line: equal to TEXT; KIND is its leading `kind:` token, LEVEL is ERROR or WARN."""

    kind: str
    level: str
    text: str

    def __new__(cls, kind: str, level: str, text: str) -> "Problem":
        obj = super().__new__(cls, text)
        obj.kind = kind
        obj.level = level
        obj.text = text
        return obj

    @classmethod
    def parse(cls, text: str) -> "Problem":
        """-> the Problem of TEXT: the kind is the leading `kind:` token ('' when there is none), the level comes from KIND_LEVELS (unknown kind: ERROR)."""
        m = KIND_RE.match(text)
        kind = m[1] if m else ""
        return cls(kind, KIND_LEVELS.get(kind, ERROR), text)
