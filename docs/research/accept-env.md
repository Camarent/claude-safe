# Acceptance vs gate environment: findings

Scope: which environment inputs a gate command gets (qrun and testrun) and which the acceptance run gets (acceptance.run, qrun_runner). Read-only research; no pipeline code changed.

## Inputs the gate gets

The gate runs a Test line through `qrun` (`qrun._run_in`). The child env is built in this order; later entries win:

1. `os.environ` of the qrun process.
2. `QRUN_ENV` (`PYTHONDONTWRITEBYTECODE=1`), so a Python test leaves no untracked `__pycache__`.
3. `TMPDIR` = a per-command scratch dir, and `COVERAGE_FILE` inside it.
4. `qrun._test_env`: the `test_env` setting of the nearest `pipeline.json` (`_nearest_pipeline`). Relative values resolve against the `repo` folder. Inside a job worktree (`.wt/<stage>/<task>/<repo>`) the worktree is the root. A key already in `os.environ` is skipped.
5. `extra_env`: only with the `--postgres` flag (`QRUN_PG_FLAG`). `qrun._postgres` starts a scratch instance with the `qrun_pg_start` command and sets the URL under the `qrun_pg_var` name (`_pg_settings`).

The working directory is the cwd of the qrun call. `testrun._run_cmds` passes the `test_env` setting only as a key of the gate-run record. It does not set the child env.

No `worktree_setup` or `acceptance_prep` runs on the gate path. The gate tree is already set up when the gate runs.

## Inputs the acceptance run gets

`acceptance.run` works in a fresh worktree:

- `acceptance._add_worktree` makes it with `tempfile.mkdtemp(prefix=ACCEPTANCE_TMP_PREFIX)`, so the path is under the temp dir, not under `.wt/<stage>/<task>/<repo>`.
- `acceptance._populate` adds the nested repos.
- `worktree_setup._run_setup(..., keep=True)` runs the `worktree_setup` commands and the `worktree_requirements` installs (`worktree_venv_python`) in that worktree before any check. The gate has no such step.
- `acceptance_prep` commands run next, in that worktree. The gate has no such step.
- `acceptance.qrun_runner` runs each check as `qrun -- sh -c <cmd without the cs-qrun prefix>` with cwd = the acceptance worktree. Its env is `os.environ` plus `ORCH_SCRIPT_TIMEOUT`. Because qrun itself runs, steps 2 and 3 above apply to acceptance checks too.

## Differences and missing inputs

1. **test_env root (missing).** `qrun._test_env` detects a job worktree only by the `.wt/<stage>/<task>/<repo>` shape. An acceptance worktree lives in the temp dir (`ACCEPTANCE_TMP_PREFIX`), so the check fails. The root falls back to the `repo` folder of the `pipeline.json`, which is the main checkout. A relative `test_env` value therefore points at the main checkout, not at the tree the acceptance check runs in.
2. **--postgres (missing).** `acceptance.qrun_runner` never passes `--postgres` (`QRUN_PG_FLAG`). So step 5 never runs for an acceptance check. The `qrun_pg_var` URL is not set, and a check that reads it fails.
3. **Prefix form (missing).** `util.strip_qrun_prefix` strips only the exact `cs-qrun -- ` prefix (`QRUN_PREFIX`). A Test line of the form `cs-qrun --postgres -- <cmd>` is not stripped. It is passed to `sh -c` as-is, so the qrun flag is parsed by a nested call, not by the acceptance qrun.
4. **Setup and prep (difference, not missing).** The acceptance run does its own `worktree_setup` and `acceptance_prep`. The gate does not. Both are intended.
5. **Process env (same).** Both paths take `os.environ` of the driver process. `ORCH_SCRIPT_TIMEOUT` is set by acceptance only, and it is the timeout input qrun reads.

## Smallest fixes (by symbol)

- `qrun._test_env`: accept the acceptance worktree as the root. Smallest form: `acceptance.qrun_runner` passes the worktree path in an env name from the configuration package, and `_test_env` reads it before the `.wt` check.
- `acceptance.qrun_runner`: when the command carries the `--postgres` flag, pass `QRUN_PG_FLAG` to qrun. Its `qrun_pg_var` and `qrun_pg_start` keys come from `pipeline.json`, as for the gate.
- `util.strip_qrun_prefix`: strip the `cs-qrun --postgres -- ` form too, or leave it and document it. Choose one; do not do both.

The fixes belong to task-4 (acceptance runs in the gate environment). This document does not apply them.
