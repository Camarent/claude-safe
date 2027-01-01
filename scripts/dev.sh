#!/usr/bin/env bash
# Dev checks for the pipeline tools. Everything lands in ./.uv (cache, venv): delete it and the host is clean.
#   scripts/dev.sh sync | lockcheck | check | quick | size | public | shlint | fmt [FILE...] | fix [FILE...] | test | pytest | cov | itest (PIPELINE_PROJECT_DIR, default: repo root) | dead | sec | ccn | links | stale | ruffbase [ARGS] | ruffwrite [ARGS] | nolit [ARGS] | treeguards | uxshots | privnames [--write] | lintrule RULES | gate | clean
#   check runs every step of check_steps below, the same list as CI; gate runs check, then the unit suite
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

# DEV_UV_DIR lets git worktrees share one venv and cache (default: ./.uv in this checkout)
uvdir="${DEV_UV_DIR:-$root/.uv}"
export UV_CACHE_DIR="$uvdir/cache"
export UV_PROJECT_ENVIRONMENT="$uvdir/venv"
export UV_PYTHON_PREFERENCE=only-system   # never download an interpreter
export UV_NO_PROGRESS=1

uv() { if [ -n "${UV_BIN:-}" ]; then "$UV_BIN" "$@"; else command uv "$@"; fi; }   # UV_BIN: absolute uv for a run under a CI-like PATH (pr-ready and final gates)
run() { uv run --frozen --no-sync "$@"; }

# ccn [-C N] [PATH...]: lizard CCN check of the Python, JavaScript and Go files; default limit 15 over agent-pipeline/tools, a given -C N and PATHs replace them
ccn_check() {
  local limit=15 paths=()
  if [ "${1:-}" = -C ]; then limit="${2:?usage: scripts/dev.sh ccn [-C N] [PATH...]}"; shift 2; fi
  if [ $# -eq 0 ]; then paths=(agent-pipeline/tools); else paths=("$@"); fi
  run lizard "${paths[@]}" -l python -l javascript -l go -C "$limit" -x "*/tests/*" -w
}

# pytest_targets [ARG...]: a basename glob (has *, no slash, not an option) expands to the files under the repo that match it;
# a glob with no match, and every other argument, passes through unchanged so pytest reports it
# the glob skips the git, venv, worktree (.wt) and work (.work) folders: their copies are not the repo's tests
pytest_targets() {
  local a hit matched
  local -a skip=(-name .git -o -name .uv -o -name .wt -o -name .work)
  for a in "$@"; do
    if [[ "$a" == *'*'* && "$a" != */* && "$a" != -* ]]; then
      matched=0
      while IFS= read -r hit; do printf '%s\n' "${hit#"$root"/}"; matched=1; done < <(find "$root" \( "${skip[@]}" \) -prune -o -type f -name "$a" -print)
      if [ "$matched" -eq 0 ]; then printf '%s\n' "$a"; fi
    else
      printf '%s\n' "$a"
    fi
  done
}

# The steps of `check`. The `checks` job of CI runs `scripts/dev.sh check`, so this one list is what both run: add a new check here, never as a step of the workflow (test_dev_sh_gate_lists.py).
# uxshots stands first: it mostly waits for its browser, so the other steps run beside it
check_steps=(uxshots lockcheck lint fmtcheck types public shlint links stale agentcap nameguards treeguards dead sec ccn ruffbase nolit itest)

# run_steps STEP...: every STEP (a subcommand of this script) runs, two at a time, also after a red one, so one run shows every finding.
# Exit 1 when a step is red; the output then ends with the last lines of each red step (a caller may keep only the tail of the output).
run_steps() {
  local step dir running=0 failed=()
  dir="$(mktemp -d)"
  for step in "$@"; do
    if [ "$running" -eq 2 ]; then wait -n || true; running=1; fi
    { "$root/scripts/dev.sh" "$step" >"$dir/$step" 2>&1 || touch "$dir/$step.red"; } &
    running=$((running + 1))
  done
  wait
  for step in "$@"; do
    cat "$dir/$step"
    if [ -e "$dir/$step.red" ]; then failed+=("$step"); fi
  done
  for step in ${failed[@]+"${failed[@]}"}; do
    echo "--- red step: scripts/dev.sh $step"
    tail -n $(( 30 / ${#failed[@]} + 1 )) "$dir/$step"
  done
  rm -rf "$dir"
  if [ "${#failed[@]}" -gt 0 ]; then echo "${#failed[@]} of $# steps red: ${failed[*]}"; return 1; fi
}

# fix_files FILE...: format and safe lint fixes of the Python files among FILE; other files are left alone
fix_files() {
  local f py=()
  for f in "$@"; do if [[ "$f" == *.py ]]; then py+=("$f"); fi; done
  if [ "${#py[@]}" -eq 0 ]; then return 0; fi
  run ruff check --fix --unfixable F401 "${py[@]}" || true   # the findings left are reported by the checks
  run ruff format "${py[@]}"
}

# the tests that scan the whole tree (private imports, keep reasons, module size and imports, wording, test setup, test files nothing runs): a task's own Test lines do not run them
tree_guards=(test_private_imports.py test_keep_reason_gate.py test_module_shape.py test_no_task_waves.py test_tests_syspath_guard.py
             test_subprocess_env_home.py test_configuration_facade_guard.py test_doc_size.py test_every_test_file_runs.py)

# the tests that pin a whole table of settings or names (the recorded values, the protected file names, the re-exported names): a change of one setting
# turns them red in a file the task does not name, so a task whose own Test lines were green once failed on CI. All of them take about three seconds
name_guards=(test_output_protected_names.py test_configuration_values.py test_configuration_facade.py test_constants_sweep.py test_limits_measure.py
             test_backlog_config.py test_settings_template.py test_agent_model_tables.py test_steps_names.py test_pr_ops_names.py test_worktree_names.py)

case "${1:-}" in
  sync)  if [ -L "$uvdir" ]; then echo "shared venv: $(readlink -f "$uvdir")"; fi   # a worktree's .uv is a symlink to the main checkout's venv: sync writes through the link to that venv
         uv sync --frozen 2>/dev/null || { uv lock && uv sync --frozen; } ;;
  lockcheck) changes="$(uv sync --frozen --dry-run 2>&1)" || { echo "lockcheck: uv sync failed" >&2; exit 2; }   # uv error = exit 2, so only the grep below decides exit 1
         # uv prints one " + pkg", " - pkg" or " ~ pkg" line per change; none = the venv matches uv.lock
         if grep -q '^ [-+~] ' <<< "$changes"; then echo "venv differs from uv.lock: run scripts/dev.sh sync" >&2; exit 1; fi ;;
  check) run_steps "${check_steps[@]}" ;;
  quick) run_steps nameguards size ruffbase stale public ;;   # about three seconds: the quick_check of pipeline.json, run at each job commit; stale and public see the faults of a docs task, which no task check runs on
  lint)  run ruff check . ;;
  fmtcheck) run ruff format --check . ;;
  types) run mypy ;;
  size)  run python3 agent-pipeline/tools/tests/test_module_shape.py ModuleSizeTest ;;   # the module line limit alone, under a second
  agentcap) "$root/scripts/dev.sh" pytest agent-pipeline/tools/tests/test_agent_rules.py ;;   # the agent cap test: the pytest case sets ORCH_AGENTS_DIR
  stale) run python3 -I agent-pipeline/tools/stale_names.py ;;   # docs name check: every command, flag, setting and file name in a doc's code formatting must exist (exceptions in stale_names_allow.json)
  public) run python3 -I agent-pipeline/tools/public_words_baseline.py --check ;;   # public-words gate: forbidden words, home and root paths, private names, internal paths vs the baseline
  shlint) "$root/scripts/lint-tools.sh" ;;   # runs shellcheck (runner scripts, scripts/*.sh) and hadolint (Dockerfile), pinned by sha256; fetched once into DEV_UV_DIR/tools
  fmt)   run ruff format "${@:2}" ;;   # format the given files (the dev brief's dev_format_cmd); no args = the whole tree
  fix)   if [ $# -gt 1 ]; then fix_files "${@:2}"; exit 0; fi   # the given files (dev_fix_cmd of pipeline.json); no args = the whole tree
         run ruff format . ; run ruff check --fix --unfixable F401 . ;;   # format first (check exits 1 while findings remain); F401 stays manual: some "unused" imports are re-exports
  test|ptest)  ORCH_AGENTS_DIR="$root/agent-pipeline/agents" run python agent-pipeline/tools/ptest.py "${@:2}" ;;   # parallel, one file per process (patterns optional); ptest is the alias the task Test lines use
  pytest) mapfile -t targets < <(pytest_targets "${@:2}"); ORCH_AGENTS_DIR="$root/agent-pipeline/agents" run pytest -q -m "not db and not integration" ${targets[@]+"${targets[@]}"} ;;   # serial runner, for -k / single tests; the unit gate: deselects the auto-marked integration folder and DB-fixture tests (tests/conftest.py pytest_collection_modifyitems)
  itest) PIPELINE_PROJECT_DIR="${PIPELINE_PROJECT_DIR:-$root}" run pytest -q agent-pipeline/tools/tests/integration "${@:2}" ;;   # real project settings, read-only; default: this repo root (set PIPELINE_PROJECT_DIR to point elsewhere)
  cov)   ORCH_AGENTS_DIR="$root/agent-pipeline/agents" run python agent-pipeline/tools/ptest.py --cov "${@:2}" ;;   # parallel coverage (one file per process, data combined)
  ruffbase) run python3 -I agent-pipeline/tools/ruff_baseline.py --check "${@:2}" ;;   # ruff rules vs their per-rule baseline files; extra ARGS e.g. --rules N (--check is fixed here; use the script directly for --write or --dry-run)
  nolit) run python3 -I agent-pipeline/tools/no_pipeline_literals.py --check "${@:2}" ;;   # pipeline literals (branch names, work-file names, workspace path, bare timeouts) vs the baseline; --write or --dry-run via the script
  treeguards) "$root/scripts/dev.sh" test "${tree_guards[@]}" ;;   # tests that scan the whole tree: any change can turn them red, so check runs them in the job and after each merge
  nameguards) ORCH_AGENTS_DIR="$root/agent-pipeline/agents" run pytest -q "${name_guards[@]/#/agent-pipeline/tools/tests/}" ;;   # in one process: the files share their imports
  privnames) run python3 -I agent-pipeline/tools/tests/test_private_imports.py "${@:2}" ;;   # private cross-module names: the tree must have none (no baseline); prints each hit and exits 1
  ruffwrite) run python3 -I agent-pipeline/tools/ruff_baseline.py --write "${@:2}" ;;   # rewrite the ruff rule baselines from the current hits (extra ARGS e.g. --rules N)
  lintrule) run ruff check --no-cache --extend-exclude tests --config "lint.mccabe.max-complexity=15" --select "${2:?usage: scripts/dev.sh lintrule RULES}" agent-pipeline/tools ;;   # one ruff run over the tools tree, tests excluded; max-complexity 15 = the ccn gate (ruff's default 10 would flag functions the gate allows)
  dead)  run vulture agent-pipeline/tools scripts --min-confidence 80 ;;
  sec)   run bandit -q -r agent-pipeline/tools scripts -x agent-pipeline/tools/tests -s B404,B603,B606,B607 ;;   # B404/B603/B606/B607: the tools drive git, node, lp by design; B604/B608 are reviewed with an inline nosec + reason
  links) run python3 -I agent-pipeline/tools/docs_links.py docs README.md ;;   # relative links and #anchors in the docs (stdlib; lychee trial fell back here, see docs_links.py)
  ccn)   ccn_check "${@:2}" ;;   # complexity limit: fails (exit 1) and lists every function over CCN 15; every function is under it since 2026-11-09, so there is no baseline
  uxshots) NODE_OPTIONS=--experimental-websocket node --test agent-pipeline/tools/test_ux_shots.js ;;   # the UX shots helper against a real browser (needs node and Chrome or Chromium)
  gate)  "$root/scripts/dev.sh" check && "$root/scripts/dev.sh" test ;;   # the checks and the unit suite
  clean) rm -rf "$uvdir" "$root/.ruff_cache" "$root/.mypy_cache" "$root/.pytest_cache" "$root/.coverage" ;;
  *)     sed -n '2,4p' "$0"; exit 2 ;;
esac
