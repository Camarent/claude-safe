"""Setting names that have no entry of their own elsewhere: those the code reads without a default in PROJECT_DEFAULTS, and those that are gone and have
something in their place. project_file.py builds the error line of a name that pipeline.json may not hold from them."""

# Settings of the pipeline that the code reads by name and that have no default in PROJECT_DEFAULTS: unset means the constant beside the reader.
PLAIN_SETTINGS = frozenset(
    [
        "affected_markup_roots",
        "audit_every_tasks",
        "ci_drift",
        "deps_sweep",
        "gate",
        "github_hosts",
        "heavy_per_haiku_task",
        "heavy_per_sonnet_task",
        "main_guard_ignore_globs",
        "main_guard_revert",
        "max_parallel_tasks",
        "merge_fix_tries",
        "pr",
        "pr_checks_timeout",
        "public_internal_paths",
        "public_words_baseline",
        "qualityrun",
        "secret_scan_config",
        "snapshot_markers",
        "snapshot_suffixes",
        "test_runners",
        "testrun",
    ]
)
# Names that are gone from pipeline.json where the project can say the same in another way: name -> what to do, the end of the error line.
REPLACED_SETTINGS: dict[str, str] = {
    "bash_allow": "name the project's own commands in `tools`",
    "ci_like_path": "set `ci.path`",
    "context": "the code index covers the repo and each repo nested in it; delete it",
    "dev_gate_full_cmds": "the commands of `checks` are the ones only the driver runs; delete it",
    "docs_links_cmd": "name the command `links` in `checks`; it then also runs as a check",
    "each": "name the command in `checks`",
    "full_test": "name its commands in `checks`",
    "gate_heavy": "a task with a `Heavy: yes` line is heavy; delete it",
    "job_check_cmd": "name the command in `checks.task`",
    "release_script": "the `release` block names the version files",
    "repo": "the repo is the folder that holds pipeline.json; delete it",
    "serve_allow": "name the command in `ui.serve`",
    "source_guard_tests": "name their command in `checks.merge`",
    "test_command_hint": "the command comes from `checks.task`; delete it",
    "testrun_sync_cmd": "the commands of `build` run when the runner of a Test line is missing",
}
